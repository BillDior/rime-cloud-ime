"""Assemble distributable Rime bundles for Windows, macOS, and Android (Trime)."""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import shutil
import tempfile
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
RIME_ROOT = REPO_ROOT / "rime"
DESKTOP_SYNC = REPO_ROOT / "clients" / "desktop-sync"
SYNC_MODULES = ("cloud.py", "rime_cloud.py", "native_rime.py", "local_state.py", "schedule.py")


def _bundle_desktop_sync(dst: Path, platform: str = "both") -> None:
    # Only shipping sources. Local credentials, receipts and Python caches stay out.
    target = dst / "cloud-sync"
    target.mkdir()
    launchers = {"windows": "CloudSync.cmd", "macos": "CloudSync.command"}
    for name in (*SYNC_MODULES, "README.md"):
        shutil.copyfile(DESKTOP_SYNC / name, target / name)
    for system, launcher in launchers.items():
        if platform in ("both", system):
            shutil.copyfile(DESKTOP_SYNC / launcher, target / launcher)
            if system == "macos":
                (target / launcher).chmod(0o755)


def build_sync_only(output_dir: Path) -> Path:
    """For an existing installation, without fetching or copying any dictionaries."""
    output_dir.mkdir(parents=True, exist_ok=True)
    archive = output_dir / "rime-cloud-sync.zip"
    with tempfile.TemporaryDirectory() as tmp:
        _bundle_desktop_sync(Path(tmp))
        _zip_dir(Path(tmp), archive)
    return archive


UPSTREAM_SKIP_NAMES = {
    ".git",
    ".github",
    ".gitignore",
    "README.md",
    "LICENSE",
    "others",
    "default.custom.yaml",
    "weasel.custom.yaml",
    "squirrel.custom.yaml",
    "rime_ice.custom.yaml",
    "double_pinyin.custom.yaml",
}

_runtime_files = shutil.ignore_patterns("cloud-sync", "installation.yaml", "rime-cloud.json",
                                       "state.json", "*.dpapi", "*.userdb", "*.userdb.txt")


def _copy_tree(src: Path, dst: Path, *, skip_names: set[str] | None = None) -> None:
    if not src.exists():
        return
    skip = skip_names or set()
    for item in src.iterdir():
        if item.name in skip or _runtime_files(src, [item.name]):
            continue
        target = dst / item.name
        if item.is_dir():
            shutil.copytree(item, target, dirs_exist_ok=True, ignore=_runtime_files)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)


def _octagram_patch_block(grammar_stem: str) -> str:
    return (
        "\n  # 由 build_bundle.py 自动启用（检测到 .gram 语法模型）\n"
        f'  "grammar/language": {grammar_stem}\n'
        '  "grammar/collocation_max_length": 5\n'
        '  "grammar/collocation_min_length": 2\n'
        '  "translator/contextual_suggestions": true\n'
        '  "translator/max_homophones": 7\n'
        '  "translator/max_homographs": 7\n'
    )


def _enable_octagram(bundle_dir: Path, grammar_path: Path, *, include_17key: bool) -> None:
    shutil.copy2(grammar_path, bundle_dir / grammar_path.name)
    stem = grammar_path.stem
    patch_block = _octagram_patch_block(stem)

    for custom_name in ("rime_ice.custom.yaml", "double_pinyin.custom.yaml"):
        target = bundle_dir / custom_name
        if target.exists():
            text = target.read_text(encoding="utf-8")
            target.write_text(text.rstrip("\n") + patch_block, encoding="utf-8")

    if include_17key:
        for extra_schema in ("zrm_17key", "t9_pinyin"):
            extra_custom = bundle_dir / f"{extra_schema}.custom.yaml"
            extra_custom.write_text(
                "# encoding: utf-8\n# 由 build_bundle.py 自动生成，挂载 Octagram 语法模型\npatch:" + patch_block,
                encoding="utf-8",
            )


_FOLD_17KEY_TRANS = str.maketrans("etuodgkcnETUODGKCN", "wryisfjxbWRYISFJXB")


