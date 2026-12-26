"""Cross-platform desktop voice client with ordered multi-endpoint failover."""

from __future__ import annotations

import argparse
import io
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
from typing import Any, Sequence
import urllib.error
import urllib.request
import uuid
import wave


def build_multipart_body(
    fields: dict[str, str],
    file_field: str,
    filename: str,
    file_bytes: bytes,
    content_type: str = "audio/wav",
) -> tuple[str, bytes]:
    """Encode a multipart/form-data payload using Python stdlib only."""
    boundary = f"----rimevoice{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n"
            ).encode("utf-8")
        )
    chunks.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode("utf-8")
    )
    chunks.append(file_bytes)
    chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return f"multipart/form-data; boundary={boundary}", b"".join(chunks)


def _normalize_endpoint(endpoint: str) -> str:
    ep = endpoint.rstrip("/")
    if ep.endswith("/v1/audio/transcriptions"):
        return ep
    if ep.endswith("/v1"):
        return f"{ep}/audio/transcriptions"
    return f"{ep}/v1/audio/transcriptions"


def transcribe_with_failover(
    wav_bytes: bytes,
    endpoints: Sequence[str],
    *,
    api_key: str = "",
    language: str = "auto",
    model: str = "sensevoice-small",
    filename: str = "audio.wav",
    timeout: float = 8.0,
) -> dict[str, str]:
    """Post audio to endpoints in order, falling back on connection/HTTP 5xx errors."""
    if not endpoints:
        raise ValueError("endpoints 列表不能为空")
    content_type, body = build_multipart_body(
        fields={"model": model, "language": language, "response_format": "json"},
        file_field="file",
        filename=filename,
        file_bytes=wav_bytes,
    )
    headers = {"Content-Type": content_type}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    errors: list[str] = []
    for raw_ep in endpoints:
        url = _normalize_endpoint(raw_ep)
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw_resp = resp.read().decode("utf-8")
                data = json.loads(raw_resp)
                text = str(data.get("text", "")).strip()
                return {"endpoint": raw_ep, "url": url, "text": text}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace").strip()
            errors.append(f"{url}: HTTP {exc.code} {detail}")
            if 400 <= exc.code < 500 and exc.code not in (408, 429):
                # Auth or client request error won't be fixed by retrying another mirror.
                break
        except Exception as exc:
            errors.append(f"{url}: {exc}")

    raise RuntimeError("所有语音节点均失败：\n" + "\n".join(errors))


def record_wav_bytes(duration_sec: float = 5.0, sample_rate: int = 16000) -> bytes:
    """Record mono 16kHz PCM audio using optional sounddevice dependency."""
    try:
        import sounddevice as sd  # type: ignore
    except ImportError as exc:
        raise RuntimeError("未安装 sounddevice，请先 pip install sounddevice numpy，或使用 --file 传入音频") from exc

    frames = int(duration_sec * sample_rate)
    audio = sd.rec(frames, samplerate=sample_rate, channels=1, dtype="int16")
    sd.wait()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(audio.tobytes())
    return buf.getvalue()


def copy_to_clipboard(text: str) -> bool:
    """Copy recognized text to clipboard using OS-native utility."""
    system = platform.system()
    try:
        if system == "Windows":
            subprocess.run(["clip"], input=text.encode("utf-16le"), check=True)
            return True
        if system == "Darwin":
            subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True)
            return True
        for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"]):
            try:
                subprocess.run(cmd, input=text.encode("utf-8"), check=True)
                return True
            except FileNotFoundError:
                continue
    except Exception:
        return False
    return False


def load_config(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="桌面端多路径故障转移 SenseVoice 语音输入客户端")
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("config.json"))
    parser.add_argument("--file", type=Path, help="直接转写指定音频文件（跳过麦克风录音）")
    parser.add_argument("--duration", type=float, default=5.0, help="录音时长（秒）")
    parser.add_argument("--language", default="auto", help="语言（auto/zh/en/yue）")
    parser.add_argument("--timeout", type=float, default=8.0, help="单节点超时（秒）")
    parser.add_argument("--copy", action="store_true", help="识别完成后复制到剪贴板")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    endpoints = list(cfg.get("endpoints") or [])
    api_key = str(cfg.get("api_key") or "")

    if args.file:
        wav_bytes = args.file.read_bytes()
        filename = args.file.name
    else:
        print(f"正在录音 {args.duration:.1f} 秒...", file=sys.stderr, flush=True)
        wav_bytes = record_wav_bytes(duration_sec=args.duration)
        filename = "recording.wav"

    result = transcribe_with_failover(
        wav_bytes,
        endpoints,
        api_key=api_key,
        language=args.language,
        filename=filename,
        timeout=args.timeout,
    )
    text = result["text"]
    print(text)
    if args.copy and text:
        copy_to_clipboard(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
