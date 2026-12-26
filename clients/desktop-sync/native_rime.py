"""Use the installed IME to export and merge portable user dictionaries."""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from rime_cloud import CloudError, DATABASE, MAX_FILE, SNAPSHOT, valid_id, validate


def registry(name, *, machine=False):
    import winreg
    root = winreg.HKEY_LOCAL_MACHINE if machine else winreg.HKEY_CURRENT_USER
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(root, r"Software\Rime\Weasel", 0, winreg.KEY_READ | view) as key:
                value, kind = winreg.QueryValueEx(key, name)
                if value and kind == winreg.REG_SZ:
                    return value
        except FileNotFoundError:
            pass
    return None


def user_dir():
    if sys.platform == "win32":
        return Path(registry("RimeUserDir") or Path(os.environ["APPDATA"]) / "Rime")
    if sys.platform == "darwin":
        return Path.home() / "Library/Rime"
    raise CloudError("桌面同步支持 Windows 小狼毫和 macOS 鼠须管。")


def installed_engine():
    if sys.platform == "win32":
        for name in ("WeaselRoot", "InstallDir"):
            folder = registry(name, machine=True)
            if folder and Path(folder).is_absolute():
                root = Path(folder)
                exe = root / "WeaselDeployer.exe"
                if exe.is_file():
                    return exe
                if name == "InstallDir":
                    versions = [p for p in root.glob("weasel-*/WeaselDeployer.exe") if p.is_file()]
                    if len(versions) == 1:
                        return versions[0]
        raise CloudError("找不到小狼毫，请先安装支持 /dict 命令的小狼毫 0.18.0 或更高版本。")
    for parent in (Path("/Library"), Path.home() / "Library"):
        exe = parent / "Input Methods/Squirrel.app/Contents/MacOS/Squirrel"
        if exe.is_file():
            return exe
    raise CloudError("找不到鼠须管，请先安装支持 --sync 的版本。")


def installation(folder):
    path = folder / "installation.yaml"
    if not path.is_file():
        raise CloudError("请先部署 Rime 并输入一次中文，再打开云同步。")
    # Rime emits two top-level scalar strings. Reject unsupported YAML instead
    # of falling back to a different installation or inventing a device id.
    fields = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        name, sep, value = line.partition(":")
        name = name.rstrip()
        if not sep or name not in ("installation_id", "sync_dir"):
            continue
        if name in fields:
            raise CloudError("installation.yaml 中的同步设置重复。")
        value = value.strip()
        if value.startswith('"'):
            try:
                value, end = json.JSONDecoder().raw_decode(value)
            except ValueError:
                raise CloudError("无法读取 installation.yaml 中的路径。") from None
            if line.partition(":")[2].strip()[end:].strip().split("#", 1)[0]:
                raise CloudError("请检查 installation.yaml 中的引号。")
        elif value.startswith("'"):
            match = re.fullmatch(r"'((?:[^']|'')*)'\s*(?:#.*)?", value)
            if not match:
                raise CloudError("请检查 installation.yaml 中的引号。")
            value = match[1].replace("''", "'")
        else:
            value = re.split(r"\s+#", value)[0].strip()
        if not value or any(ord(c) < 32 for c in value):
            raise CloudError("installation.yaml 中的安装 ID 或同步路径无效。")
        fields[name] = value
    device = fields.get("installation_id")
    if not valid_id(device):
        raise CloudError("请检查 installation.yaml 中的 installation_id。")
    sync = Path(fields.get("sync_dir", folder / "sync"))
    if not sync.is_absolute():
        raise CloudError("请在 installation.yaml 中使用绝对路径 sync_dir，或使用默认目录。")
    return device, sync


def idle_seconds():
    if sys.platform == "win32":
        class LastInput(ctypes.Structure):
            _fields_ = [("size", ctypes.c_uint32), ("tick", ctypes.c_uint32)]
        info = LastInput(ctypes.sizeof(LastInput), 0)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            raise CloudError("无法读取空闲时间，已跳过本轮自动同步。")
        return ((ctypes.windll.kernel32.GetTickCount() - info.tick) & 0xffffffff) / 1000
    result = subprocess.run(["/usr/sbin/ioreg", "-c", "IOHIDSystem", "-r", "-d", "1"],
                            capture_output=True, timeout=5)
    match = re.search(rb'"HIDIdleTime"\s*=\s*(\d+)', result.stdout)
    if not match:
        raise CloudError("无法读取空闲时间，已跳过本轮自动同步。")
    return int(match[1]) / 1e9


def stamp(path):
    try:
        s = path.stat()
        return s.st_mtime_ns, s.st_size, s.st_ino
    except FileNotFoundError:
        return None


class Native:
    def __init__(self, folder, exe, *, mac=False, automatic=False):
        self.folder = folder
        self.exe = exe
        self.mac = mac
        self.automatic = automatic
        self.device, self.sync = installation(folder)
        self.snapshot = self.sync / self.device / SNAPSHOT

    def run(self, *args):
        if self.automatic and idle_seconds() < 60:
            raise CloudError("电脑正在使用，已推迟本轮自动同步。")
        if installation(self.folder) != (self.device, self.sync):
            raise CloudError("Rime 安装信息已更改，请重新配置同步。")
        # Do not kill the IME half-way through a database merge.
        proc = subprocess.run([self.exe, *args], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if proc.returncode:
            raise CloudError("Rime 同步失败，请确认输入法版本，等部署或其他同步结束再试。")

    def export(self):
        if not (self.folder / (DATABASE + ".userdb")).is_dir():
            return None
        before = stamp(self.snapshot)
        if self.mac:
            # Squirrel posts a notification and exits before the backup is written.
            self.run("--sync")
        else:
            self.run("/dict", "backup", DATABASE)
        deadline = time.monotonic() + (30 if self.mac else 2)
        while time.monotonic() < deadline:
            version = stamp(self.snapshot)
            if version and version != before and version[1] > 0:
                if version[1] > MAX_FILE:
                    raise CloudError("本机学习词快照超过 4 MiB。")
                if self.mac:
                    time.sleep(0.35)
                text = self.snapshot.read_text(encoding="utf-8-sig")
                if stamp(self.snapshot) == version:
                    validate(text, self.device)
                    return text
            time.sleep(0.15)
        raise CloudError("未检测到新的 Rime 快照，请启用输入法并检查同步目录。")

    def merge(self, peers):
        # Never turn a server-supplied id into a filename. Temporary directories
        # only hold validated snapshot data and cannot overwrite other sync peers.
        from contextlib import ExitStack
        if self.mac:
            if not (self.folder / (DATABASE + ".userdb")).is_dir():
                raise CloudError("请先在鼠须管用双拼选词一次，建立本地学习词库后再同步。")
            self.sync.mkdir(parents=True, exist_ok=True)
        with ExitStack() as stack:
            for peer, text in peers.items():
                validate(text, peer)
                root = stack.enter_context(tempfile.TemporaryDirectory(
                    prefix="rime-cloud-", dir=self.sync if self.mac else None))
                source = Path(root) / SNAPSHOT
                source.write_text(text, encoding="utf-8", newline="\n")
                if not self.mac:
                    self.run("/dict", "restore", str(source))
            merged = self.export()
            if merged is None:
                raise CloudError("Rime 未建立本地学习词库，请先用双拼选词再同步。")
            return merged
