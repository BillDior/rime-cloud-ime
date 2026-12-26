"""Stdlib OpenAI-compatible ASR HTTP server wrapping SenseVoice via sherpa-onnx."""

from __future__ import annotations

from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
from typing import Any
from urllib.parse import urlparse

from recognizer import RecognizerBackend, SherpaSenseVoiceRecognizer, normalize_audio_to_16k_wav, sanitize_transcript

MAX_UPLOAD_BYTES = 25 * 1024 * 1024


def parse_multipart_form(content_type: str, body: bytes) -> tuple[dict[str, str], dict[str, tuple[str, bytes]]]:
    """Parse multipart/form-data strictly via stdlib email.parser (no deprecated cgi module)."""
    header = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1")
    msg = BytesParser(policy=policy.default).parsebytes(header + body)
    if not msg.is_multipart():
        raise ValueError("请求体不是有效的 multipart/form-data")
    fields: dict[str, str] = {}
    files: dict[str, tuple[str, bytes]] = {}
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        filename = part.get_filename()
        payload = part.get_payload(decode=True) or b""
        if filename is not None:
            files[name] = (filename, payload)
        else:
            charset = part.get_content_charset() or "utf-8"
            fields[name] = payload.decode(charset, errors="replace")
    return fields, files


class VoiceASRServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        recognizer: RecognizerBackend,
        *,
        api_key: str = "",
        model_name: str = "sensevoice-small",
    ) -> None:
        self.recognizer = recognizer
        self.api_key = api_key
        self.model_name = model_name
        super().__init__(server_address, VoiceASRHandler)


class VoiceASRHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: VoiceASRServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        if os.environ.get("VOICE_ASR_QUIET") == "1":
            return
        super().log_message(format, *args)

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8")

    def _is_authorized(self) -> bool:
        if not self.server.api_key:
            return True
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return False
        candidate = auth[len("Bearer "):].strip()
        return hmac.compare_digest(candidate, self.server.api_key)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            self._send_json(
                200,
                {
                    "status": "ok",
                    "service": "voice-asr",
                    "model": self.server.model_name,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
            )
            return
        if parsed.path == "/v1/models":
            if not self._is_authorized():
                self._send_json(401, {"error": {"message": "unauthorized"}})
                return
            self._send_json(200, {"data": [{"id": self.server.model_name, "object": "model"}]})
            return
        self._send_json(404, {"error": {"message": "not_found"}})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path != "/v1/audio/transcriptions":
            self._send_json(404, {"error": {"message": "not_found"}})
            return
        if not self._is_authorized():
            self._send_bytes(
                401,
                json.dumps({"error": {"message": "unauthorized"}}).encode("utf-8"),
                "application/json; charset=utf-8",
                {"WWW-Authenticate": "Bearer"},
            )
            return

        content_length = int(self.headers.get("Content-Length", "0") or "0")
        if content_length <= 0:
            self._send_json(400, {"error": {"message": "empty_body"}})
            return
        if content_length > MAX_UPLOAD_BYTES:
            self._send_json(413, {"error": {"message": "file_too_large"}})
            return

        content_type = self.headers.get("Content-Type", "")
        raw_body = self.rfile.read(content_length)
        try:
            fields, files = parse_multipart_form(content_type, raw_body)
        except Exception as exc:
            self._send_json(400, {"error": {"message": str(exc)}})
            return

        if "file" not in files:
            self._send_json(400, {"error": {"message": "missing_file_field"}})
            return

        filename, file_bytes = files["file"]
        if not file_bytes:
            self._send_json(400, {"error": {"message": "empty_audio_file"}})
            return

        language = (fields.get("language") or "auto").strip() or "auto"
        response_format = (fields.get("response_format") or "json").strip().lower()
        suffix = Path(filename).suffix or ".wav"

        with tempfile.TemporaryDirectory(prefix="voice_asr_") as tmp_dir:
            src_path = Path(tmp_dir) / f"upload{suffix}"
            wav_path = Path(tmp_dir) / "normalized.wav"
            src_path.write_bytes(file_bytes)
            try:
                normalize_audio_to_16k_wav(src_path, wav_path)
                text = sanitize_transcript(self.server.recognizer.transcribe(wav_path, language=language))
            except Exception as exc:
                self._send_json(500, {"error": {"message": str(exc)}})
                return

        if response_format == "text":
            self._send_bytes(200, text.encode("utf-8"), "text/plain; charset=utf-8")
            return
        self._send_json(200, {"text": text})


def main() -> None:
    host = os.environ.get("VOICE_ASR_HOST", "0.0.0.0")
    port = int(os.environ.get("VOICE_ASR_PORT", "8781"))
    model_dir = Path(os.environ.get("SENSEVOICE_MODEL_DIR", "/models/sensevoice"))
    num_threads = int(os.environ.get("SENSEVOICE_THREADS", "2"))
    api_key = os.environ.get("ASR_API_KEY", "").strip()
    if not api_key:
        print("WARNING: ASR_API_KEY is empty; endpoint accepts unauthenticated requests", flush=True)
    recognizer = SherpaSenseVoiceRecognizer(model_dir=model_dir, num_threads=num_threads, use_itn=True)
    server = VoiceASRServer((host, port), recognizer=recognizer, api_key=api_key)
    print(f"voice-asr listening on http://{host}:{port} (model={model_dir}, threads={num_threads})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
