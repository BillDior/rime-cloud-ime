"""Stdlib HTTP server combining WebDAV sync (/dav/*), dict management API (/api/*), and Web UI."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from email.utils import formatdate
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse
import xml.etree.ElementTree as ET

from dict_store import DictStore

WEB_UI_PATH = Path(__file__).with_name("web_ui.html")


def _xml_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _format_http_date(timestamp: float) -> str:
    return formatdate(timestamp, usegmt=True)


def _resolve_dav_path(sync_root: Path, url_path: str) -> Path | None:
    """Resolve a /dav/... URL path strictly inside sync_root, rejecting traversal attempts."""
    if not url_path.startswith("/dav"):
        return None
    rel_raw = url_path[len("/dav"):]
    rel = unquote(rel_raw)
    if "\x00" in rel or "\\" in rel:
        return None
    parts = [p for p in rel.split("/") if p]
    if any(p in (".", "..") for p in parts):
        return None
    candidate = sync_root.joinpath(*parts).resolve()
    try:
        candidate.relative_to(sync_root.resolve())
    except ValueError:
        return None
    return candidate


def _build_propfind_xml(sync_root: Path, target: Path, request_href: str, depth: str) -> bytes:
    """Build RFC 4918 multistatus XML response for Depth 0 or 1."""
    items: list[tuple[Path, str]] = []
    base_href = request_href.rstrip("/")
    if not base_href:
        base_href = "/dav"
    if target.is_dir():
        items.append((target, base_href + "/"))
        if depth != "0":
            for child in sorted(target.iterdir(), key=lambda p: p.name):
                if child.name.startswith(".") and child.name.endswith(".tmp"):
                    continue
                child_href = f"{base_href}/{quote(child.name)}"
                if child.is_dir():
                    child_href += "/"
                items.append((child, child_href))
    else:
        items.append((target, base_href))

    parts = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<D:multistatus xmlns:D="DAV:">',
    ]
    for path, href in items:
        stat = path.stat()
        last_mod = _format_http_date(stat.st_mtime)
        etag = f'"{stat.st_mtime_ns:x}-{stat.st_size:x}"'
        parts.append("<D:response>")
        parts.append(f"<D:href>{_xml_escape(href)}</D:href>")
        parts.append("<D:propstat><D:prop>")
        parts.append(f"<D:displayname>{_xml_escape(path.name if path != sync_root else 'dav')}</D:displayname>")
        parts.append(f"<D:getlastmodified>{last_mod}</D:getlastmodified>")
        parts.append(f"<D:getetag>{_xml_escape(etag)}</D:getetag>")
        if path.is_dir():
            parts.append("<D:resourcetype><D:collection/></D:resourcetype>")
        else:
            ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            parts.append("<D:resourcetype/>")
            parts.append(f"<D:getcontentlength>{stat.st_size}</D:getcontentlength>")
            parts.append(f"<D:getcontenttype>{_xml_escape(ctype)}</D:getcontenttype>")
        parts.append("</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat>")
        parts.append("</D:response>")
    parts.append("</D:multistatus>")
    return "\n".join(parts).encode("utf-8")


class RimeHubServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        store: DictStore,
        token: str,
        *,
        allow_anonymous: bool = False,
        web_ui_path: Path = WEB_UI_PATH,
    ) -> None:
        self.store = store
        self.token = token
        self.allow_anonymous = allow_anonymous
        self.web_ui_path = Path(web_ui_path)
        super().__init__(server_address, RimeHubHandler)


class RimeHubHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: RimeHubServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        if os.environ.get("RIME_HUB_QUIET") == "1":
            return
        super().log_message(format, *args)

    # ------------------------------------------------------------------
    # Response helpers
    # ------------------------------------------------------------------
    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str = "application/octet-stream",
        extra_headers: dict[str, str] | None = None,
        *,
        head_only: bool = False,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if not head_only and body:
            self.wfile.write(body)

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8")

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return b""
        return self.rfile.read(length)

    def _read_json(self) -> dict[str, Any]:
        raw = self._read_body()
        if not raw:
            return {}
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return data

    # ------------------------------------------------------------------
    # Authentication (Bearer token OR HTTP Basic user:<token>)
    # ------------------------------------------------------------------
    def _is_authorized(self) -> bool:
        if self.server.allow_anonymous:
            return True
        if not self.server.token:
            return False
        auth = self.headers.get("Authorization", "")
        if not auth:
            return False
        if auth.startswith("Bearer "):
            candidate = auth[len("Bearer "):].strip()
            return hmac.compare_digest(candidate, self.server.token)
        if auth.startswith("Basic "):
            encoded = auth[len("Basic "):].strip()
            try:
                decoded = base64.b64decode(encoded).decode("utf-8")
            except Exception:
                return False
            if ":" not in decoded:
                return False
            _, password = decoded.split(":", 1)
            return hmac.compare_digest(password, self.server.token)
        return False

    def _require_auth(self) -> bool:
        if self._is_authorized():
            return True
        body = json.dumps({"error": "unauthorized"}).encode("utf-8")
        self._send_bytes(
            401,
            body,
            "application/json; charset=utf-8",
            {"WWW-Authenticate": 'Basic realm="rime-hub"'},
        )
        return False

    # ------------------------------------------------------------------
    # Dispatchers
    # ------------------------------------------------------------------
    def do_OPTIONS(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path.startswith("/dav"):
            self._send_bytes(
                200,
                b"",
                "text/plain; charset=utf-8",
                {
                    "DAV": "1",
                    "MS-Author-Via": "DAV",
                    "Allow": "OPTIONS, GET, HEAD, PUT, DELETE, MKCOL, PROPFIND, MOVE",
                },
            )
            return
        self._send_bytes(
            204,
            b"",
            "text/plain; charset=utf-8",
            {"Allow": "OPTIONS, GET, HEAD, POST, DELETE"},
        )

    def do_HEAD(self) -> None:  # noqa: N802
        self._handle_get_or_head(head_only=True)

    def do_GET(self) -> None:  # noqa: N802
        self._handle_get_or_head(head_only=False)

    def _handle_get_or_head(self, *, head_only: bool) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/health":
            body = json.dumps(
                {
                    "status": "ok",
                    "service": "rime-hub",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
            ).encode("utf-8")
            self._send_bytes(200, body, "application/json; charset=utf-8", head_only=head_only)
            return

        if path in ("/", "/index.html"):
            if self.server.web_ui_path.exists():
                content = self.server.web_ui_path.read_bytes()
                self._send_bytes(200, content, "text/html; charset=utf-8", head_only=head_only)
            else:
                self._send_bytes(404, b"Web UI missing", "text/plain; charset=utf-8", head_only=head_only)
            return

        if path.startswith("/dav"):
            if not self._require_auth():
                return
            self._dav_get(path, head_only=head_only)
            return

        if path.startswith("/api/"):
            if not self._require_auth():
                return
            self._api_get(path, qs)
            return

        self._send_json(404, {"error": "not_found"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if not parsed.path.startswith("/api/"):
            self._send_json(404, {"error": "not_found"})
            return
        if not self._require_auth():
            return
        try:
            payload = self._read_json()
        except Exception as exc:
            self._send_json(400, {"error": str(exc)})
            return
        self._api_post(parsed.path, payload)

    def do_PUT(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if not parsed.path.startswith("/dav"):
            self._send_json(405, {"error": "method_not_allowed"})
            return
        if not self._require_auth():
            return
        self._dav_put(parsed.path)

    def do_DELETE(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path.startswith("/dav"):
            if not self._require_auth():
                return
            self._dav_delete(parsed.path)
            return
        if parsed.path.startswith("/api/"):
            if not self._require_auth():
                return
            qs = parse_qs(parsed.query)
            self._api_delete(parsed.path, qs)
            return
        self._send_json(404, {"error": "not_found"})

    def do_MKCOL(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if not parsed.path.startswith("/dav"):
            self._send_json(405, {"error": "method_not_allowed"})
            return
        if not self._require_auth():
            return
        self._dav_mkcol(parsed.path)

    def do_PROPFIND(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if not parsed.path.startswith("/dav"):
            self._send_json(405, {"error": "method_not_allowed"})
            return
        if not self._require_auth():
            return
        self._dav_propfind(parsed.path)

    def do_MOVE(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if not parsed.path.startswith("/dav"):
            self._send_json(405, {"error": "method_not_allowed"})
            return
        if not self._require_auth():
            return
        self._dav_move(parsed.path)

    # ------------------------------------------------------------------
    # REST API handlers
    # ------------------------------------------------------------------
    def _api_get(self, path: str, qs: dict[str, list[str]]) -> None:
        query = (qs.get("q") or [""])[0]
        if path == "/api/dict":
            self._send_json(200, {"items": self.server.store.list_dict(query)})
            return
        if path == "/api/dict/export":
            content = self.server.store.export_dict_yaml().encode("utf-8")
            self._send_bytes(
                200,
                content,
                "text/yaml; charset=utf-8",
                {"Content-Disposition": 'attachment; filename="my_custom.dict.yaml"'},
            )
            return
        if path == "/api/phrases":
            self._send_json(200, {"items": self.server.store.list_phrases(query)})
            return
        if path == "/api/userdb":
            include_banned = (qs.get("include_banned") or ["0"])[0] == "1"
            self._send_json(
                200,
                {
                    "items": self.server.store.aggregate_userdb(query, include_banned=include_banned),
                    "devices": self.server.store.list_devices(),
                    "blacklist": self.server.store.list_blacklist(),
                },
            )
            return
        if path == "/api/devices":
            self._send_json(200, {"devices": self.server.store.list_devices()})
            return
        self._send_json(404, {"error": "not_found"})

    def _api_post(self, path: str, payload: dict[str, Any]) -> None:
        try:
            if path == "/api/dict":
                item = self.server.store.upsert_dict_entry(
                    word=str(payload.get("word", "")),
                    pinyin=payload.get("pinyin"),
                    weight=int(payload.get("weight", 100)),
                )
                self._send_json(201, {"item": item})
                return
            if path == "/api/phrases":
                item = self.server.store.upsert_phrase(
                    text=str(payload.get("text", "")),
                    code=str(payload.get("code", "")),
                    weight=int(payload.get("weight", 10)),
                )
                self._send_json(201, {"item": item})
                return
            if path == "/api/userdb/promote":
                item = self.server.store.promote_word(
                    word=str(payload.get("word", "")),
                    pinyin=str(payload.get("pinyin", "")),
                    weight=int(payload["weight"]) if payload.get("weight") is not None else None,
                )
                self._send_json(201, {"item": item})
                return
            if path == "/api/userdb/ban":
                result = self.server.store.ban_word(
                    word=str(payload.get("word", "")),
                    pinyin=payload.get("pinyin"),
                )
                self._send_json(200, result)
                return
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
            return
        self._send_json(404, {"error": "not_found"})

    def _api_delete(self, path: str, qs: dict[str, list[str]]) -> None:
        body: dict[str, Any] = {}
        if self.headers.get("Content-Length"):
            try:
                body = self._read_json()
            except Exception as exc:
                self._send_json(400, {"error": str(exc)})
                return
        if path == "/api/dict":
            word = str(body.get("word") or (qs.get("word") or [""])[0])
            pinyin = body.get("pinyin") or (qs.get("pinyin") or [None])[0]
            if not word:
                self._send_json(400, {"error": "缺少 word 参数"})
                return
            removed = self.server.store.delete_dict_entry(word, pinyin)
            self._send_json(200, {"removed": removed})
            return
        if path == "/api/phrases":
            text = str(body.get("text") or (qs.get("text") or [""])[0])
            code = body.get("code") or (qs.get("code") or [None])[0]
            if not text:
                self._send_json(400, {"error": "缺少 text 参数"})
                return
            removed = self.server.store.delete_phrase(text, code)
            self._send_json(200, {"removed": removed})
            return
        self._send_json(404, {"error": "not_found"})

    # ------------------------------------------------------------------
    # WebDAV handlers (/dav/*)
    # ------------------------------------------------------------------
    def _dav_get(self, url_path: str, *, head_only: bool) -> None:
        target = _resolve_dav_path(self.server.store.sync_dir, url_path)
        if target is None:
            self._send_json(403, {"error": "forbidden_path"})
            return
        if not target.exists():
            self._send_json(404, {"error": "not_found"})
            return
        if target.is_dir():
            listing = "\n".join(sorted(p.name for p in target.iterdir())).encode("utf-8")
            self._send_bytes(200, listing, "text/plain; charset=utf-8", head_only=head_only)
            return
        stat = target.stat()
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        data = target.read_bytes()
        self._send_bytes(
            200,
            data,
            ctype,
            {
                "ETag": f'"{stat.st_mtime_ns:x}-{stat.st_size:x}"',
                "Last-Modified": _format_http_date(stat.st_mtime),
            },
            head_only=head_only,
        )

    def _dav_put(self, url_path: str) -> None:
        target = _resolve_dav_path(self.server.store.sync_dir, url_path)
        if target is None or target == self.server.store.sync_dir:
            self._send_json(403, {"error": "forbidden_path"})
            return
        if target.is_dir():
            self._send_json(409, {"error": "target_is_directory"})
            return
        existed = target.exists()
        payload = self._read_body()
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(payload)
            os.replace(tmp_name, target)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise
        self._send_bytes(204 if existed else 201, b"", "text/plain; charset=utf-8")

    def _dav_mkcol(self, url_path: str) -> None:
        target = _resolve_dav_path(self.server.store.sync_dir, url_path)
        if target is None:
            self._send_json(403, {"error": "forbidden_path"})
            return
        if target.exists():
            self._send_json(405, {"error": "already_exists"})
            return
        if not target.parent.exists():
            self._send_json(409, {"error": "parent_missing"})
            return
        target.mkdir(parents=False, exist_ok=False)
        self._send_bytes(201, b"", "text/plain; charset=utf-8")

    def _dav_delete(self, url_path: str) -> None:
        target = _resolve_dav_path(self.server.store.sync_dir, url_path)
        if target is None or target == self.server.store.sync_dir:
            self._send_json(403, {"error": "forbidden_path"})
            return
        if not target.exists():
            self._send_json(404, {"error": "not_found"})
            return
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        self._send_bytes(204, b"", "text/plain; charset=utf-8")

    def _dav_propfind(self, url_path: str) -> None:
        target = _resolve_dav_path(self.server.store.sync_dir, url_path)
        if target is None:
            self._send_json(403, {"error": "forbidden_path"})
            return
        # Drain optional XML request body cleanly
        body = self._read_body()
        if body:
            try:
                ET.fromstring(body)
            except ET.ParseError:
                pass
        if not target.exists():
            self._send_json(404, {"error": "not_found"})
            return
        depth = self.headers.get("Depth", "1").strip()
        if depth not in ("0", "1"):
            depth = "1"
        xml_bytes = _build_propfind_xml(self.server.store.sync_dir, target, url_path, depth)
        self._send_bytes(
            207,
            xml_bytes,
            "application/xml; charset=utf-8",
            {"DAV": "1"},
        )

    def _dav_move(self, url_path: str) -> None:
        src = _resolve_dav_path(self.server.store.sync_dir, url_path)
        dest_header = self.headers.get("Destination", "").strip()
        if src is None or src == self.server.store.sync_dir or not dest_header:
            self._send_json(400, {"error": "invalid_move_request"})
            return
        dest_parsed = urlparse(dest_header)
        dst = _resolve_dav_path(self.server.store.sync_dir, dest_parsed.path)
        if dst is None or dst == self.server.store.sync_dir:
            self._send_json(403, {"error": "forbidden_destination"})
            return
        if not src.exists():
            self._send_json(404, {"error": "not_found"})
            return
        overwrite = self.headers.get("Overwrite", "T").upper() != "F"
        if dst.exists() and not overwrite:
            self._send_json(412, {"error": "destination_exists"})
            return
        dst.parent.mkdir(parents=True, exist_ok=True)
        existed = dst.exists()
        if dst.exists() and dst.is_dir():
            shutil.rmtree(dst)
        shutil.move(str(src), str(dst))
        self._send_bytes(204 if existed else 201, b"", "text/plain; charset=utf-8")


def main() -> None:
    host = os.environ.get("RIME_HUB_HOST", "0.0.0.0")
    port = int(os.environ.get("RIME_HUB_PORT", "8780"))
    data_dir = Path(os.environ.get("RIME_HUB_DATA_DIR", "/data/dicts"))
    sync_dir = Path(os.environ.get("RIME_HUB_SYNC_DIR", "/data/sync"))
    token = os.environ.get("RIME_HUB_TOKEN", "").strip()
    if not token:
        raise SystemExit("ERROR: RIME_HUB_TOKEN environment variable is required")
    store = DictStore(data_dir=data_dir, sync_dir=sync_dir)
    server = RimeHubServer((host, port), store=store, token=token)
    print(f"rime-hub listening on http://{host}:{port} (data={data_dir}, sync={sync_dir})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
