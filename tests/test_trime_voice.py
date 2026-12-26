"""Offline checks for the distributable standalone keyboard."""
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
try:
    import build_trime as build
finally:
    sys.path.pop(0)


class VoicePackaging(unittest.TestCase):
    def test_kit_has_only_public_payload(self):
        with tempfile.TemporaryDirectory() as folder:
            apk = Path(folder) / f"trime-zrm17-v{build.VERSION}-arm64.apk"
            apk.write_bytes(b"synthetic")
            kit = build.write_kit(apk)
            with zipfile.ZipFile(kit) as z:
                self.assertEqual(set(z.namelist()), {
                    apk.name, "install.cmd", "START.md", "SHA256.txt", "VOICE-NOTICES.md",
                })
                for name in ("install.cmd", "START.md"):
                    instructions = z.read(name).decode("utf8")
                    self.assertIn(apk.name, instructions)
                    self.assertIn(str(build.VERSION_CODE), instructions)
                self.assertEqual(z.read("SHA256.txt").decode().split(), [build.digest(apk), apk.name])

    def test_reject_unexpected_libraries_and_models(self):
        with tempfile.TemporaryDirectory() as folder:
            for extra in (None, "lib/x86/libtest.so", "lib/arm64-v8a/libonnxruntime.so",
                          "assets/encoder.onnx", "assets/voice-key.v1", "assets/model.zip"):
                apk = Path(folder) / "app.apk"
                with zipfile.ZipFile(apk, "w") as z:
                    for name in ("librime_jni.so", "libsherpa-onnx-jni.so"):
                        z.writestr("lib/arm64-v8a/" + name, b"test")
                    if extra:
                        z.writestr(extra, b"test")
                if extra:
                    with self.assertRaises(ValueError):
                        build.check_voice_apk(apk)
                else:
                    build.check_voice_apk(apk)

    def test_version_and_dependency_pins(self):
        patch = build.PATCH.read_text(encoding="utf8")
        self.assertGreater(build.VERSION_CODE, 20270104)  # Last pre-1.0 build (v18)
        self.assertRegex(build.VERSION, r"^[0-9]+\.[0-9]+\.[0-9]+$")
        self.assertIn("clients/trime-bibi/version.properties", patch)
        self.assertIn('versionCode = clientVersion.getProperty("versionCode").toInt()', patch)
        self.assertIn('val buildVersionName = clientVersion.getProperty("versionName")', patch)
        self.assertIn("versionName = buildVersionName", patch)
        self.assertIn("const val VERSION_NAME = BuildConfig.BUILD_VERSION_NAME", patch)
        self.assertIn('isDebuggable = isolatedTypingTest', patch)
        for url, sha in build.VOICE_LIBS.items():
            self.assertIn(url.split("/")[-1], patch)
            self.assertRegex(sha, r"^[0-9a-f]{64}$")
