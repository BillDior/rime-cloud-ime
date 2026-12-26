from __future__ import annotations

from pathlib import Path
import re
import unittest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
RIME_ROOT = REPO_ROOT / "rime"
CANONICAL_17_KEYS = set("qwryipashfjlzxvbm")

# Comprehensive standard Mandarin pinyin syllable set (400+ syllables, no tones)
MANDARIN_SYLLABLES = [
    "a", "ai", "an", "ang", "ao",
    "ba", "bai", "ban", "bang", "bao", "bei", "ben", "beng", "bi", "bian", "biao", "bie", "bin", "bing", "bo", "bu",
    "ca", "cai", "can", "cang", "cao", "ce", "cen", "ceng", "ci", "cong", "cou", "cu", "cuan", "cui", "cun", "cuo",
    "cha", "chai", "chan", "chang", "chao", "che", "chen", "cheng", "chi", "chong", "chou", "chu", "chua", "chuai", "chuan", "chuang", "chui", "chun", "chuo",
    "da", "dai", "dan", "dang", "dao", "de", "dei", "den", "deng", "di", "dia", "dian", "diao", "die", "ding", "diu", "dong", "dou", "du", "duan", "dui", "dun", "duo",
    "e", "ei", "en", "eng", "er",
    "fa", "fan", "fang", "fei", "fen", "feng", "fiao", "fo", "fou", "fu",
    "ga", "gai", "gan", "gang", "gao", "ge", "gei", "gen", "geng", "gong", "gou", "gu", "gua", "guai", "guan", "guang", "gui", "gun", "guo",
    "ha", "hai", "han", "hang", "hao", "he", "hei", "hen", "heng", "hong", "hou", "hu", "hua", "huai", "huan", "huang", "hui", "hun", "huo",
    "ji", "jia", "jian", "jiang", "jiao", "jie", "jin", "jing", "jiong", "jiu", "ju", "juan", "jue", "jun",
    "ka", "kai", "kan", "kang", "kao", "ke", "kei", "ken", "keng", "kong", "kou", "ku", "kua", "kuai", "kuan", "kuang", "kui", "kun", "kuo",
    "la", "lai", "lan", "lang", "lao", "le", "lei", "leng", "li", "lia", "lian", "liang", "liao", "lie", "lin", "ling", "liu", "lo", "long", "lou", "lu", "luan", "lue", "lun", "luo", "lv",
    "ma", "mai", "man", "mang", "mao", "me", "mei", "men", "meng", "mi", "mian", "miao", "mie", "min", "ming", "miu", "mo", "mou", "mu",
    "na", "nai", "nan", "nang", "nao", "ne", "nei", "nen", "neng", "ni", "nian", "niang", "niao", "nie", "nin", "ning", "niu", "nong", "nou", "nu", "nuan", "nue", "nun", "nuo", "nv",
    "o", "ou",
    "pa", "pai", "pan", "pang", "pao", "pei", "pen", "peng", "pi", "pian", "piao", "pie", "pin", "ping", "po", "pou", "pu",
    "qi", "qia", "qian", "qiang", "qiao", "qie", "qin", "qing", "qiong", "qiu", "qu", "quan", "que", "qun",
    "ran", "rang", "rao", "re", "ren", "reng", "ri", "rong", "rou", "ru", "rua", "ruan", "rui", "run", "ruo",
    "sa", "sai", "san", "sang", "sao", "se", "sen", "seng", "si", "song", "sou", "su", "suan", "sui", "sun", "suo",
    "sha", "shai", "shan", "shang", "shao", "she", "shei", "shen", "sheng", "shi", "shou", "shu", "shua", "shuai", "shuan", "shuang", "shui", "shun", "shuo",
    "ta", "tai", "tan", "tang", "tao", "te", "tei", "teng", "ti", "tian", "tiao", "tie", "ting", "tong", "tou", "tu", "tuan", "tui", "tun", "tuo",
    "wa", "wai", "wan", "wang", "wei", "wen", "weng", "wo", "wu",
    "xi", "xia", "xian", "xiang", "xiao", "xie", "xin", "xing", "xiong", "xiu", "xu", "xuan", "xue", "xun",
    "ya", "yan", "yang", "yao", "ye", "yi", "yin", "ying", "yo", "yong", "you", "yu", "yuan", "yue", "yun",
    "za", "zai", "zan", "zang", "zao", "ze", "zei", "zen", "zeng", "zi", "zong", "zou", "zu", "zuan", "zui", "zun", "zuo",
    "zha", "zhai", "zhan", "zhang", "zhao", "zhe", "zhei", "zhen", "zheng", "zhi", "zhong", "zhou", "zhu", "zhua", "zhuai", "zhuan", "zhuang", "zhui", "zhun", "zhuo",
]


