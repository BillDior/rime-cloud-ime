"""Private administration, device enrollment and the public snapshot protocol."""
from __future__ import annotations

from collections import OrderedDict
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import socket
import socketserver
import ssl
import tarfile
import threading
import time

from dict_store import DictStore, _atomic_write_text
from server import RimeHubHandler, WEB_UI_PATH

NAME = "my_rime_ice.userdb.txt"
MAX_FILE = 4 * 1024 * 1024
MAX_TOTAL = 12 * 1024 * 1024
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
KEY = re.compile(r"[0-9a-f]{64}")
MANAGED = "rime-hub-managed"


def digest(s):
    return sha256(s.encode("utf-8")).hexdigest()


def check_snapshot(data, device):
    if not isinstance(data, str) or len(data.encode()) > MAX_FILE or "\x00" in data:
        raise ValueError
    lines = data.splitlines()
    if not {"#@/db_name\tmy_rime_ice", "#@/db_type\tuserdb", "#@/user_id\t" + device}.issubset(lines):
        raise ValueError
    for line in lines:
        if line.startswith("#@/user_id") and line != "#@/user_id\t" + device:
            raise ValueError
        if line.startswith("#@/db_name") and line != "#@/db_name\tmy_rime_ice":
            raise ValueError
        if line and not line.startswith("#"):
            fields = line.split("\t")
            if len(fields) != 3 or not fields[0].strip() or not fields[1] or not re.search(r"\bc=-?\d+\b", fields[2]):
                raise ValueError


def entries(text):
    return any(row and not row.startswith("#") for row in text.splitlines())


def apply_bans(text, banned):
    if not banned:
        return text
    out = []
    for row in text.splitlines():
        parts = row.split("\t")
        if not row.startswith("#") and len(parts) == 3 and parts[1] in banned:
            parts[2] = re.sub(r"\bc=-?\d+\b", "c=-1000000", parts[2])
        out.append("\t".join(parts))
    return "\n".join(out) + "\n"


LINKS_FILE = "associations-v1.json"
LINKS_LIMIT = 1500
WORD = re.compile(r"[\u3400-\u9fff]{1,4}")


def clean_links(rows, banned):
    """Accept only bounded aggregate statistics, never session text or a history."""
    if not isinstance(rows, list) or len(rows) > LINKS_LIMIT:
        raise ValueError
    result, seen = [], set()
    now = int(time.time() * 1000)
    for row in rows:
        if not isinstance(row, list) or len(row) != 6:
            raise ValueError
        left, right, count, day, flag, changed = row
        if (not all(isinstance(w, str) and WORD.fullmatch(w) for w in (left, right))
                or not all(type(x) is int for x in (count, day, flag, changed))
                or not 0 <= count <= 1000000 or not 0 <= day <= now // 86400000 + 2
                or flag not in (-2, -1, 0, 1) or not 0 <= changed <= now + 172800000
                or (flag == 0 and count < 2 and changed == 0) or (flag != 0 and changed == 0)
                or (left, right) in seen):
            raise ValueError
        seen.add((left, right))
        if not banned.intersection((left, right, left + right)):
            result.append(row)
    return result


def link_exchange(store, device, rows, banned):
    # One replacement snapshot per owner. Only send the sum of *other* owners.
    # The client never uploads that sum. Retrying a sync cannot double the counts.
    own = clean_links(rows, banned)
    path = store.sync_dir / device / LINKS_FILE
    combined = {}
    for other in sorted(store.sync_dir.glob("*/" + LINKS_FILE)):
        if other == path or other.is_symlink() or other.parent.is_symlink():
            continue
        for left, right, count, day, flag, changed in clean_links(
                json.loads(other.read_text(encoding="utf-8")), banned):
            pair = (left, right)
            entry = combined.setdefault(pair, [left, right, 0, 0, 0, 0])
            entry[2] = min(1000000, entry[2] + count)
            entry[3] = max(entry[3], day)
            if (changed, -flag) > (entry[5], -entry[4]):
                entry[4:] = [flag, changed]
    peers = sorted(combined.values(), key=lambda r: (bool(r[4]), r[5], r[3], r[2]), reverse=True)
    body = json.dumps(own, ensure_ascii=False, separators=(",", ":"))
    if not path.exists() or path.read_text(encoding="utf-8") != body:
        _atomic_write_text(path, body)
    return {"accepted": len(own), "others": peers[:LINKS_LIMIT]}


