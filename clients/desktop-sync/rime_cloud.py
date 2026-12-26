"""Rime Hub snapshot exchange. Network requests never include an entire Rime directory."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import http.client
import ipaddress
import json
import re
import ssl
from urllib.parse import urlsplit

DATABASE = "my_rime_ice"
SNAPSHOT = DATABASE + ".userdb.txt"
MAX_FILE = 4 * 1024 * 1024
MAX_PEERS = 12 * 1024 * 1024
MAX_REPLY = 6 * MAX_PEERS + 65536  # JSON escaping
RESTORE = "rime-hub-restore"
MANAGED = "rime-hub-managed"


class CloudError(Exception):
    """Safe to display. Never include server responses, word records or credentials."""


def digest(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def fingerprint(key: str) -> str:
    return "-".join(re.findall(".{4}", digest(key)[:16].upper()))


def valid_id(name, *, peer=False):
    return (isinstance(name, str) and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name))
            and (peer or name not in (MANAGED, RESTORE)))


def validate(text, device):
    if (not isinstance(text, str) or len(text.encode()) > MAX_FILE or "\0" in text
            or "\r" in text.replace("\r\n", "")):
        raise CloudError("快照为空、格式错误或超过 4 MiB。")
    expected = {"#@/db_name": DATABASE, "#@/db_type": "userdb", "#@/user_id": device}
    found = set()
    count = 0
    for line in text.replace("\r\n", "\n").split("\n"):
        if not line:
            continue
        if line.startswith("#"):
            key, _, value = line.partition("\t")
            if key.startswith(tuple(expected)) and key not in expected:
                raise CloudError("快照的 Rime 标识格式错误。")
            if key in expected:
                if value != expected[key] or key in found:
                    raise CloudError("快照的词库名称、类型或设备标识不匹配。")
                found.add(key)
            continue
        fields = line.split("\t")
        if (len(fields) != 3 or not fields[0].strip() or not fields[1]
                or not re.search(r"\bc=-?\d+\b", fields[2])):
            raise CloudError("快照记录格式错误，已停止同步。")
        if re.search(r"\bc=[1-9]\d*\b", fields[2]):
            count += 1
    if found != expected.keys():
        raise CloudError("快照缺少 Rime 标识。")
    return count


@dataclass(frozen=True)
class Profile:
    url: str
    certificate: str = ""

    @classmethod
    def parse(cls, data):
        if not isinstance(data, dict) or data.keys() - {"url", "certificate"}:
            raise CloudError("只接受包含 url 和可选 certificate 的手机配置。")
        url = data.get("url")
        cert = data.get("certificate", "")
        if not isinstance(url, str) or not re.fullmatch(r"https://[A-Za-z0-9.:\[\]-]+/?", url):
            raise CloudError("请填写不含路径、账号和参数的 HTTPS 地址。")
        try:
            parsed = urlsplit(url)
            host = parsed.hostname
            if not host or parsed.netloc.endswith(":") or parsed.port == 0:
                raise ValueError
            try:
                ipaddress.ip_address(host)
            except ValueError:
                if len(host) > 253 or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x)
                                         for x in host.split(".")):
                    raise ValueError
            if not isinstance(cert, str):
                raise ValueError
            if cert:
                if not re.fullmatch(r"-----BEGIN CERTIFICATE-----[A-Za-z0-9+/=\s]+-----END CERTIFICATE-----", cert.strip()):
                    raise ValueError
                ssl.create_default_context(cadata=cert.strip())
        except (ValueError, ssl.SSLError):
            raise CloudError("服务器地址或证书无效。") from None
        return cls(url.rstrip("/"), cert.strip())


class Client:
    def __init__(self, profile: Profile, key: str):
        self.endpoint = urlsplit(profile.url)
        self.context = ssl.create_default_context(cadata=profile.certificate or None)
        self.pin = ssl.PEM_cert_to_DER_cert(profile.certificate) if profile.certificate else None
        self.key = key

    def _post(self, path, data):
        body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
        conn = http.client.HTTPSConnection(self.endpoint.hostname, self.endpoint.port or 443,
                                           context=self.context, timeout=20)
        try:
            conn.connect()
            if self.pin and conn.sock.getpeercert(binary_form=True) != self.pin:
                raise CloudError("服务器证书与导入的证书不一致。")
            conn.request("POST", path, body, {"Authorization": "Bearer " + self.key,
                                               "Content-Type": "application/json"})
            response = conn.getresponse()
            if response.status not in ((200, 202) if path == "/v1/pair" else (200,)):
                raise CloudError({401: "设备认证失败。", 403: "设备尚未授权或授权已撤销。",
                                  409: "设备标识冲突，请在管理页核对旧设备。", 413: "词库超过服务端限制。"}
                                 .get(response.status, f"服务器拒绝请求（HTTP {response.status}）。"))
            raw = response.read(MAX_REPLY + 1)
            if len(raw) > MAX_REPLY:
                raise CloudError("服务端响应过大。")
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise CloudError("服务器回执格式错误。")
            return value
        except ssl.SSLError:
            raise CloudError("HTTPS 证书校验失败，请核对服务器地址和证书。") from None
        except (http.client.HTTPException, OSError):
            raise CloudError("连接失败，请检查网络和服务器，稍后重试。") from None
        except (ValueError, RecursionError):
            raise CloudError("服务器返回的内容不是有效的同步回执。") from None
        finally:
            conn.close()

    def pair(self, device):
        approved = self._post("/v1/pair", {"id": device}).get("approved")
        if not isinstance(approved, bool):
            raise CloudError("未收到有效的配对回执。")
        return approved

    def exchange(self, device, base, text):
        data = {"id": device, "base": base}
        if text is not None:
            data["snapshot"] = text
        return self._post("/v1/sync", data)


def check_reply(reply, device):
    base, peers = reply.get("base"), reply.get("peers")
    saved, conflict = reply.get("saved"), reply.get("merge")
    if (not isinstance(base, str) or (base and not re.fullmatch("[a-f0-9]{64}", base))
            or not isinstance(peers, dict) or not isinstance(saved, bool) or not isinstance(conflict, bool)
            or conflict != (RESTORE in peers) or (saved and conflict)
            or bool(base) != (saved or conflict) or len(peers) > 256):
        raise CloudError("云端回执字段不匹配。")
    total = 0
    for peer, text in peers.items():
        if not valid_id(peer, peer=True) or peer == device:
            raise CloudError("云端快照设备标识无效。")
        validate(text, peer)
        total += len(text.encode())
        if total > MAX_PEERS:
            raise CloudError("云端快照合计超过 12 MiB。")
    return base, peers, saved, conflict


def record_keys(text):
    for line in text.split("\n"):
        if line.strip() and not line.startswith("#"):
            code, word, _ = line.split("\t")
            yield code.strip(), word


def synchronize(client, native, base: str, peers_digest: str = ""):
    """Return a receipt only after the final export matches the server's saved version."""
    device = native.device
    if not client.pair(device):
        raise CloudError("请在管理页核对设备指纹并允许同步，然后再次点击立即同步。")
    text = native.export()
    if text is None or digest(text) != base:
        peers_digest = ""
    for _ in range(3):
        count = validate(text, device) if text is not None else 0
        reply = client.exchange(device, base, text)
        new_base, peers, saved, conflict = check_reply(reply, device)
        # The restore peer is only present during conflict resolution.
        revision = digest(json.dumps({k: v for k, v in peers.items() if k != RESTORE},
                                     sort_keys=True, ensure_ascii=False))
        if peers and (conflict or revision != peers_digest):
            merged = native.merge(peers)
            validate(merged, device)
            present = set(record_keys(merged))
            for snapshot in [text or "", *peers.values()]:
                if any(entry not in present for entry in record_keys(snapshot)):
                    raise CloudError("合并后的词库缺少记录，已停止后续上传。请检查输入法和同步目录。")
            peers_digest = revision
            if conflict or merged != text:
                text, base = merged, new_base
                continue
        if saved and text is not None and new_base == digest(text):
            return {"base": new_base, "peers_digest": revision, "count": count, "saved": True}
        if not saved and not new_base and text is None and not peers:
            return {"base": "", "peers_digest": "", "count": 0, "saved": False}
        raise CloudError("云端未确认保存当前快照，请检查词库后重试。")
    raise CloudError("本机和云端仍有差异，稍后再次同步。")
