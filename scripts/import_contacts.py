"""Import phone contacts into a gitignored local Rime dictionary (my_contacts.dict.yaml).

Supports:
  - --adb <serial> [--adb-bin <path>]: reads content://com.android.contacts/contacts directly
  - --vcf <path>: parses standard vCard (.vcf) FN:/N: entries (including UTF-8 Quoted-Printable)

Privacy: This script only prints total entry counts, never personal contact names.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import quopri
import re
import shutil
import subprocess

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO_ROOT / "rime/dicts/my_contacts.dict.yaml"
DEFAULT_DICT_ROOT = REPO_ROOT / ".cache/upstream/rime-ice/cn_dicts"

# Common Chinese surname polyphone overrides (applied to surname prefix)
COMPOUND_SURNAME_PINYIN: dict[str, str] = {
    "长孙": "zhang sun",
    "尉迟": "yu chi",
    "万俟": "mo qi",
    "单于": "chan yu",
    "欧阳": "ou yang",
    "司马": "si ma",
    "司徒": "si tu",
    "诸葛": "zhu ge",
    "上官": "shang guan",
    "东方": "dong fang",
    "皇甫": "huang fu",
    "令狐": "ling hu",
    "慕容": "mu rong",
    "宇文": "yu wen",
    "夏侯": "xia hou",
    "南宫": "nan gong",
    "端木": "duan mu",
}

SURNAME_PINYIN: dict[str, str] = {
    "单": "shan",
    "解": "xie",
    "仇": "qiu",
    "查": "zha",
    "曾": "zeng",
    "区": "ou",
    "任": "ren",
    "乐": "yue",
    "盖": "ge",
    "朴": "piao",
    "柏": "bai",
    "缪": "miao",
    "覃": "qin",
    "翟": "zhai",
    "繁": "po",
    "种": "chong",
    "华": "hua",
    "沈": "shen",
    "陆": "lu",
    "阚": "kan",
    "冼": "xian",
    "员": "yun",
    "纪": "ji",
    "燕": "yan",
    "宿": "su",
    "宁": "ning",
}

_CJK_RE = re.compile(r"^[\u4e00-\u9fff]+$")
_DISPLAY_NAME_RE = re.compile(r"display_name=([^\r\n]*)")


def load_char_pinyin_map(dict_root: Path = DEFAULT_DICT_ROOT) -> dict[str, str]:
    """Load single-character -> highest-weight full-pinyin map from 8105/41448 dicts."""
    best: dict[str, tuple[int, str]] = {}
    for fname in ("8105.dict.yaml", "41448.dict.yaml"):
        path = dict_root / fname
        if not path.exists():
            continue
        in_body = False
        for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if raw.strip() == "...":
                in_body = True
                continue
            if not in_body or "\t" not in raw or raw.startswith("#"):
                continue
            parts = raw.split("\t")
            if len(parts) < 2:
                continue
            ch = parts[0].strip()
            py = parts[1].strip().lower()
            if len(ch) != 1 or not _CJK_RE.match(ch) or not py or not py.isascii():
                continue
            weight = int(parts[2].strip()) if len(parts) >= 3 and parts[2].strip().isdigit() else 1
            prev = best.get(ch)
            if prev is None or weight > prev[0]:
                best[ch] = (weight, py)
    return {ch: py for ch, (_, py) in best.items()}


def name_to_pinyin(name: str, char_map: dict[str, str]) -> str | None:
    """Convert a 2-5 char CJK name to space-separated full pinyin using surname overrides."""
    if not (2 <= len(name) <= 5) or not _CJK_RE.match(name):
        return None
    syllables: list[str] = []
    idx = 0
    if len(name) >= 3 and name[:2] in COMPOUND_SURNAME_PINYIN:
        syllables.extend(COMPOUND_SURNAME_PINYIN[name[:2]].split())
        idx = 2
    elif name[0] in SURNAME_PINYIN:
        syllables.append(SURNAME_PINYIN[name[0]])
        idx = 1
    for ch in name[idx:]:
        py = char_map.get(ch)
        if not py:
            return None
        syllables.append(py)
    return " ".join(syllables)


def clean_contact_names(raw_names: list[str]) -> list[str]:
    """Filter raw contact display names down to unique clean 2-5 char CJK names."""
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in raw_names:
        name = raw.strip()
        if not name or name.upper() == "NULL":
            continue
        # Strip trailing/leading punctuation or spaces while preserving pure CJK sequences
        name = re.sub(r"\s+", "", name)
        if not (2 <= len(name) <= 5) or not _CJK_RE.match(name):
            continue
        if name not in seen:
            seen.add(name)
            cleaned.append(name)
    return sorted(cleaned)


def _decode_vcard_value(params: str, value: str) -> str:
    if "QUOTED-PRINTABLE" in params.upper():
        return quopri.decodestring(value.encode("ascii", errors="ignore")).decode("utf-8", errors="ignore")
    return value


def parse_vcf_names(vcf_text: str) -> list[str]:
    """Parse FN/N values from a vCard (.vcf) file, handling line folding and Quoted-Printable."""
    unfolded_lines: list[str] = []
    for raw in vcf_text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if unfolded_lines and (raw.startswith(" ") or raw.startswith("\t")):
            unfolded_lines[-1] += raw[1:]
        elif unfolded_lines and unfolded_lines[-1].endswith("="):
            unfolded_lines[-1] = unfolded_lines[-1][:-1] + raw
        else:
            unfolded_lines.append(raw)

    names: list[str] = []
    for line in unfolded_lines:
        if ":" not in line:
            continue
        left, value = line.split(":", 1)
        parts = left.split(";")
        field = parts[0].upper()
        params = ";".join(parts[1:])
        if field == "FN":
            names.append(_decode_vcard_value(params, value))
        elif field == "N":
            decoded = _decode_vcard_value(params, value)
            segs = [s.strip() for s in decoded.split(";")[:2] if s.strip()]
            if segs:
                names.append("".join(segs))
    return names


def fetch_adb_contact_names(serial: str, adb_bin: str | None = None) -> list[str]:
    adb = adb_bin or shutil.which("adb")
    if not adb:
        raise FileNotFoundError("未找到 adb 可执行文件，请传入 --adb-bin")
    cmd = [
        adb,
        "-s",
        serial,
        "shell",
        "content query --uri content://com.android.contacts/contacts --projection display_name",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    return _DISPLAY_NAME_RE.findall(proc.stdout)


def write_contacts_dict(
    raw_names: list[str],
    out_path: Path = DEFAULT_OUT,
    *,
    dict_root: Path = DEFAULT_DICT_ROOT,
    weight: int = 500,
) -> dict[str, int]:
    char_map = load_char_pinyin_map(dict_root)
    if not char_map:
        raise FileNotFoundError(f"未找到字表 8105/41448.dict.yaml: {dict_root}")
    names = clean_contact_names(raw_names)
    entries: list[str] = []
    skipped = 0
    for name in names:
        py = name_to_pinyin(name, char_map)
        if not py:
            skipped += 1
            continue
        entries.append(f"{name}\t{py}\t{weight}")

    header = (
        "# Rime dictionary (local only - gitignored)\n"
        "# encoding: utf-8\n"
        "---\n"
        "name: my_contacts\n"
        'version: "1.0"\n'
        "sort: by_weight\n"
        "...\n"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(header + "\n".join(entries) + ("\n" if entries else ""), encoding="utf-8", newline="\n")
    return {"raw": len(raw_names), "cleaned": len(names), "written": len(entries), "skipped": skipped}


def main() -> int:
    parser = argparse.ArgumentParser(description="从手机通讯录（ADB 或 vCard .vcf）生成本地联系人词库 my_contacts.dict.yaml")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--adb", metavar="SERIAL", help="通过 ADB 读取指定设备通讯录")
    source.add_argument("--vcf", type=Path, help="从 .vcf 通讯录导出文件读取")
    parser.add_argument("--adb-bin", default=None, help="可选 adb.exe 路径")
    parser.add_argument("--dict-root", type=Path, default=DEFAULT_DICT_ROOT, help="含 8105/41448.dict.yaml 的目录")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT, help="输出词库路径")
    parser.add_argument("--weight", type=int, default=500, help="默认词频权重")
    args = parser.parse_args()

    if args.adb:
        raw_names = fetch_adb_contact_names(args.adb, adb_bin=args.adb_bin)
    else:
        raw_names = parse_vcf_names(args.vcf.read_text(encoding="utf-8", errors="ignore"))

    stats = write_contacts_dict(
        raw_names,
        args.output,
        dict_root=args.dict_root,
        weight=args.weight,
    )
    # Privacy: print counts only, never contact names
    print(
        f"Contacts imported -> {args.output}: "
        f"written={stats['written']} (cleaned={stats['cleaned']}, skipped={stats['skipped']}, raw={stats['raw']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
