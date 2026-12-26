"""SenseVoice-Small speech recognizer wrapper using sherpa-onnx with ffmpeg/WAV normalization."""

from __future__ import annotations

from pathlib import Path
import re
import shutil
import subprocess
from typing import Protocol
import wave

_TAG_RE = re.compile(r"<\|[^|>]+\|>")
_WS_RE = re.compile(r"\s+")


def sanitize_transcript(text: str) -> str:
    """Remove SenseVoice control/emotion/event tags and normalize whitespace."""
    cleaned = _TAG_RE.sub("", text or "")
    cleaned = _WS_RE.sub(" ", cleaned).strip()
    return cleaned


def is_16k_mono_pcm_wav(path: Path) -> bool:
    """Return True if path is already a valid 16kHz, mono, 16-bit PCM WAV file."""
    try:
        with wave.open(str(path), "rb") as wf:
            return (
                wf.getnchannels() == 1
                and wf.getsampwidth() == 2
                and wf.getframerate() == 16000
                and wf.getcomptype() == "NONE"
            )
    except (wave.Error, OSError):
        return False


def normalize_audio_to_16k_wav(src_path: Path, dst_path: Path) -> Path:
    """Convert audio file to 16kHz mono 16-bit PCM WAV, fast-pathing compliant WAV inputs."""
    src = Path(src_path)
    dst = Path(dst_path)
    if is_16k_mono_pcm_wav(src):
        if src.resolve() != dst.resolve():
            shutil.copyfile(src, dst)
        return dst

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("输入音频非 16kHz 单声道 PCM WAV，且当前环境未安装 ffmpeg")

    proc = subprocess.run(
        [
            ffmpeg_bin,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(src),
            "-ar",
            "16000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(dst),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg 转码失败: {proc.stderr.strip()}")
    return dst


class RecognizerBackend(Protocol):
    def transcribe(self, wav_path: Path, language: str = "auto") -> str:
        """Transcribe a 16kHz mono PCM WAV file into plain text."""


class SherpaSenseVoiceRecognizer:
    """Offline SenseVoice recognizer backed by sherpa-onnx ONNXRuntime."""

    def __init__(self, model_dir: Path, num_threads: int = 2, use_itn: bool = True) -> None:
        import sherpa_onnx  # type: ignore
        import soundfile as sf  # type: ignore

        self._sf = sf
        model_dir = Path(model_dir)
        model_int8 = model_dir / "model.int8.onnx"
        model_fp32 = model_dir / "model.onnx"
        model_path = model_int8 if model_int8.exists() else model_fp32
        tokens_path = model_dir / "tokens.txt"
        if not model_path.exists() or not tokens_path.exists():
            raise FileNotFoundError(
                f"未找到 SenseVoice 模型文件（期望 {model_dir}/model.int8.onnx 或 model.onnx 及 tokens.txt）"
            )
        self._recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(model_path),
            tokens=str(tokens_path),
            num_threads=max(1, int(num_threads)),
            use_itn=bool(use_itn),
            debug=False,
        )

    def transcribe(self, wav_path: Path, language: str = "auto") -> str:
        samples, sample_rate = self._sf.read(str(wav_path), dtype="float32")
        if getattr(samples, "ndim", 1) > 1:
            samples = samples[:, 0]
        if sample_rate != 16000:
            raise ValueError(f"期望 16000Hz 采样率，实际为 {sample_rate}Hz")
        stream = self._recognizer.create_stream()
        stream.accept_waveform(sample_rate, samples)
        self._recognizer.decode(stream)
        return sanitize_transcript(stream.result.text)
