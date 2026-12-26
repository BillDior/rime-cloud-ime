"""Phase-2 ready importer for Baidu PC dictionary exports and imewlconverter Rime YAML."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Iterable

_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_CJK_ONLY_RE = re.compile(r"^[\u4e00-\u9fff]+$")
_TONE_DIGIT_RE = re.compile(r"[1-5]")
_VALID_PINYIN_RE = re.compile(r"^[a-zv]+(?: [a-zv]+)*$")


def normalize_pinyin(raw: str) -> str:
    text = raw.strip().lower().replace("ü", "v").replace("'", " ")
    text = _TONE_DIGIT_RE.sub("", text)
    tokens = [t for t in text.split() if t]
    joined = " ".join(tokens)
    return joined if _VALID_PINYIN_RE.match(joined) else ""


def _parse_rime_yaml_lines(lines: Iterable[str]) -> list[tuple[str, str, int]]:
    entries: list[tuple[str, str, int]] = []
    in_body = False
    for raw in lines:
        stripped = raw.strip()
        if not in_body:
            if stripped == "...":
                in_body = True
            continue
        if not stripped or stripped.startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) < 2:
            continue
        word = parts[0].strip()
        pinyin = normalize_pinyin(parts[1])
        weight = 100
        if len(parts) >= 3 and parts[2].strip():
            try:
                weight = int(parts[2].strip())
            except ValueError:
                weight = 100
        if word and pinyin:
            entries.append((word, pinyin, weight))
    return entries


def _parse_baidu_txt_lines(lines: Iterable[str]) -> list[tuple[str, str, int]]:
    entries: list[tuple[str, str, int]] = []
    for raw in lines:
        line = _CTRL_RE.sub("", raw).strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        # Format 1: word<TAB>pinyin<TAB>weight
        if "\t" in line:
            parts = [p.strip() for p in line.split("\t")]
            if len(parts) >= 2:
                word, py_raw = parts[0], parts[1]
                pinyin = normalize_pinyin(py_raw)
                if not pinyin:
                    # Sometimes Baidu exports pinyin<TAB>word<TAB>weight
                    pinyin = normalize_pinyin(parts[0])
                    word = parts[1]
                weight = 100
                if len(parts) >= 3 and parts[2].isdigit():
                    weight = int(parts[2])
                if word and pinyin:
                    entries.append((word, pinyin, weight))
            continue

        # Format 2: "zi'ran'ma 自然码 123" or "zi'ran'ma 自然码"
        parts = line.split()
        if len(parts) >= 2:
            py_candidate = normalize_pinyin(parts[0])
            if py_candidate:
                word = parts[1].strip()
                weight = int(parts[2]) if len(parts) >= 3 and parts[2].isdigit() else 100
                if word:
                    entries.append((word, py_candidate, weight))
    return entries


def load_entries(path: Path) -> list[tuple[str, str, int]]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    lines = text.splitlines()
    if path.suffix.lower() == ".yaml" or any(ln.strip() == "..." for ln in lines[:40]):
        return _parse_rime_yaml_lines(lines)
    return _parse_baidu_txt_lines(lines)


def clean_and_dedupe(
    entries: Iterable[tuple[str, str, int]],
    *,
    min_len: int = 2,
    max_len: int = 8,
    cjk_only: bool = True,
    min_weight: int = 0,
) -> list[tuple[str, str, int]]:
    best: dict[tuple[str, str], int] = {}
    for word, pinyin, weight in entries:
        w = _CTRL_RE.sub("", word).strip()
        p = normalize_pinyin(pinyin)
        if not w or not p:
            continue
        if len(w) < min_len or len(w) > max_len:
            continue
        if cjk_only and not _CJK_ONLY_RE.match(w):
            continue
        if weight < min_weight:
            continue
        key = (w, p)
        if key not in best or weight > best[key]:
            best[key] = max(0, int(weight))
    return sorted(((w, p, wt) for (w, p), wt in best.items()), key=lambda t: (-t[2], t[0], t[1]))


def write_rime_dict(path: Path, entries: Iterable[tuple[str, str, int]], name: str = "my_custom") -> None:
    version = datetime.now(timezone.utc).strftime("%Y.%m.%d.%H%M")
    header = (
        "# Rime dictionary\n"
        "# encoding: utf-8\n"
        "# Merged by scripts/import_baidu_dict.py\n"
        "---\n"
        f"name: {name}\n"
        f'version: "{version}"\n'
        "sort: by_weight\n"
        "...\n"
    )
    body = "\n".join(f"{w}\t{p}\t{wt}" for w, p, wt in entries)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(header + (body + "\n" if body else ""), encoding="utf-8", newline="\n")


def import_and_merge(
    src_path: Path,
    dst_path: Path,
    *,
    min_len: int = 2,
    max_len: int = 8,
    cjk_only: bool = True,
    min_weight: int = 0,
) -> dict[str, int]:
    existing = _parse_rime_yaml_lines(dst_path.read_text(encoding="utf-8").splitlines()) if dst_path.exists() else []
    incoming_raw = load_entries(src_path)
    incoming_clean = clean_and_dedupe(
        incoming_raw,
        min_len=min_len,
        max_len=max_len,
        cjk_only=cjk_only,
        min_weight=min_weight,
    )
    merged: dict[tuple[str, str], int] = {}
    for w, p, wt in existing:
        merged[(w, p)] = max(merged.get((w, p), 0), wt)
    added = 0
    for w, p, wt in incoming_clean:
        key = (w, p)
        if key not in merged:
            added += 1
            merged[key] = wt
        elif wt > merged[key]:
            merged[key] = wt

    final_entries = sorted(((w, p, wt) for (w, p), wt in merged.items()), key=lambda t: (-t[2], t[0], t[1]))
    write_rime_dict(dst_path, final_entries, name=dst_path.stem.replace(".dict", ""))
    return {
        "existing": len(existing),
        "incoming_raw": len(incoming_raw),
        "incoming_clean": len(incoming_clean),
        "added": added,
        "total": len(final_entries),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="清洗并导入百度 PC 词库或 imewlconverter Rime YAML")
    parser.add_argument("input", type=Path, help="百度导出 .txt 或 imewlconverter 生成的 .dict.yaml")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "rime/dicts/my_custom.dict.yaml",
    )
    parser.add_argument("--min-len", type=int, default=2)
    parser.add_argument("--max-len", type=int, default=8)
    parser.add_argument("--allow-non-cjk", action="store_true")
    parser.add_argument("--min-weight", type=int, default=0)
    args = parser.parse_args()

    stats = import_and_merge(
        args.input,
        args.output,
        min_len=args.min_len,
        max_len=args.max_len,
        cjk_only=not args.allow_non_cjk,
        min_weight=args.min_weight,
    )
    print(
        f"Imported {args.input.name} -> {args.output}: "
        f"raw={stats['incoming_raw']}, clean={stats['incoming_clean']}, "
        f"added={stats['added']}, total={stats['total']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