class Hub:
    def __init__(self, root: Path):
        self.root = root
        self.store = DictStore(root / "dicts", root / "sync")
        self.lock = self.store._lock
        self.registry = root / "devices.json"
        self.devices = json.loads(self.registry.read_text()) if self.registry.exists() else {}
        self.pending = OrderedDict()
        self.lab = None

    def expire(self):
        for key, req in list(self.pending.items()):
            if req["until"] < time.monotonic():
                del self.pending[key]

    def pair(self, key, device):
        if not isinstance(device, str) or not ID.fullmatch(device) or device in (MANAGED, "rime-hub-restore"):
            raise ValueError
        with self.lock:
            self.expire()
            if key in self.devices:
                return (200, {"approved": True}) if self.devices[key]["id"] == device else (409, {})
            self.pending[key] = {"id": device, "until": time.monotonic() + 1800}
            self.pending.move_to_end(key)
            while len(self.pending) > 64:
                self.pending.popitem(last=False)
            return 202, {"approved": False}

    def listing(self):
        with self.lock:
            self.expire()
            return {"pending": {k: v["id"] for k, v in self.pending.items()}, "devices": self.devices}

    def authorize(self, key, action):
        with self.lock:
            self.expire()
            devices = self.devices.copy()
            if action == "revoke":
                devices.pop(key, None)
            elif action in ("approve", "lab") and key in self.pending:
                device = self.pending[key]["id"]
                if any(v["id"] == device for v in devices.values()) or len(devices) >= 16:
                    raise ValueError
                devices[key] = {"id": device, "lab": action == "lab"}
            else:
                raise ValueError
            _atomic_write_text(self.registry, json.dumps(devices))
            self.pending.pop(key, None)
            self.devices = devices

    def archive(self, store, device, text):
        history = store.sync_dir.parent / "history" / device
        # Preserve the first pre-change copy of each UTC day, never the live database.
        path = history / time.strftime("%Y%m%d.txt", time.gmtime())
        if not path.exists():
            _atomic_write_text(path, text)
            for old in sorted(history.glob("????????.txt"))[:-14]:
                old.unlink()

    def before_ban(self):
        for path in self.store.sync_dir.glob("*/" + NAME):
            self.archive(self.store, path.parent.name, path.read_text(encoding="utf-8"))

    @staticmethod
    def managed(store, banned, tombstones):
        rows = {(it["pinyin"], it["word"]): max(1, min(it["weight"], 100000))
                for it in store.list_dict() if it["word"] not in banned}
        rows.update({key: -1000000 for key in tombstones})
        if not rows:
            return ""
        return ("# Rime user dictionary\n#@/db_name\tmy_rime_ice\n#@/db_type\tuserdb\n"
                "#@/tick\t1\n#@/user_id\t" + MANAGED + "\n" +
                "".join(f"{code} \t{word}\tc={count} d=1 t=1\n"
                        for (code, word), count in sorted(rows.items())))

    def exchange(self, key, req):
        with self.lock:
            member = self.devices.get(key)
            if not member:
                return 403, {}
            device = member["id"]
            if req.get("id") != device:
                return 403, {}
            store = self.store
            if member["lab"]:
                if not self.lab:
                    lab = self.root / "lab"
                    self.lab = DictStore(lab / "dicts", lab / "sync")
                store = self.lab
            here = store.sync_dir / device / NAME
            old = here.read_text(encoding="utf-8") if here.exists() else ""
            incoming = req.get("snapshot")
            banned = set(store.list_blacklist())
            peers = {}
            tombstones = set()
            if incoming is not None:
                check_snapshot(incoming, device)
                incoming = apply_bans(incoming, banned)
            current = digest(old) if old else ""
            conflict = old and old != incoming and current != req.get("base")
            if old and entries(old) and (not incoming or not entries(incoming)):
                conflict = True
            data = old if conflict or not incoming else incoming
            total = len(data.encode())
            for path in store.sync_dir.glob("*/" + NAME):
                if path == here:
                    continue
                other = path.parent.name
                snap = path.read_text(encoding="utf-8")
                check_snapshot(snap, other)
                total += len(snap.encode())
                peers[other] = apply_bans(snap, banned)
            if conflict:
                # Native Rime skips its own sync directory. Present the missing revision as a peer.
                peers["rime-hub-restore"] = old.replace("#@/user_id\t" + device, "#@/user_id\trime-hub-restore")
            if banned:
                for snap in [*peers.values(), data]:
                    for line in snap.splitlines():
                        parts = line.split("\t")
                        if not line.startswith("#") and len(parts) == 3 and parts[1] in banned:
                            tombstones.add((parts[0].strip(), parts[1]))
            managed = self.managed(store, banned, tombstones)
            if managed:
                peers[MANAGED] = managed
            if total + len(managed.encode()) > MAX_TOTAL or len(managed.encode()) > MAX_FILE:
                return 413, {}
            extra = {}
            if "linksV1" in req:
                extra["linksV1"] = link_exchange(store, device, req["linksV1"], banned)
            if data and old != data:
                if old:
                    self.archive(store, device, old)
                _atomic_write_text(here, data)
            return 200, {"base": digest(data) if data else "", "peers": peers,
                         "merge": bool(conflict), "saved": bool(data) and not conflict, **extra}