def _convert_backrefs(repl: str) -> str:
    return re.sub(r"\$(\d+)", lambda m: f"\\{m.group(1)}", repl)


def apply_rime_algebra(word: str, rules: list[str]) -> set[str]:
    """Faithful simulator for Rime speller/algebra: erase, derive, xform, xlit."""
    forms = {word}
    for rule in rules:
        op, rest = rule.split("/", 1)
        parts = rest.split("/")
        pattern, repl = parts[0], parts[1]
        next_forms: set[str] = set()
        if op == "erase":
            rx = re.compile(pattern)
            for f in forms:
                if not rx.search(f):
                    next_forms.add(f)
        elif op == "xform":
            rx = re.compile(pattern)
            py_repl = _convert_backrefs(repl)
            for f in forms:
                next_forms.add(rx.sub(py_repl, f))
        elif op in ("derive", "abbrev"):
            rx = re.compile(pattern)
            py_repl = _convert_backrefs(repl)
            for f in forms:
                next_forms.add(f)
                derived = rx.sub(py_repl, f)
                if derived != f:
                    next_forms.add(derived)
        elif op == "xlit":
            trans = str.maketrans(pattern, repl)
            for f in forms:
                next_forms.add(f.translate(trans))
        else:
            raise ValueError(f"Unsupported Rime algebra op: {op!r} in {rule!r}")
        forms = next_forms
    return forms