def _fold_17key_tab_table(src: Path, dst: Path) -> None:
    """Fold column 2 (code column) of a Rime TSV table from 26-key ZRM to canonical 17-key."""
    out_lines: list[str] = []
    for raw in src.read_text(encoding="utf-8").splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#") or "\t" not in raw:
            out_lines.append(raw)
            continue
        parts = raw.split("\t")
        if len(parts) >= 2:
            parts[1] = parts[1].translate(_FOLD_17KEY_TRANS)
        out_lines.append("\t".join(parts))
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text("\n".join(out_lines) + "\n", encoding="utf-8", newline="\n")


def _zip_dir(src_dir: Path, zip_path: Path) -> None:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(src_dir.rglob("*")):
            if file_path.is_file():
                relative = file_path.relative_to(src_dir)
                if relative.as_posix() == "cloud-sync/CloudSync.command":
                    # Preserve Finder double-click support even when built on Windows.
                    info = zipfile.ZipInfo.from_file(file_path, arcname=relative)
                    info.create_system = 3
                    info.external_attr = 0o100755 << 16
                    zf.writestr(info, file_path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
                else:
                    zf.write(file_path, arcname=relative)


def _inject_table_into_my_dict(bundle_dir: Path, table_name: str) -> None:
    my_dict_path = bundle_dir / "my_rime_ice.dict.yaml"
    if not my_dict_path.exists():
        return
    lines = my_dict_path.read_text(encoding="utf-8").splitlines()
    if any(ln.strip().startswith(f"- {table_name}") for ln in lines):
        return
    new_lines: list[str] = []
    inserted = False
    for ln in lines:
        if not inserted and ln.strip().startswith("- my_custom"):
            new_lines.append(f"  - {table_name}")
            inserted = True
        new_lines.append(ln)
    if not inserted:
        new_lines.append(f"  - {table_name}")
    my_dict_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8", newline="\n")


_STRIP_COLORS = (
    "key_back_color: strip_back_color, "
    "hilited_key_back_color: hilited_strip_back_color, "
    "key_text_color: strip_text_color, "
    "key_border_color: strip_border_color"
)


def _parse_zrm17_syllables(lua_path: Path) -> list[tuple[str, list[str]]]:
    """Include every selectable syllable, even a single reading like mz or hv."""
    if not lua_path.exists():
        return []
    src = lua_path.read_text(encoding="utf-8")
    m = re.search(r"local\s+ZRM17_SYLLABLES\s*=\s*\{(.*?)\n\}", src, re.S)
    if not m:
        return []
    buckets: list[tuple[str, list[str]]] = []
    for bm in re.finditer(r'\["([a-z]{2})"\]\s*=\s*\{([^\n]+)\}', m.group(1)):
        code17 = bm.group(1)
        pys = re.findall(r'\{"([a-z]+)",\s*"[a-z]{2}"\}', bm.group(2))
        if not 1 <= len(pys) <= 4:
            raise ValueError(f"Invalid reading count for {code17}: {len(pys)}")
        buckets.append((code17, pys))
    return buckets


def _extract_kb_rows_1_to_4(theme_text: str, kb_id: str) -> str:
    marker = f"\n  {kb_id}:\n"
    idx = theme_text.find(marker)
    if idx < 0:
        raise ValueError(f"Keyboard {kb_id!r} not found in zrm17.trime.yaml")
    row1_idx = theme_text.find("\n      # Row 1:", idx)
    if row1_idx < 0:
        raise ValueError(f"Row 1 marker not found in keyboard {kb_id!r}")
    lines = theme_text[row1_idx + 1 :].splitlines()
    kept: list[str] = []
    for line in lines:
        if line and not line.startswith("    "):
            break
        kept.append(line)
    while kept and not kept[-1].strip():
        kept.pop()
    return "\n".join(kept)


def _format_row0_key(
    click: str,
    width: str,
    height: int,
    font_size: float | int,
    *,
    swipe_left: str | None = None,
    swipe_right: str | None = None,
    long_click: str | None = None,
) -> str:
    fs_str = f"{font_size:g}"
    extras: list[str] = []
    if long_click:
        extras.append(f"long_click: {long_click}")
    if swipe_left:
        extras.append(f"swipe_left: {swipe_left}")
    if swipe_right:
        extras.append(f"swipe_right: {swipe_right}")
    extra_str = (", ".join(extras) + ", ") if extras else ""
    return (
        f'      - {{click: {click}, {extra_str}label_symbol: " ", width: {width}, '
        f"height: {height}, key_text_size: {fs_str}, {_STRIP_COLORS}}}"
    )


def _pair_syllables(buckets: list[tuple[str, list[str]]]) -> list[tuple[str, list[str], str, list[str]]]:
    """One Trime keyboard per pair of equal-length rows, selected by a boolean option."""
    pairs = []
    for count in range(1, 5):
        group = sorted((code, pys) for code, pys in buckets if len(pys) == count)
        for i in range(0, len(group), 2):
            code, row = group[i]
            other, alternate = group[i + 1] if i + 1 < len(group) else (code, row)
            pairs.append((code, row, other, alternate))
    return pairs


def _inject_live_syllable_keyboards(bundle_dir: Path) -> int:
    """Inject Syl_* preset keys and s_*/w_*/p_* live Row 0 syllable keyboards for Trime."""
    theme_path = bundle_dir / "zrm17.trime.yaml"
    lua_path = bundle_dir / "lua" / "zrm17_pinyin_picker.lua"
    if not theme_path.exists() or not lua_path.exists():
        return 0
    buckets = _parse_zrm17_syllables(lua_path)
    if not buckets:
        return 0

    text = theme_path.read_text(encoding="utf-8")
    pairs = _pair_syllables(buckets)
    if "\n  s_" in text and "\npreset_keyboards:" in text:
        return len(pairs) * 3

    rows_portrait = _extract_kb_rows_1_to_4(text, "zrm_17key")
    rows_wide = _extract_kb_rows_1_to_4(text, "zrm_17key_wide")
    rows_plain = _extract_kb_rows_1_to_4(text, "zrm_17key_plain")

    # Trime 3.3.13 rejects YAML beyond 3 Mi code points. Generate both the
    # state labels and Lua's alternate-keyboard lookup from the same pairs.
    preset_lines = ["  # 由 build_bundle.py 自动生成：选音按键（F5-F8）"]
    aliases = []
    for code, pys, other, alternate in pairs:
        if code != other:
            aliases.append(f'  ["{other}"] = "{code}",')
        for slot, (py, alt) in enumerate(zip(pys, alternate), start=1):
            preset_lines.append(
                f'  Syl_{slot}_{py}_{code}: {{label: "{py}", toggle: _zrm_alt_row, '
                f'states: ["{py}", "{alt}"], send: F{4 + slot}, functional: true}}'
            )
    lua = lua_path.read_text(encoding="utf-8")
    marker = "local ROW_ALIASES = {}"
    if marker not in lua:
        raise ValueError("Missing ROW_ALIASES placeholder in zrm17_pinyin_picker.lua")
    lua_path.write_text(lua.replace(marker, "local ROW_ALIASES = {\n" + "\n".join(aliases) + "\n}"),
                        encoding="utf-8", newline="\n")
    preset_block = "\n" + "\n".join(preset_lines) + "\n"

    pk_marker = "\npreset_keyboards:\n"
    if pk_marker not in text:
        raise ValueError("preset_keyboards section not found in zrm17.trime.yaml")
    text = text.replace(pk_marker, preset_block + pk_marker, 1)

    portrait_widths = ("16.66", "16.66", "16.66", "16.66", "16.66", "16.70")
    wide_widths = ("14", "14", "14", "14", "14", "14", "16")

    kb_blocks: list[str] = ["", f"  # 由 build_bundle.py 自动生成：{len(buckets)} 组 17 键第 0 行候选拼音键盘（s_*/w_*/p_*）"]
    for code17, pys, _, alternate in pairs:
        slots = [f"Syl_{i}_{py}_{code17}" for i, py in enumerate(pys, start=1)]
        if len(pys) == 1:
            slots.append("Pick_character")
        slots.extend(["Split_syllable", "BackToPreviousSyllable"][: 4 - len(slots)])
        slots.extend(["Next_syl_target", "Clear_input"])

        p_row0: list[str] = []
        for idx, click_name in enumerate(slots):
            if click_name.startswith("Syl_"):
                fs = 16 if max(len(pys[idx]), len(alternate[idx])) <= 4 else 13.5
            else:
                fs = 14
            lc = "Pick_character" if idx == 0 else ("Prev_syl_target" if click_name == "Next_syl_target" else None)
            p_row0.append(
                _format_row0_key(
                    click_name,
                    portrait_widths[idx],
                    28,
                    fs,
                    swipe_left="More_candidates",
                    swipe_right="Prev_candidates",
                    long_click=lc,
                )
            )

        w_row0_base: list[str] = []
        for idx, click_name in enumerate(slots):
            if click_name.startswith("Syl_"):
                fs = 15 if max(len(pys[idx]), len(alternate[idx])) <= 4 else 13
            else:
                fs = 13.5
            lc = "Pick_character" if idx == 0 else ("Prev_syl_target" if click_name == "Next_syl_target" else None)
            w_row0_base.append(
                _format_row0_key(
                    click_name,
                    wide_widths[idx],
                    27,
                    fs,
                    swipe_left="More_candidates",
                    swipe_right="Prev_candidates",
                    long_click=lc,
                )
            )

        w_row0 = w_row0_base + [_format_row0_key("Wide_plain_mode", wide_widths[6], 27, 13.5)]
        pl_row0 = w_row0_base + [_format_row0_key("Wide_numpad_mode", wide_widths[6], 27, 13.5)]

        kb_blocks.extend(
            [
                f"  s_{code17}:",
                f'    name: "自然码17键({code17})"',
                '    author: "Project-3"',
                "    ascii_mode: 0",
                "    reset_ascii_mode: true",
                "    ascii_keyboard: qwerty_en",
                f"    landscape_keyboard: w_{code17}",
                "    landscape_split_percent: 0",
                "    lock: false",
                "    width: 16.66",
                "    height: 51",
                "    keyboard_height: 248",
                "    keys:",
                *p_row0,
                rows_portrait,
                "",
                f"  w_{code17}:",
                f'    name: "自然码17键展开({code17})"',
                '    author: "Project-3"',
                "    ascii_mode: 0",
                "    reset_ascii_mode: true",
                "    ascii_keyboard: qwerty_en",
                f"    landscape_keyboard: p_{code17}",
                "    landscape_split_percent: 0",
                "    lock: false",
                "    width: 11.11",
                "    height: 50",
                "    keyboard_height_land: 244",
                "    keys:",
                *w_row0,
                rows_wide,
                "",
                f"  p_{code17}:",
                f'    name: "自然码17键纯6列({code17})"',
                '    author: "Project-3"',
                "    ascii_mode: 0",
                "    reset_ascii_mode: true",
                "    ascii_keyboard: qwerty_en",
                "    landscape_split_percent: 0",
                "    lock: false",
                "    width: 16.66",
                "    height: 50",
                "    keyboard_height: 248",
                "    keyboard_height_land: 244",
                "    keys:",
                *pl_row0,
                rows_plain,
                "",
            ]
        )

    theme_path.write_text(text.rstrip("\n") + "\n" + "\n".join(kb_blocks) + "\n", encoding="utf-8", newline="\n")
    return len(pairs) * 3


def _write_large_theme(bundle_dir: Path) -> None:
    """Derive spacious rounded-card zrm17_large.trime.yaml for 0.5s instant size switching."""
    src = bundle_dir / "zrm17.trime.yaml"
    if not src.exists():
        return
    text = src.read_text(encoding="utf-8")
    replacements = [
        (r'(?m)^name:\s*"[^"]*"$', 'name: "自然码17键 (舒展大键)"'),
        (r"(?m)^(\s*)horizontal_gap:\s*\d+$", r"\g<1>horizontal_gap: 5"),
        (r"(?m)^(\s*)vertical_gap:\s*\d+$", r"\g<1>vertical_gap: 6"),
        (r"(?m)^(\s*)keyboard_padding:\s*\d+$", r"\g<1>keyboard_padding: 5"),
        (r"(?m)^(\s*)keyboard_padding_bottom:\s*\d+$", r"\g<1>keyboard_padding_bottom: 10"),
        (r"(?m)^(\s*)keyboard_padding_land:\s*\d+$", r"\g<1>keyboard_padding_land: 14"),
        (r"(?m)^(\s*)keyboard_padding_land_bottom:\s*\d+$", r"\g<1>keyboard_padding_land_bottom: 8"),
        (r"(?m)^(\s*)keyboard_height:\s*248$", r"\g<1>keyboard_height: 284"),
        (r"(?m)^(\s*)keyboard_height_land:\s*244$", r"\g<1>keyboard_height_land: 266"),
        (r"(?m)^(\s*)key_height:\s*51$", r"\g<1>key_height: 56"),
        (r"(?m)^(\s*)height:\s*51$", r"\g<1>height: 56"),
        (r"(?m)^(\s*)height:\s*50$", r"\g<1>height: 54"),
        (r"(?m)^(\s*)round_corner:\s*2$", r"\g<1>round_corner: 9"),
        (r"(?m)^(\s*)candidate_corner_radius:\s*4$", r"\g<1>candidate_corner_radius: 8"),
        (r"height: 47,", "height: 50,"),
        (r"height: 46,", "height: 48,"),
        (r"height: 28,", "height: 30, round_corner: 7,"),
        (r"height: 27,", "height: 28, round_corner: 7,"),
    ]
    for pattern, repl in replacements:
        text = re.sub(pattern, repl, text)
    (bundle_dir / "zrm17_large.trime.yaml").write_text(text, encoding="utf-8", newline="\n")


def _inject_extra_cell_dicts(bundle_dir: Path, extra_dicts_dir: Path) -> list[str]:
    """Copy curated cn_dicts_cell/*.dict.yaml files into bundle and wire into my_rime_ice.dict.yaml."""
    cell_src = extra_dicts_dir / "cn_dicts_cell"
    if not cell_src.is_dir():
        return []
    dict_files = sorted(p for p in cell_src.glob("*.dict.yaml") if p.is_file())
    if not dict_files:
        return []

    cell_dst = bundle_dir / "cn_dicts_cell"
    cell_dst.mkdir(parents=True, exist_ok=True)
    table_names: list[str] = []
    for src in dict_files:
        shutil.copy2(src, cell_dst / src.name)
        stem = src.name[: -len(".dict.yaml")]
        table_names.append(f"cn_dicts_cell/{stem}")

    my_dict_path = bundle_dir / "my_rime_ice.dict.yaml"
    if my_dict_path.exists():
        lines = my_dict_path.read_text(encoding="utf-8").splitlines()
        insert_lines = [f"  - {name}" for name in table_names if not any(name in ln for ln in lines)]
        if insert_lines:
            new_lines: list[str] = []
            inserted = False
            for ln in lines:
                if not inserted and ln.strip().startswith("- my_custom"):
                    new_lines.extend(insert_lines)
                    inserted = True
                new_lines.append(ln)
            if not inserted:
                new_lines.extend(insert_lines)
            my_dict_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8", newline="\n")
    return table_names


def build_bundles(
    *,
    upstream_dir: Path,
    output_dir: Path,
    grammar_path: Path | None = None,
    extra_dicts_dir: Path | None = None,
    make_zip: bool = False,
    rime_root: Path = RIME_ROOT,
) -> dict[str, Path]:
    if not upstream_dir.exists():
        raise FileNotFoundError(
            f"未找到上游 rime-ice 目录: {upstream_dir}（请先运行 python scripts/fetch_upstream.py）"
        )

    output_dir.mkdir(parents=True, exist_ok=True)

    platforms = {
        "windows": ("desktop", {"squirrel.custom.yaml"}, False),
        "macos": ("desktop", {"weasel.custom.yaml"}, False),
        "android": ("android", set(), True),
    }

    built: dict[str, Path] = {}
    for plat, (layer_name, extra_skip, is_android) in platforms.items():
        dst = output_dir / plat
        if dst.exists():
            shutil.rmtree(dst)
        dst.mkdir(parents=True, exist_ok=True)

        # 1. Upstream rime-ice base
        _copy_tree(upstream_dir, dst, skip_names=UPSTREAM_SKIP_NAMES)
        # 2. Shared common patches & phrases
        _copy_tree(rime_root / "common", dst, skip_names={"octagram.yaml"})
        # 3. Shared custom dictionaries
        _copy_tree(rime_root / "dicts", dst)
        # A clean checkout contains no personal vocabulary or shortcuts.
        if not (dst / "my_custom.dict.yaml").exists():
            (dst / "my_custom.dict.yaml").write_text(
                '---\nname: my_custom\nversion: "1"\nsort: by_weight\n...\n', encoding="utf-8"
            )
        if not (dst / "custom_phrase_double.txt").exists():
            (dst / "custom_phrase_double.txt").write_text("# User phrases\n", encoding="utf-8")
        # 4. Platform-specific schemas/themes/configs
        _copy_tree(rime_root / layer_name, dst, skip_names=extra_skip)
        if not is_android:
            _bundle_desktop_sync(dst, plat)

        # 4b. Android 17-key folded phrase and cn-en tables
        if is_android:
            custom_phrase_src = dst / "custom_phrase_double.txt"
            if custom_phrase_src.exists():
                _fold_17key_tab_table(custom_phrase_src, dst / "custom_phrase_zrm_17key.txt")
            cn_en_src = dst / "en_dicts" / "cn_en_double_pinyin.txt"
            if cn_en_src.exists():
                _fold_17key_tab_table(cn_en_src, dst / "en_dicts" / "cn_en_zrm_17key.txt")

        # 4c. Optional curated domain cell dictionaries (shared across all platforms)
        if extra_dicts_dir is not None and extra_dicts_dir.exists():
            _inject_extra_cell_dicts(dst, extra_dicts_dir)

        # 4d. Optional local contacts dictionary (gitignored)
        if (dst / "my_contacts.dict.yaml").exists():
            _inject_table_into_my_dict(dst, "my_contacts")

        # 4e. Android live Row 0 syllable keyboards + spacious companion theme (0.5s instant switch, no redeploy)
        if is_android:
            _inject_live_syllable_keyboards(dst)
            _write_large_theme(dst)

        # 5. Optional Octagram grammar model
        if grammar_path is not None and grammar_path.exists():
            _enable_octagram(dst, grammar_path, include_17key=is_android)

        # Never leak a real installation.yaml into built bundles
        real_install = dst / "installation.yaml"
        if real_install.exists():
            real_install.unlink()

        if make_zip:
            _zip_dir(dst, output_dir / f"rime-{plat}.zip")

        built[plat] = dst

    return built


def main() -> int:
    parser = argparse.ArgumentParser(description="构建 Windows / macOS / Android Rime 配置包")
    parser.add_argument("--upstream-dir", type=Path, default=REPO_ROOT / ".cache/upstream/rime-ice")
    parser.add_argument("--extra-dicts-dir", type=Path, default=None, help="可选分类词库根目录（含 cn_dicts_cell/）")
    parser.add_argument("--output", type=Path, default=REPO_ROOT / "dist")
    parser.add_argument("--grammar", type=Path, default=None, help="可选 .gram 语法模型路径")
    parser.add_argument("--zip", action="store_true", help="同时生成 zip 压缩包便于传输到手机")
    parser.add_argument("--sync-only", action="store_true", help="仅为已安装的桌面端打包云同步，无需下载词库")
    args = parser.parse_args()
    if args.sync_only:
        print(f"Built desktop sync: {build_sync_only(args.output)}")
        return 0

    grammar = args.grammar
    if grammar is None:
        default_gram = REPO_ROOT / ".cache/upstream/wanxiang-lts-zh-hans.gram"
        if default_gram.exists():
            grammar = default_gram

    extra_dicts = args.extra_dicts_dir
    if extra_dicts is None:
        default_extra = REPO_ROOT / ".cache/upstream/extra_dicts"
        if default_extra.exists():
            extra_dicts = default_extra

    built = build_bundles(
        upstream_dir=args.upstream_dir,
        output_dir=args.output,
        grammar_path=grammar,
        extra_dicts_dir=extra_dicts,
        make_zip=args.zip,
    )
    for plat, path in built.items():
        print(f"Built {plat}: {path}")
    if extra_dicts and (extra_dicts / "cn_dicts_cell").is_dir():
        count = len(list((extra_dicts / "cn_dicts_cell").glob("*.dict.yaml")))
        print(f"Extra cell dicts enabled: {count} files from {extra_dicts / 'cn_dicts_cell'}")
    else:
        print("Extra cell dicts skipped (no extra_dicts/cn_dicts_cell present)")
    if grammar and grammar.exists():
        print(f"Octagram enabled with: {grammar.name}")
    else:
        print("Octagram skipped (no .gram file present)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
