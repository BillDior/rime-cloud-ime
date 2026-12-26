from __future__ import annotations

from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_bundle  # noqa: E402
import build_desktop_sync  # noqa: E402
import import_baidu_dict  # noqa: E402
import import_contacts  # noqa: E402


class TestScripts(unittest.TestCase):
    def test_desktop_zipapp(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = build_desktop_sync.build_zipapp(Path(tmp))
            with zipfile.ZipFile(app) as archive:
                self.assertEqual(set(archive.namelist()), {"__main__.py", *build_bundle.SYNC_MODULES})
            subprocess.run([sys.executable, "-Es", app, "--help"], check=True, capture_output=True)
            code = ("import sys,plistlib;sys.path.insert(0,sys.argv[1]);import schedule;"
                    "assert plistlib.loads(schedule.agent())['ProgramArguments'][-2:]==[sys.argv[1],'tick']")
            subprocess.run([sys.executable, "-Es", "-c", code, str(app.resolve())], cwd=tmp, check=True)

    def test_sync_only_package_contains_just_client_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            with zipfile.ZipFile(build_bundle.build_sync_only(output)) as archive:
                files = {"cloud.py", "local_state.py", "native_rime.py", "rime_cloud.py",
                         "schedule.py", "CloudSync.cmd", "CloudSync.command", "README.md"}
                self.assertEqual(set(archive.namelist()), {"cloud-sync/" + name for name in files})
                command = archive.getinfo("cloud-sync/CloudSync.command")
                self.assertEqual((command.external_attr >> 16) & 0o777, 0o755)
                self.assertNotIn(b"\r", archive.read(command))

    def test_build_bundle_without_and_with_grammar(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rime_bundle_test_") as tmp:
            root = Path(tmp)
            upstream = root / "upstream"
            upstream.mkdir()
            (upstream / "rime_ice.schema.yaml").write_text("schema:\n  schema_id: rime_ice\n", encoding="utf-8")
            (upstream / "rime_ice.dict.yaml").write_text("---\nname: rime_ice\n...\n", encoding="utf-8")
            (upstream / "double_pinyin.schema.yaml").write_text("schema:\n  schema_id: double_pinyin\n", encoding="utf-8")
            (upstream / "installation.yaml").write_text("installation_id: should-not-copy\n", encoding="utf-8")
            (upstream / "cloud-sync").mkdir()
            (upstream / "cloud-sync/state.json").write_text("{}")
            en_dir = upstream / "en_dicts"
            en_dir.mkdir()
            (en_dir / "rime-cloud.json").write_text("{}")
            (en_dir / "cn_en_double_pinyin.txt").write_text(
                "# cn_en test\nB站\tbvj\t100\nMac电脑\tmacdn\t100\n",
                encoding="utf-8",
            )

            # Without grammar
            fixture = root / "rime-fixture"
            shutil.copytree(
                REPO_ROOT / "rime", fixture,
                ignore=shutil.ignore_patterns("custom_phrase_double.txt", "my_custom.dict.yaml", "my_contacts.dict.yaml"),
            )
            (fixture / "common/custom_phrase_double.txt").write_text("你好，世界！\tnhsj\t10\n", encoding="utf-8")
            out_no_gram = root / "dist_no_gram"
            out_no_gram.mkdir()
            (out_no_gram / "other-artifact").touch()
            built = build_bundle.build_bundles(
                rime_root=fixture,
                upstream_dir=upstream,
                output_dir=out_no_gram,
                grammar_path=None,
                make_zip=True,
            )
            self.assertTrue((built["windows"] / "weasel.custom.yaml").exists())
            self.assertFalse((built["windows"] / "squirrel.custom.yaml").exists())
            self.assertFalse((built["windows"] / "zrm_17key.schema.yaml").exists())
            self.assertFalse((built["windows"] / "installation.yaml").exists())
            self.assertFalse((built["windows"] / "en_dicts/rime-cloud.json").exists())
            self.assertTrue((out_no_gram / "other-artifact").exists())
            for system, launcher in (("windows", "CloudSync.cmd"), ("macos", "CloudSync.command")):
                with zipfile.ZipFile(out_no_gram / f"rime-{system}.zip") as archive:
                    self.assertIn("cloud-sync/cloud.py", archive.namelist())
                    self.assertIn("cloud-sync/" + launcher, archive.namelist())
                    self.assertEqual(sum(p.startswith("cloud-sync/") for p in archive.namelist()), 7)
            self.assertFalse((built["android"] / "cloud-sync").exists())

            self.assertTrue((built["macos"] / "squirrel.custom.yaml").exists())
            self.assertFalse((built["macos"] / "weasel.custom.yaml").exists())
            self.assertFalse((built["macos"] / "zrm_17key.schema.yaml").exists())

            self.assertTrue((built["android"] / "zrm_17key.schema.yaml").exists())
            self.assertTrue((built["android"] / "zrm17.trime.yaml").exists())
            self.assertTrue((built["android"] / "zrm17_large.trime.yaml").exists())
            self.assertTrue((built["android"] / "lua/zrm17_pinyin_picker.lua").exists())
            self.assertTrue((built["android"] / "my_rime_ice.dict.yaml").exists())
            self.assertFalse((built["android"] / "zrm_17key.custom.yaml").exists())
            large_text = (built["android"] / "zrm17_large.trime.yaml").read_text(encoding="utf-8")
            self.assertIn("舒展大键", large_text)
            self.assertIn("horizontal_gap: 5", large_text)
            self.assertIn("round_corner: 9", large_text)
            theme_text = (built["android"] / "zrm17.trime.yaml").read_text(encoding="utf-8")
            for text in (theme_text, large_text):
                self.assertLess(len(text), 3 * 1024 * 1024)
                self.assertIn("toggle: _zrm_alt_row", text)
            gen_theme = yaml.safe_load(theme_text)
            gen_pks = gen_theme["preset_keys"]
            gen_kbs = gen_theme["preset_keyboards"]
            lua = (built["android"] / "lua/zrm17_pinyin_picker.lua").read_text(encoding="utf-8")
            aliases = dict(re.findall(r'\["([a-z]{2})"\] = "([a-z]{2})"', lua.split("local ROW_ALIASES = {")[1].split("}")[0]))
            buckets = dict(build_bundle._parse_zrm17_syllables(
                REPO_ROOT / "rime/android/lua/zrm17_pinyin_picker.lua"
            ))
            self.assertEqual(len(buckets), 236)
            self.assertEqual(sum(len(x) > 1 for x in buckets.values()), 133)
            self.assertEqual(buckets["hv"], ["hui"])
            self.assertEqual(buckets["mz"], ["mei"])
            self.assertIn("she", buckets["yw"])
            for code17, pys in buckets.items():
                board = aliases.get(code17, code17)
                for prefix in ("s_", "w_", "p_"):
                    kb_id = f"{prefix}{board}"
                    self.assertIn(kb_id, gen_kbs)
                    kb = gen_kbs[kb_id]
                    self.assertIs(kb["lock"], False)
                    self.assertIs(kb["reset_ascii_mode"], True)
                    if prefix == "s_":
                        self.assertEqual(kb["landscape_keyboard"], f"w_{board}")
                    elif prefix == "w_":
                        self.assertEqual(kb["landscape_keyboard"], f"p_{board}")
                    else:
                        self.assertFalse(kb.get("landscape_keyboard"))
                    default_w = float(kb.get("width", 10.0))
                    row0_w = 0.0
                    cur_sum = 0.0
                    for key in kb["keys"]:
                        click = key.get("click")
                        if isinstance(click, str) and len(click) > 1:
                            self.assertIn(click, gen_pks, f"{kb_id} missing preset_key {click}")
                        w = float(key.get("width", default_w))
                        if cur_sum > 0 and cur_sum + w > 100.2:
                            self.assertAlmostEqual(cur_sum, 100.0, delta=0.1, msg=f"{kb_id} row sum {cur_sum}")
                            cur_sum = 0.0
                        cur_sum += w
                        if row0_w == 0.0 and cur_sum >= 99.9:
                            row0_w = cur_sum
                    self.assertAlmostEqual(cur_sum, 100.0, delta=0.1, msg=f"{kb_id} last row sum {cur_sum}")
                    keys = kb["keys"]
                    for idx, py in enumerate(pys):
                        action = gen_pks[keys[idx]["click"]]
                        self.assertEqual(action["states"][int(code17 in aliases)], py)
                        self.assertEqual(action["send"], f"F{5 + idx}")
                    self.assertEqual(keys[0]["long_click"], "Pick_character")
                    if len(pys) == 1:
                        self.assertEqual(keys[1]["click"], "Pick_character")
                    for key in keys[:6]:
                        self.assertEqual(key["swipe_left"], "More_candidates")
                        self.assertEqual(key["swipe_right"], "Prev_candidates")
                    self.assertEqual(keys[4]["long_click"], "Prev_syl_target")
                    if prefix != "s_":
                        self.assertEqual(keys[6]["click"], "Wide_plain_mode" if prefix == "w_" else "Wide_numpad_mode")

            phrase_17 = (built["android"] / "custom_phrase_zrm_17key.txt").read_text(encoding="utf-8")
            self.assertIn("你好，世界！\tbhsj\t10", phrase_17)
            self.assertTrue((built["android"] / "my_custom.dict.yaml").is_file())
            cn_en_17 = (built["android"] / "en_dicts/cn_en_zrm_17key.txt").read_text(encoding="utf-8")
            self.assertIn("B站\tbvj\t100", cn_en_17)
            self.assertIn("Mac电脑\tmaxsb\t100", cn_en_17)
            self.assertFalse((built["windows"] / "custom_phrase_zrm_17key.txt").exists())
            self.assertFalse((built["windows"] / "en_dicts/cn_en_zrm_17key.txt").exists())

            dp_text = (built["windows"] / "double_pinyin.custom.yaml").read_text(encoding="utf-8")
            self.assertNotIn("grammar/language", dp_text)

            zip_path = out_no_gram / "rime-android.zip"
            self.assertTrue(zip_path.exists())
            with zipfile.ZipFile(zip_path, "r") as zf:
                self.assertIn("zrm17.trime.yaml", zf.namelist())

            # With grammar
            gram = root / "wanxiang-lts-zh-hans.gram"
            gram.write_bytes(b"fake-gram")
            out_gram = root / "dist_gram"
            built_g = build_bundle.build_bundles(
                upstream_dir=upstream,
                output_dir=out_gram,
                grammar_path=gram,
                make_zip=False,
            )
            self.assertTrue((built_g["windows"] / "wanxiang-lts-zh-hans.gram").exists())
            self.assertIn(
                '"grammar/language": wanxiang-lts-zh-hans',
                (built_g["windows"] / "rime_ice.custom.yaml").read_text(encoding="utf-8"),
            )
            self.assertTrue((built_g["android"] / "zrm_17key.custom.yaml").exists())
            self.assertTrue((built_g["android"] / "t9_pinyin.custom.yaml").exists())
            self.assertIn(
                '"grammar/language": wanxiang-lts-zh-hans',
                (built_g["android"] / "zrm_17key.custom.yaml").read_text(encoding="utf-8"),
            )
            self.assertIn(
                '"grammar/language": wanxiang-lts-zh-hans',
                (built_g["android"] / "t9_pinyin.custom.yaml").read_text(encoding="utf-8"),
            )

            # With extra curated domain cell dictionaries
            extra = root / "extra_dicts"
            cell_dir = extra / "cn_dicts_cell"
            cell_dir.mkdir(parents=True)
            (cell_dir / "idiom.dict.yaml").write_text(
                "---\nname: cn_dicts_cell/idiom\nsort: by_weight\n...\n厚积薄发\thou ji bo fa\t605\n",
                encoding="utf-8",
            )
            (cell_dir / "food.dict.yaml").write_text(
                "---\nname: cn_dicts_cell/food\nsort: by_weight\n...\n红烧肉\thong shao rou\t500\n",
                encoding="utf-8",
            )
            out_extra = root / "dist_extra"
            built_e = build_bundle.build_bundles(
                upstream_dir=upstream,
                output_dir=out_extra,
                grammar_path=None,
                extra_dicts_dir=extra,
                make_zip=False,
            )
            for plat in ("windows", "macos", "android"):
                self.assertTrue((built_e[plat] / "cn_dicts_cell/idiom.dict.yaml").exists())
                self.assertTrue((built_e[plat] / "cn_dicts_cell/food.dict.yaml").exists())
                my_dict_text = (built_e[plat] / "my_rime_ice.dict.yaml").read_text(encoding="utf-8")
                self.assertIn("- cn_dicts_cell/food", my_dict_text)
                self.assertIn("- cn_dicts_cell/idiom", my_dict_text)
                self.assertLess(
                    my_dict_text.index("- cn_dicts_cell/idiom"),
                    my_dict_text.index("- my_custom"),
                )

    def test_import_baidu_txt_and_rime_yaml(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rime_import_test_") as tmp:
            root = Path(tmp)
            dst = root / "my_custom.dict.yaml"
            dst.write_text(
                "---\nname: my_custom\nversion: \"1\"\nsort: by_weight\n...\n"
                "现有词\txian you ci\t50\n",
                encoding="utf-8",
            )

            baidu_txt = root / "baidu.txt"
            baidu_txt.write_text(
                "# Baidu PC export\n"
                "软路由\truan'lu'you\t200\n"
                "软路由\truan lu you\t150\n"          # duplicate, lower weight
                "单\tdan\t999\n"                      # too short (len 1)
                "超级无敌长的一个测试噪音词组啊\tchao\t1\n" # too long
                "abc\tabc\t10\n"                      # non-CJK
                "zi'ran'ma 自然码 300\n"              # space-separated format
                "现有词\txian you ci\t120\n",         # higher weight updates existing
                encoding="utf-8",
            )
            stats = import_baidu_dict.import_and_merge(baidu_txt, dst)
            self.assertEqual(stats["added"], 2)
            self.assertEqual(stats["total"], 3)
            out_text = dst.read_text(encoding="utf-8")
            self.assertIn("软路由\truan lu you\t200", out_text)
            self.assertIn("自然码\tzi ran ma\t300", out_text)
            self.assertIn("现有词\txian you ci\t120", out_text)
            self.assertNotIn("单\t", out_text)
            self.assertNotIn("abc\t", out_text)

            # Also test imewlconverter Rime YAML input
            imewl_yaml = root / "imewl.dict.yaml"
            imewl_yaml.write_text(
                "---\nname: imewl\nsort: by_weight\n...\n"
                "折叠屏\tzhe2 die2 ping2\t180\n",
                encoding="utf-8",
            )
            stats2 = import_baidu_dict.import_and_merge(imewl_yaml, dst)
            self.assertEqual(stats2["added"], 1)
            self.assertIn("折叠屏\tzhe die ping\t180", dst.read_text(encoding="utf-8"))

    def test_import_contacts_polyphones_and_vcard_and_bundle_injection(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rime_contacts_test_") as tmp:
            root = Path(tmp)
            dict_root = root / "cn_dicts"
            dict_root.mkdir()
            (dict_root / "8105.dict.yaml").write_text(
                "---\nname: 8105\nsort: by_weight\n...\n"
                "单\tdan\t900\n"
                "伟\twei\t800\n"
                "解\tjie\t900\n"
                "敏\tmin\t800\n"
                "曾\tceng\t900\n"
                "强\tqiang\t800\n"
                "明\tming\t800\n",
                encoding="utf-8",
            )
            vcf = (
                "BEGIN:VCARD\n"
                "VERSION:2.1\n"
                "FN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:=E5=8D=95=E4=BC=9F\n"
                "END:VCARD\n"
                "BEGIN:VCARD\n"
                "VERSION:3.0\n"
                "FN:解敏\n"
                "END:VCARD\n"
                "BEGIN:VCARD\n"
                "VERSION:3.0\n"
                "N:曾;强;;;\n"
                "END:VCARD\n"
                "BEGIN:VCARD\n"
                "VERSION:3.0\n"
                "FN:欧阳明\n"
                "END:VCARD\n"
                "BEGIN:VCARD\n"
                "VERSION:3.0\n"
                "FN:10086\n"
                "END:VCARD\n"
                "BEGIN:VCARD\n"
                "VERSION:3.0\n"
                "FN:Alice\n"
                "END:VCARD\n"
                "BEGIN:VCARD\n"
                "VERSION:3.0\n"
                "FN:甲\n"
                "END:VCARD\n"
            )
            names = import_contacts.parse_vcf_names(vcf)
            out_dict = root / "my_contacts.dict.yaml"
            stats = import_contacts.write_contacts_dict(names, out_dict, dict_root=dict_root, weight=500)
            self.assertEqual(stats["written"], 4)
            text = out_dict.read_text(encoding="utf-8")
            self.assertIn("单伟\tshan wei\t500", text)
            self.assertIn("解敏\txie min\t500", text)
            self.assertIn("曾强\tzeng qiang\t500", text)
            self.assertIn("欧阳明\tou yang ming\t500", text)
            self.assertNotIn("10086", text)
            self.assertNotIn("Alice", text)

            # Verify build_bundles injects my_contacts when present in rime_root/dicts
            fake_rime = root / "rime"
            import shutil
            shutil.copytree(REPO_ROOT / "rime", fake_rime)
            shutil.copy2(out_dict, fake_rime / "dicts" / "my_contacts.dict.yaml")
            upstream = root / "upstream"
            upstream.mkdir()
            (upstream / "rime_ice.schema.yaml").write_text("schema:\n  schema_id: rime_ice\n", encoding="utf-8")
            built = build_bundle.build_bundles(
                upstream_dir=upstream,
                output_dir=root / "dist",
                rime_root=fake_rime,
            )
            my_dict_text = (built["android"] / "my_rime_ice.dict.yaml").read_text(encoding="utf-8")
            self.assertIn("- my_contacts", my_dict_text)
            self.assertLess(my_dict_text.index("- my_contacts"), my_dict_text.index("- my_custom"))


if __name__ == "__main__":
    unittest.main()