class Public(BaseHTTPRequestHandler):
    server_version = "Rime"
    sys_version = ""
    # Keep headers and small replies in a single TLS write.
    wbufsize = 16384

    def log_message(self, *args):
        pass

    def reply(self, status, payload):
        raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self.reply(200, {"ok": True}) if self.path == "/health" else self.reply(404, {})

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.reply(400, {})
        if self.headers.get("Transfer-Encoding") or length < 0:
            return self.reply(400, {})
        # Closing a socket with an unread request body can reset a short error response.
        # Only drain small requests before authenticating the device.
        body = self.rfile.read(length) if length <= 4096 else None
        if self.path not in ("/v1/pair", "/v1/sync"):
            return self.reply(404, {})
        auth = self.headers.get("Authorization", "")
        if not re.fullmatch(r"Bearer [0-9a-f]{64}", auth):
            return self.reply(401, {})
        key = digest(auth[7:])
        hub = self.server.hub
        if self.path == "/v1/sync" and key not in hub.devices:
            return self.reply(403, {})
        try:
            if not 0 < length <= (512 if self.path == "/v1/pair" else MAX_FILE * 2):
                return self.reply(413, {})
            data = json.loads(body if body is not None else self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError
            result = hub.pair(key, data.get("id")) if self.path == "/v1/pair" else hub.exchange(key, data)
        except (ValueError, TypeError, RecursionError):
            return self.reply(400, {})
        self.reply(*result)


class TLS(ThreadingHTTPServer):
    def __init__(self, addr, hub, ctx):
        self.hub = hub
        self.ctx = ctx
        self.slots = threading.BoundedSemaphore(8)
        super().__init__(addr, Public)

    def process_request(self, request, addr):
        if self.slots.acquire(blocking=False):
            super().process_request(request, addr)
        else:
            request.close()

    def process_request_thread(self, request, addr):
        try:
            request.settimeout(20)
            with self.ctx.wrap_socket(request, server_side=True) as sock:
                self.finish_request(sock, addr)
        except OSError:
            pass
        finally:
            request.close()
            self.slots.release()


class Admin(RimeHubHandler):
    def _handle_get_or_head(self, *, head_only):
        if self.path == "/":
            page = WEB_UI_PATH.read_bytes().replace(b"<head>", b'<head><meta name="rime-private" content="ssh">')
            return self._send_bytes(200, page, "text/html; charset=utf-8", head_only=head_only)
        super()._handle_get_or_head(head_only=head_only)

    def address_string(self):
        return "ssh"

    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        super().end_headers()

    def _is_authorized(self):
        return (self.headers.get("X-Rime-Admin") == "1"
                and self.headers.get("Host") == "127.0.0.1:18781"
                and self.headers.get("Origin", "http://127.0.0.1:18781") == "http://127.0.0.1:18781"
                and self.path.startswith("/api/"))

    def _api_get(self, path, qs):
        if path == "/api/pair":
            return self._send_json(200, self.server.hub.listing())
        super()._api_get(path, qs)

    def _api_post(self, path, payload):
        if path == "/api/pair":
            try:
                self.server.hub.authorize(payload["key"], payload["action"])
            except (KeyError, TypeError, ValueError):
                return self._send_json(409, {"error": "请求已过期或设备 ID 重复"})
            return self._send_json(200, {"ok": True})
        if path == "/api/userdb/ban":
            with self.server.hub.lock:
                self.server.hub.before_ban()
                return super()._api_post(path, payload)
        super()._api_post(path, payload)


class Backup(socketserver.BaseRequestHandler):
    def handle(self):
        hub = self.server.hub
        self.request.settimeout(45)
        with hub.lock, self.request.makefile("wb") as stream, tarfile.open(fileobj=stream, mode="w|gz") as tar:
            for directory in (hub.store.data_dir, hub.store.sync_dir):
                for path in sorted(directory.rglob("*")):
                    if path.is_file() and not path.is_symlink() and not path.name.startswith("."):
                        tar.add(path, arcname=str(path.relative_to(hub.root)), recursive=False)


def local(path, handler, hub):
    class UnixServer(socketserver.ThreadingUnixStreamServer):
        daemon_threads = True
    Path(path).unlink(missing_ok=True)
    service = UnixServer(path, handler)
    service.hub = hub
    service.store = hub.store
    service.web_ui_path = WEB_UI_PATH
    os.chmod(path, 0o660)
    threading.Thread(target=service.serve_forever, daemon=True).start()
    return service


def main():
    hub = Hub(Path("/var/lib/rime-hub"))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain("/etc/rime-hub/public.crt", "/etc/rime-hub/server.key")
    admin = local("/var/lib/rime-admin/control.sock", Admin, hub)
    backup = local("/var/lib/rime-export/backup.sock", Backup, hub)
    with TLS(("0.0.0.0", 18780), hub, ctx) as public:
        public.serve_forever()


if __name__ == "__main__":
    main()