def load_yaml(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if path.name.endswith(".dict.yaml") and "---" in text and "..." in text:
        text = text.split("---", 1)[1].split("...", 1)[0]
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise AssertionError(f"{path} did not parse to a dict")
    return data


def split_keyboard_rows(kb: dict) -> list[list[dict]]:
    default_width = float(kb.get("width", 10.0))
    rows: list[list[dict]] = []
    cur_row: list[dict] = []
    cur_sum = 0.0
    for key in kb.get("keys", []):
        w = float(key.get("width", default_width))
        if cur_row and cur_sum + w > 100.2:
            rows.append(cur_row)
            cur_row = []
            cur_sum = 0.0
        cur_row.append(key)
        cur_sum += w
    if cur_row:
        rows.append(cur_row)
    return rows


class TestRimeConfigs(unittest.TestCase):
    def test_all_yaml_files_parse_cleanly(self) -> None:
        yaml_files = sorted(RIME_ROOT.rglob("*.yaml"))
        self.assertGreater(len(yaml_files), 8)
        for path in yaml_files:
            with self.subTest(path=str(path.relative_to(REPO_ROOT))):
                data = load_yaml(path)
                self.assertIsInstance(data, dict)

    def test_schema_separation_and_shared_dict(self) -> None:
        desktop = load_yaml(RIME_ROOT / "desktop/default.custom.yaml")["patch"]["schema_list"]
        desktop_ids = [item["schema"] for item in desktop]
        self.assertEqual(desktop_ids, ["double_pinyin", "rime_ice"])
        self.assertNotIn("zrm_17key", desktop_ids)

        android = load_yaml(RIME_ROOT / "android/default.custom.yaml")["patch"]["schema_list"]
        android_ids = [item["schema"] for item in android]
        self.assertEqual(android_ids, ["zrm_17key", "t9_pinyin", "rime_ice", "double_pinyin"])

        rime_ice_patch = load_yaml(RIME_ROOT / "common/rime_ice.custom.yaml")["patch"]
        dp_patch = load_yaml(RIME_ROOT / "common/double_pinyin.custom.yaml")["patch"]
        zrm17_schema = load_yaml(RIME_ROOT / "android/zrm_17key.schema.yaml")

        self.assertEqual(rime_ice_patch["translator/dictionary"], "my_rime_ice")
        self.assertEqual(dp_patch["translator/dictionary"], "my_rime_ice")
        self.assertEqual(zrm17_schema["translator"]["dictionary"], "my_rime_ice")

        prisms = {
            rime_ice_patch["translator/prism"],
            dp_patch["translator/prism"],
            zrm17_schema["translator"]["prism"],
        }
        self.assertEqual(prisms, {"rime_ice", "double_pinyin", "zrm_17key"})
        self.assertEqual(zrm17_schema["translator"]["preedit_format"], ["xform/_//"])
        self.assertEqual(zrm17_schema["translator"]["spelling_hints"], 8)
        self.assertTrue(zrm17_schema["translator"]["always_show_comments"])
        self.assertEqual(zrm17_schema["custom_phrase"]["user_dict"], "custom_phrase_zrm_17key")
        self.assertEqual(zrm17_schema["cn_en"]["user_dict"], "en_dicts/cn_en_zrm_17key")
        self.assertIn("lua_processor@*zrm17_pinyin_picker*processor", zrm17_schema["engine"]["processors"])
        self.assertNotIn("lua_translator@*zrm17_pinyin_picker*translator", zrm17_schema["engine"]["translators"])
        self.assertNotIn("lua_filter@*zrm17_pinyin_picker*filter", zrm17_schema["engine"]["filters"])
        switch_names = [s.get("name") for s in zrm17_schema.get("switches", [])]
        self.assertNotIn("single_char_only", switch_names)

        melt_patch = load_yaml(RIME_ROOT / "common/melt_eng.custom.yaml")["patch"]
        rad_patch = load_yaml(RIME_ROOT / "common/radical_pinyin.custom.yaml")["patch"]
        self.assertEqual(
            melt_patch["speller/algebra"]["__include"],
            "melt_eng.schema.yaml:/algebra_double_pinyin",
        )
        self.assertEqual(
            rad_patch["speller/algebra"]["__include"],
            "radical_pinyin.schema.yaml:/algebra_double_pinyin",
        )

        # Regression guard: librime does NOT recursively expand import_tables.
        my_dict = load_yaml(RIME_ROOT / "dicts/my_rime_ice.dict.yaml")
        self.assertEqual(
            my_dict["import_tables"],
            [
                "cn_dicts/8105",
                "cn_dicts/41448",
                "cn_dicts/base",
                "cn_dicts/ext",
                "cn_dicts/tencent",
                "cn_dicts/others",
                "my_custom",
            ],
        )

    def test_zrm_and_17key_algebra_all_mandarin_syllables(self) -> None:
        schema = load_yaml(RIME_ROOT / "android/zrm_17key.schema.yaml")
        rules_all = schema["speller"]["algebra"]
        derive_idx = rules_all.index("derive/^(.)(.)$/$1_$2/")
        rules_26 = rules_all[:derive_idx]

        # Test all 400+ Mandarin syllables produce both 2-char 17-key code and 3-char exact a_b lock code
        for syl in MANDARIN_SYLLABLES:
            out_26 = apply_rime_algebra(syl, rules_26)
            out_dual = apply_rime_algebra(syl, rules_all)
            self.assertTrue(out_26, f"26-key algebra dropped syllable {syl!r}")
            self.assertTrue(out_dual, f"dual algebra dropped syllable {syl!r}")
            out_17 = {c for c in out_dual if len(c) == 2}
            out_exact = {c for c in out_dual if len(c) == 3}
            self.assertTrue(out_17, f"missing 2-char 17-key code for {syl!r}: {out_dual}")
            self.assertTrue(out_exact, f"missing 3-char exact lock code for {syl!r}: {out_dual}")
            for code in out_26:
                self.assertEqual(len(code), 2, f"26-key {syl!r} -> {code!r} not length 2")
                self.assertTrue(code.isascii() and code.islower(), f"Bad 26-key code {code!r}")
            for code in out_17:
                self.assertTrue(
                    set(code).issubset(CANONICAL_17_KEYS),
                    f"17-key {syl!r} -> {code!r} contains non-17key chars: {set(code) - CANONICAL_17_KEYS}",
                )
            for code in out_exact:
                self.assertEqual(code[1], "_", f"exact lock code {code!r} missing underscore")
                self.assertIn(code[0] + code[2], out_26, f"exact lock code {code!r} mismatches 26-key {out_26}")

        # Spot-check exact canonical 17-key encodings & locked forms for common phrases
        expected_words = {
            "ni hao": [("bi", "n_i"), ("hj", "h_k")],
            "zhong guo": [("vs", "v_s"), ("fi", "g_o")],
            "zi ran ma": [("zi", "z_i"), ("rj", "r_j"), ("ma", "m_a")],
            "shuang pin": [("ys", "u_d"), ("pb", "p_n")],
            "zhe die ping": [("vw", "v_e"), ("sx", "d_x"), ("py", "p_y")],
        }
        for phrase, expected_pairs in expected_words.items():
            for syl, (exp17, exp_exact) in zip(phrase.split(), expected_pairs):
                got = apply_rime_algebra(syl, rules_all)
                self.assertIn(exp17, got, f"{syl!r} expected {exp17!r}, got {got}")
                self.assertIn(exp_exact, got, f"{syl!r} expected {exp_exact!r}, got {got}")

        # Verify Lua syllable picker tables contain key disambiguation buckets
        lua_text = (RIME_ROOT / "android/lua/zrm17_pinyin_picker.lua").read_text(encoding="utf-8")
        for needle in (
            '["bi"] = {',
            '{"bi","bi"}',
            '{"ni","ni"}',
            '{"bo","bo"}',
            '{"nuo","no"}',
            '["ry"] = {',
            '{"ru","ru"}',
            '{"tu","tu"}',
            '{"ting","ty"}',
            'select_notifier',
            'get_confirmed_position',
            'Shift+F9',
            'last_locked_idx(tokens)',
            'reopen_previous_segment',
        ):
            self.assertIn(needle, lua_text)

    def test_melt_eng_17key_folds_alphabet(self) -> None:
        schema = load_yaml(RIME_ROOT / "android/melt_eng_17key.schema.yaml")
        rules = schema["speller"]["algebra"]
        for ch in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ":
            out = apply_rime_algebra(ch, rules)
            self.assertEqual(len(out), 1)
            folded = next(iter(out))
            self.assertIn(folded, CANONICAL_17_KEYS)
        # Check sample English word folding
        self.assertEqual(apply_rime_algebra("Hello", rules), {"hwlli"})
        self.assertEqual(apply_rime_algebra("Code", rules), {"xisw"})

    def test_trime_theme_rows_keys_and_references(self) -> None:
        theme = load_yaml(RIME_ROOT / "android/zrm17.trime.yaml")
        preset_keys = theme["preset_keys"]
        preset_kbs = theme["preset_keyboards"]

        self.assertEqual(theme["config_version"], "3.1")
        schemes = theme["preset_color_schemes"]
        for scheme_id in ("default", "baidu_dark", "sky_light", "slate_dark", "amoled_dark"):
            self.assertIn(scheme_id, schemes)
        for scheme_id, colors in schemes.items():
            for link_key in ("dark_scheme", "light_scheme"):
                target = colors.get(link_key)
                if target:
                    self.assertIn(target, schemes, f"{scheme_id}.{link_key} -> missing {target}")
        self.assertTrue(theme["fallback_colors"])

        # Live Row 0 syllable picker, manual bar toggle, horizontal swipe & wide toggles
        self.assertEqual(preset_keys["Prev_syl_target"]["send"], "F1")
        self.assertEqual(preset_keys["Next_syl_target"]["send"], "F2")
        self.assertEqual(preset_keys["Show_syl_bar"]["send"], "F3")
        self.assertEqual(preset_keys["Unlock_syllable"]["send"], "F9")
        self.assertEqual(preset_keys["Unlock_syllable"]["label"], "重选")
        self.assertEqual(preset_keys["Wide_plain_mode"]["send"], "F10")
        self.assertEqual(preset_keys["Wide_numpad_mode"]["send"], "F11")
        self.assertEqual(preset_keys["Toggle_17key_layout"]["send"], "F12")
        self.assertEqual(preset_keys["Cancel_composing"]["send"], "Shift+F9")
        self.assertEqual(preset_keys["Clear_all_input"]["text"], "{Cancel_composing}{Control+a}{BackSpace}")
        self.assertEqual(preset_keys["Clear_all_input_ascii"]["text"], "{Control+a}{BackSpace}")
        self.assertEqual(preset_keys["Menu_keyboard"]["command"], "menu_keyboard")
        self.assertNotIn("Single_char", preset_keys)
        self.assertIn("Clear_input", preset_keys)
        self.assertIn("Split_syllable", preset_keys)
        for kb_id in ("zrm_17key", "zrm_17key_wide", "zrm_17key_plain"):
            letters = [k for k in preset_kbs[kb_id]["keys"] if k.get("combo", "").startswith("Roll_")]
            self.assertEqual(len(letters), 17)
            q = next(key for key in letters if key["click"] == "q")
            self.assertEqual(preset_keys[q["swipe_down"]]["commit"], ".")
            self.assertEqual(q["hint"], ".")
            self.assertTrue(any(k.get("click") == "Key_period_zh" for k in preset_kbs[kb_id]["keys"]))
            self.assertEqual(preset_keys["Key_period_zh"]["commit"], "。")
            seen = set()
            for key in letters:
                label = key["label"].lower()
                self.assertEqual(key["combo"], "Roll_" + key["click"])
                self.assertEqual(preset_keys[key["swipe_left"]]["commit"], label[0])
                self.assertEqual(preset_keys[key["swipe_right"]]["commit"], label[-1])
                seen.update(label)
            self.assertEqual(seen, set("abcdefghijklmnopqrstuvwxyz"))
            sym_keys = [k for k in preset_kbs[kb_id]["keys"] if k.get("click") == "Keyboard_symbols"]
            self.assertEqual(len(sym_keys), 1)
            self.assertIsNone(sym_keys[0].get("composing"), f"{kb_id} bottom-left should stay 符 while composing")

        # Voice assist is bound strictly to space long_click across all typing keyboards.
        self.assertIn("VOICE_ASSIST", preset_keys)
        self.assertEqual(preset_keys["VOICE_ASSIST"]["send"], "VOICE_ASSIST")
        for kb_id in ("zrm_17key", "zrm_17key_wide", "zrm_17key_plain", "t9_pinyin", "t9_pinyin_wide", "rime_ice", "qwerty_en", "qwerty_en_wide"):
            space_keys = [k for k in preset_kbs[kb_id]["keys"] if k.get("click") == "space"]
            self.assertEqual(len(space_keys), 1, f"{kb_id} expected exactly 1 space key")
            self.assertEqual(space_keys[0].get("long_click"), "VOICE_ASSIST", f"{kb_id} space missing VOICE_ASSIST")
            expected_swipe_up = "Keyboard_zh" if kb_id.startswith("qwerty_en") else "Keyboard_en"
            self.assertEqual(space_keys[0].get("swipe_up"), expected_swipe_up, f"{kb_id} space swipe_up mismatch")
            bs_keys = [k for k in preset_kbs[kb_id]["keys"] if k.get("click") == "BackSpace"]
            self.assertEqual(len(bs_keys), 1, f"{kb_id} expected 1 BackSpace key")
            expected_clear = "Clear_all_input_ascii" if kb_id.startswith("qwerty_en") else "Clear_all_input"
            self.assertEqual(bs_keys[0].get("swipe_up"), expected_clear, f"{kb_id} BackSpace missing {expected_clear}")
            self.assertIsNone(bs_keys[0].get("swipe_left"), f"{kb_id} BackSpace should not have swipe_left")

        for extra_kb in ("number", "symbols"):
            bs_keys = [k for k in preset_kbs[extra_kb]["keys"] if k.get("click") == "BackSpace"]
            self.assertEqual(bs_keys[0].get("swipe_up"), "Clear_all_input_ascii")

        # Verify Trime-native t9_pinyin schema (no Hamster-only t9_processor) and explicit schema toggle bindings
        zrm17_schema = load_yaml(RIME_ROOT / "android/zrm_17key.schema.yaml")
        trad_switch = [s for s in zrm17_schema["switches"] if s.get("name") == "traditionalization"]
        self.assertEqual(len(trad_switch), 1)
        self.assertEqual(trad_switch[0].get("reset"), 0)
        self.assertIn(
            {"when": "always", "accept": "Control+Shift+1", "select": "t9_pinyin"},
            zrm17_schema["key_binder"]["bindings"],
        )
        t9_schema = load_yaml(RIME_ROOT / "android/t9_pinyin.schema.yaml")
        self.assertNotIn("t9_processor", t9_schema["engine"]["processors"])
        self.assertEqual(t9_schema["translator"]["dictionary"], "my_rime_ice")
        self.assertEqual(t9_schema["translator"]["prism"], "t9_pinyin")
        self.assertIn(
            {"when": "always", "accept": "Control+Shift+1", "select": "zrm_17key"},
            t9_schema["key_binder"]["bindings"],
        )
        t9_rules = t9_schema["speller"]["algebra"]
        for syl in MANDARIN_SYLLABLES:
            out_t9 = apply_rime_algebra(syl, t9_rules)
            digit_forms = {c for c in out_t9 if c.isdigit()}
            self.assertTrue(digit_forms, f"t9_pinyin algebra produced no digit form for {syl!r}: {out_t9}")

        # Check all toolbar actions resolve
        tb = theme["tool_bar"]
        self.assertEqual(tb["primary_button"]["action"], "Menu_keyboard")
        tb_buttons = [tb["primary_button"], *tb["buttons"]]
        for btn in tb_buttons:
            self.assertIn(btn["action"], preset_keys)
            if btn.get("long_press_action"):
                self.assertIn(btn["long_press_action"], preset_keys)
        # Trime 3.3.13 ButtonsBarUi puts buttons[0] on the far right, then ROW_REVERSE.
        self.assertEqual(tb["buttons"][0]["action"], "Hide")
        tb_actions = {btn["action"] for btn in tb["buttons"]}
        self.assertEqual(
            tb_actions,
            {
                "Hide",
                "Sync",
                "clipboard_window",
                "Toggle_17key_layout",
                "liquid_keyboard_emoji",
                "Schema_switch",
            },
        )
        self.assertNotIn("IME_switch", tb_actions)
        self.assertIs(preset_kbs["zrm_17key_wide"]["lock"], False)
        self.assertIs(preset_kbs["zrm_17key_plain"]["lock"], False)
        self.assertFalse(preset_kbs["zrm_17key_plain"].get("landscape_keyboard"))
        self.assertEqual(preset_kbs["zrm_17key_alt"]["import_preset"], "zrm_17key_wide")
        self.assertEqual(preset_kbs["zrm_17key_alt"]["landscape_keyboard"], "zrm_17key_plain")
        wide_clicks = {k.get("click") for k in preset_kbs["zrm_17key_wide"]["keys"]}
        self.assertTrue({"Home", "End", "copy", "paste", "select_all", "Tab", "Wide_plain_mode"}.issubset(wide_clicks))
        plain_clicks = {k.get("click") for k in preset_kbs["zrm_17key_plain"]["keys"]}
        self.assertTrue({"Home", "End", "copy", "paste", "select_all", "Tab", "Wide_numpad_mode"}.issubset(plain_clicks))

        # Validate keyboard links, row sums, and key references
        for kb_id, kb in preset_kbs.items():
            if kb.get("import_preset"):
                self.assertIn(kb["import_preset"], preset_kbs)
                continue
            if kb.get("landscape_keyboard"):
                self.assertIn(kb["landscape_keyboard"], preset_kbs)
            if kb.get("ascii_keyboard"):
                self.assertIn(kb["ascii_keyboard"], preset_kbs)

            default_w = float(kb.get("width", 10.0))
            rows = split_keyboard_rows(kb)
            self.assertGreater(len(rows), 0, f"{kb_id} has no rows")
            for idx, row in enumerate(rows):
                total = sum(float(k.get("width", default_w)) for k in row)
                self.assertAlmostEqual(
                    total,
                    100.0,
                    delta=0.1,
                    msg=f"Keyboard {kb_id} row {idx} width sum={total:.2f} != 100.0",
                )
            for key in kb["keys"]:
                for field in ("click", "long_click", "swipe_up", "swipe_down", "swipe_left", "swipe_right", "composing"):
                    val = key.get(field)
                    if isinstance(val, str) and len(val) > 1:
                        self.assertIn(
                            val,
                            preset_keys,
                            f"Keyboard {kb_id} key field {field}={val!r} missing in preset_keys",
                        )

        # Verify all three 17-key boards expose all 17 canonical click letters
        for kb_id in ("zrm_17key", "zrm_17key_wide", "zrm_17key_plain"):
            clicks = {
                k["click"]
                for k in preset_kbs[kb_id]["keys"]
                if isinstance(k.get("click"), str) and len(k["click"]) == 1 and k["click"].isascii() and k["click"].islower()
            }
            self.assertEqual(clicks, CANONICAL_17_KEYS, f"{kb_id} missing/extra letter keys")


if __name__ == "__main__":
    unittest.main()
