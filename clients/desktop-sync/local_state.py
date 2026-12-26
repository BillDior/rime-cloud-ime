"""Per-user settings, single-flight lock and OS-protected device identity."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes as c
from dataclasses import asdict
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile

from rime_cloud import CloudError, Profile, digest, fingerprint


def state_dir():
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / "RimeCloudIME"
    return Path.home() / "Library/Application Support/RimeCloudIME"


@contextmanager
def exclusive(folder):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (folder / "sync.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise CloudError("另一个云词库任务正在运行。") from None
        yield


def read_json(path, limit=65536):
    with path.open("rb") as src:
        data = src.read(limit + 1)
    if len(data) > limit:
        raise CloudError("配置文件过大。")
    try:
        value = json.loads(data.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        raise CloudError("无法解析配置，请重新选择 JSON 文件。") from None
    if not isinstance(value, dict):
        raise CloudError("配置格式错误。")
    return value


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def save(folder, state):
    atomic(folder / "state.json", json.dumps(state, ensure_ascii=False, indent=2).encode())


def load(folder):
    path = folder / "state.json"
    return read_json(path) if path.exists() else {}


def account_id(profile: Profile, device, key):
    return digest("\n".join((profile.url, profile.certificate, device, key)))


def configure(folder, profile: Profile, device, store):
    state = load(folder)
    if state and (state.get("profile") != asdict(profile) or state.get("device") != device):
        raise CloudError("服务器或安装 ID 已变更。请先停用自动同步并断开原配置。")
    if not state:
        key = secrets.token_hex(32)
        account = account_id(profile, device, key)
        store.put(account, key)
        state = dict(profile=asdict(profile), device=device, account=account,
                     fingerprint=fingerprint(key), automatic=False)
        try:
            save(folder, state)
        except OSError:
            store.delete(account)
            raise
    return state


class WindowsStore:
    """DPAPI binds the encrypted blob to the current Windows login."""

    def __init__(self, folder):
        self.folder = folder

    @staticmethod
    def transform(data, *, protect):
        class Blob(c.Structure):
            _fields_ = [("length", c.c_uint32), ("data", c.c_void_p)]

        buf = c.create_string_buffer(data)
        source = Blob(len(data), c.addressof(buf))
        target = Blob()
        dll = c.windll.crypt32
        fn = dll.CryptProtectData if protect else dll.CryptUnprotectData
        if not fn(c.byref(source), None, None, None, None, 1, c.byref(target)):
            raise CloudError("无法访问当前 Windows 用户的设备凭据。")
        try:
            return c.string_at(target.data, target.length)
        finally:
            c.windll.kernel32.LocalFree(c.c_void_p(target.data))

    def path(self, account):
        return self.folder / (digest(account) + ".dpapi")

    def put(self, account, key):
        atomic(self.path(account), self.transform(key.encode(), protect=True))

    def get(self, account):
        return self.transform(self.path(account).read_bytes(), protect=False).decode("ascii")

    def delete(self, account):
        self.path(account).unlink(missing_ok=True)


class MacStore:
    """Use the login keychain directly so a secret never appears in process arguments."""

    def __init__(self):
        self.keychain = c.CDLL("/System/Library/Frameworks/Security.framework/Security")
        self.cf = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        self.service = b"org.rime.cloud-ime"

    def args(self, account):
        encoded = account.encode()
        return None, len(self.service), self.service, len(encoded), encoded

    def put(self, account, key):
        result = self.keychain.SecKeychainAddGenericPassword(*self.args(account), len(key), key.encode(), None)
        if result:
            raise CloudError("无法保存设备凭据，请允许访问登录钥匙串。")

    def get(self, account):
        size, ptr = c.c_uint32(), c.c_void_p()
        result = self.keychain.SecKeychainFindGenericPassword(
            *self.args(account), c.byref(size), c.byref(ptr), None)
        if result:
            raise CloudError("无法读取设备凭据，请检查登录钥匙串。")
        try:
            return c.string_at(ptr, size.value).decode("ascii")
        finally:
            self.keychain.SecKeychainItemFreeContent(None, ptr)

    def delete(self, account):
        item = c.c_void_p()
        result = self.keychain.SecKeychainFindGenericPassword(
            *self.args(account), None, None, c.byref(item))
        if result == -25300:  # errSecItemNotFound
            return
        if result:
            raise CloudError("无法访问登录钥匙串。")
        try:
            if self.keychain.SecKeychainItemDelete(item):
                raise CloudError("无法移除登录钥匙串中的设备凭据。")
        finally:
            self.cf.CFRelease(item)
