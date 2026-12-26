"""Verify that the Android strip uses the same reading order as the Lua processor."""
from pathlib import Path
from unittest.mock import patch
import hashlib
import json
import zipfile
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
try:
    import build_trime
    from build_bundle import _inject_live_syllable_keyboards, _parse_zrm17_syllables, _write_large_theme
finally:
    sys.path.pop(0)


class SpellingAssets(unittest.TestCase):
    def test_english_and_segmentation_assets(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)
            shared = target / "shared"
            for folder in ("en_dicts", "cn_dicts", "lua"):
                (shared / folder).mkdir(parents=True)
            (target / "zrm17").mkdir()
            schema = shared / "zrm_17key.schema.yaml"
            schema.write_text("  translators:\n    - script_translator\n", encoding="utf8")
            (shared / "cn_dicts/base.dict.yaml").write_text(
                "下班\txia ban\t200\n回家\thui jia\t300\n单\tdan\t100\n",
                encoding="utf8")
            (shared / "en_dicts/en.dict.yaml").write_text("hello\t1\nMixedCase\t1\n", encoding="utf8")
            (shared / "en_dicts/en_ext.dict.yaml").write_text("github\t1\nBad]]Word\t2\n", encoding="utf8")
            build_trime.smart_assets(target)
            data = (shared / "lua/zrm17_words.lua").read_text(encoding="ascii").splitlines()
            self.assertIn("hwlli hello", data)
            self.assertIn("firhyb GitHub", data)
            self.assertIn("mixwsxasw MixedCase", data)
            self.assertNotIn("github", " ".join(data))
            self.assertNotIn("Bad]]Word", " ".join(data))
            self.assertEqual((target / "zrm17/segments.txt").read_text(encoding="utf8").splitlines(),
                             ["回家", "下班"])
            content = schema.read_text(encoding="utf8")
            self.assertLess(content.index("zrm17_pinyin_picker*english"), content.index("script_translator"))

    def test_reading_slots_and_swipes(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)
            shared = target / "shared"
            (shared / "lua").mkdir(parents=True)
            (target / "zrm17").mkdir()
            for name in ("lua/zrm17_pinyin_picker.lua", "zrm17.trime.yaml"):
                shutil.copyfile(ROOT / "rime/android" / name, shared / name)
            script = shared / "lua/zrm17_pinyin_picker.lua"
            expected = _parse_zrm17_syllables(script)
            _inject_live_syllable_keyboards(shared)
            _write_large_theme(shared)
            self.assertIn("local native_strip = false", script.read_text(encoding="utf8"))
            build_trime.prepare_spelling_strip(target)
            self.assertIn("local native_strip = true", script.read_text(encoding="utf8"))
            rows = (target / "zrm17/readings.tsv").read_text(encoding="ascii").splitlines()
            actual = []
            for row in rows:
                code, *slots = row.split("\t")
                actual.append((code, [slot.split(":")[0] for slot in slots]))
                for slot in slots:
                    raw = slot.split(":")[1]
                    self.assertEqual(code, raw.translate(str.maketrans("etuodgkcn", "wryisfjxb")))
            self.assertEqual(expected, actual)
            self.assertIn("yw\tye:ye\tshe:ue\tshua:uw", rows)
            self.assertIn("hv\thui:hv", rows)
            for name in ("zrm17.trime.yaml", "zrm17_large.trime.yaml"):
                theme = (shared / name).read_text(encoding="utf8")
                self.assertNotIn("swipe_left: More_candidates", theme)
                self.assertNotIn("swipe_right: Prev_candidates", theme)
                self.assertIn("swipe_left:", theme)
                self.assertIn("long_click: Prev_syl_target", theme)

    def test_wanxiang_overlay_is_opt_in_and_verified(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            source = base / "trime"
            main = source / "app/src/main/assets"
            main.mkdir(parents=True)
            (main / "checksums.json").write_text('{"files":{"shared/default.yaml":"kept"}}')
            model = base / build_trime.GRAMMAR
            model.write_bytes(b"synthetic grammar")
            sha = hashlib.sha256(model.read_bytes()).hexdigest()
            with patch.multiple(build_trime, SOURCE=source, UPSTREAM=base / "rime-ice", GRAMMAR_SHA=sha):
                build_trime.grammar_assets()
                overlay = source / "build/wanxiang-assets"
                self.assertEqual([p.name for p in main.iterdir()], ["checksums.json"])
                files = json.loads((overlay / "checksums.json").read_text())["files"]
                self.assertEqual(files["shared/default.yaml"], "kept")
                self.assertEqual(files["shared/" + model.name], sha)
                cfg = (overlay / "shared/zrm_17key.custom.yaml").read_text(encoding="utf8")
                self.assertIn('"translator/contextual_suggestions": true', cfg)
                apk = base / "fixture.apk"
                with zipfile.ZipFile(apk, "w") as z:
                    for file in overlay.rglob("*"):
                        if file.is_file():
                            z.write(file, "assets/" + file.relative_to(overlay).as_posix())
                build_trime.check_grammar_apk(apk, True)
                with self.assertRaises(ValueError):
                    build_trime.check_grammar_apk(apk, False)
                model.write_bytes(b"bad input")
                with self.assertRaises(ValueError):
                    build_trime.grammar_assets()
