from __future__ import annotations

import http.client
import importlib.util
import io
import json
from pathlib import Path
import sys
import threading
import unittest
import wave

REPO_ROOT = Path(__file__).resolve().parent.parent
_ASR_DIR = REPO_ROOT / "services/voice-asr"
_CLIENT_DIR = REPO_ROOT / "clients/desktop-voice"
for _d in (str(_ASR_DIR), str(_CLIENT_DIR)):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import recognizer as asr_rec  # noqa: E402
import voice_input  # noqa: E402

_asr_spec = importlib.util.spec_from_file_location("voice_asr_server", _ASR_DIR / "server.py")
assert _asr_spec and _asr_spec.loader
asr_server = importlib.util.module_from_spec(_asr_spec)
sys.modules["voice_asr_server"] = asr_server
_asr_spec.loader.exec_module(asr_server)


def make_16k_mono_pcm_wav(duration_ms: int = 100) -> bytes:
    buf = io.BytesIO()
    num_frames = int(16000 * duration_ms / 1000)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * num_frames)
    return buf.getvalue()


class FakeSenseVoiceRecognizer:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls: list[str] = []

    def transcribe(self, wav_path: Path, language: str = "auto") -> str:
        self.calls.append(language)
        return self.reply


class TestVoiceASRAndClient(unittest.TestCase):
    def setUp(self) -> None:
        self.api_key = "synthetic-asr-key"
        self.mock_rec = FakeSenseVoiceRecognizer("<|zh|><|NEUTRAL|><|Speech|>你好，  世界！<|withitn|>")
        self.httpd = asr_server.VoiceASRServer(
            ("127.0.0.1", 0),
            recognizer=self.mock_rec,
            api_key=self.api_key,
        )
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)

    def _post_audio(
        self,
        wav_bytes: bytes,
        *,
        api_key: str | None = None,
        response_format: str = "json",
        language: str = "zh",
    ) -> tuple[int, str, bytes]:
        ctype, body = voice_input.build_multipart_body(
            fields={"model": "sensevoice-small", "language": language, "response_format": response_format},
            file_field="file",
            filename="sample.wav",
            file_bytes=wav_bytes,
        )
        headers = {"Content-Type": ctype}
        if api_key is not None:
            headers["Authorization"] = f"Bearer {api_key}"
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("POST", "/v1/audio/transcriptions", body=body, headers=headers)
            resp = conn.getresponse()
            return resp.status, resp.getheader("Content-Type", ""), resp.read()
        finally:
            conn.close()

    def test_sanitize_transcript_strips_sensevoice_tags(self) -> None:
        raw = "<|zh|><|HAPPY|><|Laughter|>  测试   语音转文字  <|woitn|>"
        self.assertEqual(asr_rec.sanitize_transcript(raw), "测试 语音转文字")

    def test_health_and_transcription_endpoints(self) -> None:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", "/health")
        resp = conn.getresponse()
        health = json.loads(resp.read().decode("utf-8"))
        conn.close()
        self.assertEqual(resp.status, 200)
        self.assertEqual(health["status"], "ok")

        wav = make_16k_mono_pcm_wav()

        # Unauthorized when missing or wrong key
        status, _, _ = self._post_audio(wav, api_key=None)
        self.assertEqual(status, 401)
        status, _, _ = self._post_audio(wav, api_key="wrong-key")
        self.assertEqual(status, 401)

        # JSON format
        status, ctype, data = self._post_audio(wav, api_key=self.api_key, response_format="json", language="zh")
        self.assertEqual(status, 200)
        self.assertIn("application/json", ctype)
        self.assertEqual(json.loads(data.decode("utf-8")), {"text": "你好， 世界！"})
        self.assertEqual(self.mock_rec.calls[-1], "zh")

        # Plain text format
        status, ctype, data = self._post_audio(wav, api_key=self.api_key, response_format="text")
        self.assertEqual(status, 200)
        self.assertIn("text/plain", ctype)
        self.assertEqual(data.decode("utf-8"), "你好， 世界！")

    def test_client_multi_endpoint_failover(self) -> None:
        wav = make_16k_mono_pcm_wav()
        dead_endpoint = "http://127.0.0.1:1"
        live_endpoint = f"http://127.0.0.1:{self.port}"
        res = voice_input.transcribe_with_failover(
            wav,
            [dead_endpoint, live_endpoint],
            api_key=self.api_key,
            language="auto",
            timeout=2.0,
        )
        self.assertEqual(res["endpoint"], live_endpoint)
        self.assertEqual(res["text"], "你好， 世界！")


if __name__ == "__main__":
    unittest.main()
