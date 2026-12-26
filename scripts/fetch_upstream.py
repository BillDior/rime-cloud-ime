"""Download upstream rime-ice (雾凇拼音), curated domain cell dicts, and optional Octagram model."""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import shutil
import tarfile
import tempfile
import urllib.request

RIME_ICE_TARBALL_URL = "https://github.com/iDvel/rime-ice/archive/refs/heads/main.tar.gz"
WANXIANG_GRAM_URLS = (
    "https://cnb.cool/amzxyz/rime-wanxiang/-/releases/download/model/wanxiang-lts-zh-hans.gram",
    "https://github.com/amzxyz/RIME-LMDG/releases/download/LTS/wanxiang-lts-zh-hans.gram",
)

RIME_FROST_CELL_BASE_URL = "https://raw.githubusercontent.com/gaboolic/rime-frost/master/cn_dicts_cell"
EXTRA_CELL_DICTS = (
    "idiom",            # 成语
    "literature",       # 文学诗词
    "shulihua",         # 数理化/科技
    "computer",         # 计算机
    "industry_product", # IT/工业数码产品
    "food",             # 美食饮食
    "medication",       # 医学医药
    "game",             # 游戏
    "history",          # 历史
    "sport",            # 体育运动
    "place",            # 地名
    "geography",        # 地理
    "name",             # 常用人名
    "name2",            # 扩展人名
    "exthot",           # 流行热词
    "animal",           # 动物
    "chess2",           # 棋牌/桌游
    "inputmethod",      # 输入法术语
)


def download_file(url: str, dest: Path, *, timeout: int = 60) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "rime-cloud-ime-fetcher/1.0"})
    print(f"Downloading {url} -> {dest}")
    with urllib.request.urlopen(req, timeout=timeout) as resp, dest.open("wb") as fh:
        shutil.copyfileobj(resp, fh)


def fetch_rime_ice(cache_dir: Path) -> Path:
    target = cache_dir / "rime-ice"
    with tempfile.TemporaryDirectory(prefix="rime_ice_") as tmp:
        archive = Path(tmp) / "rime-ice.tar.gz"
        download_file(RIME_ICE_TARBALL_URL, archive)
        with tarfile.open(archive, "r:gz") as tf:
            if not hasattr(tarfile, "data_filter"):
                raise RuntimeError("Please install Python 3.12+ or a supported security update with tarfile.data_filter")
            tf.extractall(tmp, filter="data")
        extracted = next(p for p in Path(tmp).iterdir() if p.is_dir() and p.name.startswith("rime-ice-"))
        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(extracted), str(target))
    print(f"Ready: {target}")
    return target


def _normalize_cell_dict(raw_text: str, stem: str) -> str:
    """Validate Rime dict header/body and normalize `name:` to match `cn_dicts_cell/<stem>`."""
    if "---" not in raw_text or "..." not in raw_text:
        raise ValueError(f"Cell dict {stem!r} missing YAML header delimiters ('---' / '...')")
    head, rest = raw_text.split("---", 1)
    meta, body = rest.split("...", 1)
    if not any("\t" in line for line in body.splitlines()):
        raise ValueError(f"Cell dict {stem!r} contains no tab-separated entries")
    expected_name = f"cn_dicts_cell/{stem}"
    if re.search(r"(?m)^name:\s*.*$", meta):
        meta = re.sub(r"(?m)^name:\s*.*$", f"name: {expected_name}", meta, count=1)
    else:
        meta = f"\nname: {expected_name}\n" + meta.lstrip("\n")
    return f"{head}---{meta}...{body}"


def fetch_extra_dicts(cache_dir: Path, *, force: bool = False) -> Path:
    target_dir = cache_dir / "extra_dicts" / "cn_dicts_cell"
    target_dir.mkdir(parents=True, exist_ok=True)
    for stem in EXTRA_CELL_DICTS:
        dest = target_dir / f"{stem}.dict.yaml"
        if not force and dest.exists() and dest.stat().st_size > 0:
            print(f"Cached: {dest} ({dest.stat().st_size} bytes)")
            continue
        url = f"{RIME_FROST_CELL_BASE_URL}/{stem}.dict.yaml"
        req = urllib.request.Request(url, headers={"User-Agent": "rime-cloud-ime-fetcher/1.0"})
        print(f"Downloading {url} -> {dest}")
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw_text = resp.read().decode("utf-8")
        normalized = _normalize_cell_dict(raw_text, stem)
        dest.write_text(normalized, encoding="utf-8", newline="\n")
    print(f"Ready: {target_dir} ({len(EXTRA_CELL_DICTS)} cell dicts)")
    return target_dir


def fetch_grammar(cache_dir: Path) -> Path:
    dest = cache_dir / "wanxiang-lts-zh-hans.gram"
    last_err: Exception | None = None
    for url in WANXIANG_GRAM_URLS:
        try:
            download_file(url, dest, timeout=180)
            print(f"Ready: {dest}")
            return dest
        except Exception as exc:
            last_err = exc
            print(f"Mirror failed ({url}): {exc}")
    raise RuntimeError(f"无法下载语法模型 wanxiang-lts-zh-hans.gram: {last_err}")


def main() -> int:
    parser = argparse.ArgumentParser(description="拉取上游雾凇拼音、扩展分类词库与可选万象语法模型")
    parser.add_argument("--cache-dir", type=Path, default=Path(".cache/upstream"))
    parser.add_argument("--with-grammar", action="store_true", help="同时下载 wanxiang-lts-zh-hans.gram")
    parser.add_argument("--no-extra-dicts", action="store_true", help="跳过扩展分类词库下载")
    parser.add_argument("--skip-rime-ice", action="store_true", help="跳过 rime-ice 主包下载")
    parser.add_argument("--force", action="store_true", help="强制重新下载已缓存的分类词库")
    args = parser.parse_args()

    args.cache_dir.mkdir(parents=True, exist_ok=True)
    if not args.skip_rime_ice:
        fetch_rime_ice(args.cache_dir)
    if not args.no_extra_dicts:
        fetch_extra_dicts(args.cache_dir, force=args.force)
    if args.with_grammar:
        fetch_grammar(args.cache_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
