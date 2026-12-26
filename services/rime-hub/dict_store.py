"""Storage helpers for custom Rime dictionaries, phrases, blacklist, and synced userdb snapshots."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import tempfile
import threading
from typing import Iterable

try:
    from pypinyin import Style, lazy_pinyin  # type: ignore
except ImportError:  # pragma: no cover - optional dependency
    Style = None
    lazy_pinyin = None

DICT_HEADER_TEMPLATE = """# Rime dictionary
# encoding: utf-8
# Managed by rime-hub
---
name: my_custom
version: "{version}"
sort: by_weight
...
"""

PHRASE_HEADER = """# Rime custom phrase table (double_pinyin / 自然码)
# encoding: utf-8
# Managed by rime-hub
"""

_COUNT_RE = re.compile(r"\bc=(-?\d+)\b")
_TICK_RE = re.compile(r"\bt=(\d+)\b")
_PINYIN_RE = re.compile(r"^[a-zv]+(?: [a-zv]+)*$")


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def normalize_pinyin(pinyin: str) -> str:
    tokens = [tok.strip().lower().replace("ü", "v") for tok in pinyin.strip().split() if tok.strip()]
    joined = " ".join(tokens)
    if not joined or not _PINYIN_RE.match(joined):
        raise ValueError(f"非法拼音格式: {pinyin!r}（请用空格分隔的小写无声调拼音，如 'zi ran ma'）")
    return joined


def guess_pinyin(word: str) -> str:
    if lazy_pinyin is None or Style is None:
        raise ValueError("当前环境未安装 pypinyin，请手动提供拼音")
    syllables = lazy_pinyin(word, style=Style.NORMAL)
    cleaned = [s.lower().replace("ü", "v") for s in syllables if s.strip()]
    return normalize_pinyin(" ".join(cleaned))


@dataclass(frozen=True)
class DictEntry:
    word: str
    pinyin: str
    weight: int = 100

    def to_dict(self) -> dict[str, object]:
        return {"word": self.word, "pinyin": self.pinyin, "weight": self.weight}


@dataclass(frozen=True)
class PhraseEntry:
    text: str
    code: str
    weight: int = 10

    def to_dict(self) -> dict[str, object]:
        return {"text": self.text, "code": self.code, "weight": self.weight}


class DictStore:
    """Thread-safe manager for Rime custom dicts, phrases, blacklist, and userdb snapshots."""

    def __init__(self, data_dir: Path, sync_dir: Path) -> None:
        self.data_dir = Path(data_dir).resolve()
        self.sync_dir = Path(sync_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.sync_dir.mkdir(parents=True, exist_ok=True)

        self.dict_path = self.data_dir / "my_custom.dict.yaml"
        self.phrase_path = self.data_dir / "custom_phrase_double.txt"
        self.blacklist_path = self.data_dir / "blacklist.txt"
        self._lock = threading.RLock()

        if not self.dict_path.exists():
            self._write_dict_entries([])
        if not self.phrase_path.exists():
            self._write_phrase_entries([])
        if not self.blacklist_path.exists():
            _atomic_write_text(self.blacklist_path, "")

    # ------------------------------------------------------------------
    # Custom dictionary (my_custom.dict.yaml)
    # ------------------------------------------------------------------
    def _read_dict_entries(self) -> list[DictEntry]:
        if not self.dict_path.exists():
            return []
        entries: list[DictEntry] = []
        in_body = False
        for raw in self.dict_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not in_body:
                if line == "...":
                    in_body = True
                continue
            if not line or line.startswith("#"):
                continue
            parts = raw.split("\t")
            if len(parts) < 2:
                continue
            word = parts[0].strip()
            pinyin = parts[1].strip()
            weight = 100
            if len(parts) >= 3 and parts[2].strip():
                try:
                    weight = int(parts[2].strip())
                except ValueError:
                    weight = 100
            if word and pinyin:
                entries.append(DictEntry(word=word, pinyin=pinyin, weight=weight))
        return entries

    def _write_dict_entries(self, entries: Iterable[DictEntry]) -> None:
        version = datetime.now(timezone.utc).strftime("%Y.%m.%d.%H%M")
        lines = [DICT_HEADER_TEMPLATE.format(version=version).rstrip("\n")]
        for entry in sorted(entries, key=lambda e: (-e.weight, e.word, e.pinyin)):
            lines.append(f"{entry.word}\t{entry.pinyin}\t{entry.weight}")
        _atomic_write_text(self.dict_path, "\n".join(lines) + "\n")

    def list_dict(self, query: str = "") -> list[dict[str, object]]:
        q = query.strip().lower()
        with self._lock:
            items = self._read_dict_entries()
        if q:
            items = [e for e in items if q in e.word.lower() or q in e.pinyin.lower()]
        return [e.to_dict() for e in items]

    def upsert_dict_entry(self, word: str, pinyin: str | None = None, weight: int = 100) -> dict[str, object]:
        clean_word = word.strip()
        if not clean_word or any(ch in clean_word for ch in ("\t", "\r", "\n")):
            raise ValueError("词条不能为空且不能包含制表符或换行符")
        clean_pinyin = normalize_pinyin(pinyin) if pinyin and pinyin.strip() else guess_pinyin(clean_word)
        try:
            clean_weight = int(weight)
        except (TypeError, ValueError) as exc:
            raise ValueError("权重必须为整数") from exc
        if clean_weight < 0:
            raise ValueError("权重不能为负数")

        with self._lock:
            entries = [e for e in self._read_dict_entries() if not (e.word == clean_word and e.pinyin == clean_pinyin)]
            new_entry = DictEntry(word=clean_word, pinyin=clean_pinyin, weight=clean_weight)
            entries.append(new_entry)
            self._write_dict_entries(entries)
        return new_entry.to_dict()

    def delete_dict_entry(self, word: str, pinyin: str | None = None) -> int:
        clean_word = word.strip()
        clean_pinyin = pinyin.strip() if pinyin else None
        with self._lock:
            entries = self._read_dict_entries()
            kept = [
                e
                for e in entries
                if not (e.word == clean_word and (clean_pinyin is None or e.pinyin == clean_pinyin))
            ]
            removed = len(entries) - len(kept)
            if removed:
                self._write_dict_entries(kept)
        return removed

    def export_dict_yaml(self) -> str:
        with self._lock:
            return self.dict_path.read_text(encoding="utf-8")

    # ------------------------------------------------------------------
    # Custom phrases (custom_phrase_double.txt)
    # ------------------------------------------------------------------
    def _read_phrase_entries(self) -> list[PhraseEntry]:
        if not self.phrase_path.exists():
            return []
        entries: list[PhraseEntry] = []
        for raw in self.phrase_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = raw.split("\t")
            if len(parts) < 2:
                continue
            text = parts[0]
            code = parts[1].strip()
            weight = 10
            if len(parts) >= 3 and parts[2].strip():
                try:
                    weight = int(parts[2].strip())
                except ValueError:
                    weight = 10
            if text and code:
                entries.append(PhraseEntry(text=text, code=code, weight=weight))
        return entries

    def _write_phrase_entries(self, entries: Iterable[PhraseEntry]) -> None:
        lines = [PHRASE_HEADER.rstrip("\n")]
        for entry in sorted(entries, key=lambda e: (e.code, -e.weight, e.text)):
            lines.append(f"{entry.text}\t{entry.code}\t{entry.weight}")
        _atomic_write_text(self.phrase_path, "\n".join(lines) + "\n")

    def list_phrases(self, query: str = "") -> list[dict[str, object]]:
        q = query.strip().lower()
        with self._lock:
            items = self._read_phrase_entries()
        if q:
            items = [e for e in items if q in e.text.lower() or q in e.code.lower()]
        return [e.to_dict() for e in items]

    def upsert_phrase(self, text: str, code: str, weight: int = 10) -> dict[str, object]:
        clean_text = text.strip()
        clean_code = code.strip()
        if not clean_text or not clean_code:
            raise ValueError("短语内容和编码均不能为空")
        if any(ch in clean_text for ch in ("\t", "\r", "\n")) or any(ch in clean_code for ch in ("\t", "\r", "\n", " ")):
            raise ValueError("短语或编码包含非法空白字符")
        try:
            clean_weight = int(weight)
        except (TypeError, ValueError) as exc:
            raise ValueError("权重必须为整数") from exc

        with self._lock:
            entries = [e for e in self._read_phrase_entries() if not (e.text == clean_text and e.code == clean_code)]
            new_entry = PhraseEntry(text=clean_text, code=clean_code, weight=clean_weight)
            entries.append(new_entry)
            self._write_phrase_entries(entries)
        return new_entry.to_dict()

    def delete_phrase(self, text: str, code: str | None = None) -> int:
        clean_text = text.strip()
        clean_code = code.strip() if code else None
        with self._lock:
            entries = self._read_phrase_entries()
            kept = [
                e
                for e in entries
                if not (e.text == clean_text and (clean_code is None or e.code == clean_code))
            ]
            removed = len(entries) - len(kept)
            if removed:
                self._write_phrase_entries(kept)
        return removed

    # ------------------------------------------------------------------
    # Blacklist & synced userdb snapshots
    # ------------------------------------------------------------------
    def _read_blacklist(self) -> set[str]:
        if not self.blacklist_path.exists():
            return set()
        return {
            line.strip()
            for line in self.blacklist_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        }

    def _write_blacklist(self, words: set[str]) -> None:
        content = "\n".join(sorted(words)) + ("\n" if words else "")
        _atomic_write_text(self.blacklist_path, content)

    def list_blacklist(self) -> list[str]:
        with self._lock:
            return sorted(self._read_blacklist())

    def list_devices(self) -> list[dict[str, object]]:
        devices: list[dict[str, object]] = []
        with self._lock:
            if not self.sync_dir.exists():
                return []
            for child in sorted(self.sync_dir.iterdir()):
                if not child.is_dir():
                    continue
                snapshots = list(child.glob("*.userdb.txt"))
                latest_mtime = max((p.stat().st_mtime for p in snapshots), default=None)
                devices.append(
                    {
                        "device_id": child.name,
                        "snapshot_count": len(snapshots),
                        "files": sorted(p.name for p in snapshots),
                        "updated_at": (
                            datetime.fromtimestamp(latest_mtime, tz=timezone.utc).isoformat()
                            if latest_mtime is not None
                            else None
                        ),
                    }
                )
        return devices

    def aggregate_userdb(self, query: str = "", include_banned: bool = False) -> list[dict[str, object]]:
        q = query.strip().lower()
        aggregated: dict[tuple[str, str], dict[str, object]] = {}
        with self._lock:
            banned = self._read_blacklist()
            for snapshot in sorted(self.sync_dir.rglob("*.userdb.txt")):
                rel = snapshot.relative_to(self.sync_dir)
                device_id = rel.parts[0] if len(rel.parts) > 1 else "root"
                for raw in snapshot.read_text(encoding="utf-8", errors="replace").splitlines():
                    if not raw or raw.startswith("#"):
                        continue
                    parts = raw.split("\t")
                    if len(parts) < 3:
                        continue
                    code = parts[0].strip()
                    word = parts[1].strip()
                    meta = parts[2]
                    if not code or not word:
                        continue
                    m_count = _COUNT_RE.search(meta)
                    count = int(m_count.group(1)) if m_count else 0
                    if count <= 0:
                        continue
                    if not include_banned and word in banned:
                        continue
                    m_tick = _TICK_RE.search(meta)
                    tick = int(m_tick.group(1)) if m_tick else 0
                    key = (word, code)
                    item = aggregated.get(key)
                    if item is None:
                        aggregated[key] = {
                            "word": word,
                            "pinyin": code,
                            "count": count,
                            "last_tick": tick,
                            "devices": {device_id},
                            "banned": word in banned,
                        }
                    else:
                        item["count"] = int(item["count"]) + count  # type: ignore[arg-type]
                        item["last_tick"] = max(int(item["last_tick"]), tick)  # type: ignore[arg-type]
                        item["devices"].add(device_id)  # type: ignore[union-attr]

        results = []
        for item in aggregated.values():
            word = str(item["word"])
            pinyin = str(item["pinyin"])
            if q and q not in word.lower() and q not in pinyin.lower():
                continue
            results.append(
                {
                    "word": word,
                    "pinyin": pinyin,
                    "count": item["count"],
                    "last_tick": item["last_tick"],
                    "devices": sorted(item["devices"]),  # type: ignore[arg-type]
                    "banned": item["banned"],
                }
            )
        results.sort(key=lambda r: (-int(r["count"]), -int(r["last_tick"]), str(r["word"])))
        return results

    def promote_word(self, word: str, pinyin: str, weight: int | None = None) -> dict[str, object]:
        final_weight = 100 if weight is None else int(weight)
        return self.upsert_dict_entry(word=word, pinyin=pinyin, weight=final_weight)

    def ban_word(self, word: str, pinyin: str | None = None) -> dict[str, object]:
        clean_word = word.strip()
        if not clean_word:
            raise ValueError("要拉黑的词条不能为空")
        clean_pinyin = pinyin.strip() if pinyin else None
        tombstoned = 0
        files_modified = 0

        with self._lock:
            banned = self._read_blacklist()
            banned.add(clean_word)
            self._write_blacklist(banned)

            for snapshot in sorted(self.sync_dir.rglob("*.userdb.txt")):
                lines = snapshot.read_text(encoding="utf-8", errors="replace").splitlines()
                changed = False
                new_lines: list[str] = []
                for raw in lines:
                    if not raw or raw.startswith("#"):
                        new_lines.append(raw)
                        continue
                    parts = raw.split("\t")
                    if len(parts) >= 3:
                        entry_code = parts[0].strip()
                        entry_word = parts[1].strip()
                        if entry_word == clean_word and (clean_pinyin is None or entry_code == clean_pinyin):
                            meta = parts[2]
                            m_count = _COUNT_RE.search(meta)
                            if not m_count or int(m_count.group(1)) > 0:
                                if m_count:
                                    new_meta = _COUNT_RE.sub("c=-1", meta, count=1)
                                else:
                                    new_meta = f"c=-1 {meta}".strip()
                                new_lines.append(f"{parts[0]}\t{parts[1]}\t{new_meta}")
                                tombstoned += 1
                                changed = True
                                continue
                    new_lines.append(raw)
                if changed:
                    _atomic_write_text(snapshot, "\n".join(new_lines) + "\n")
                    files_modified += 1

        return {
            "word": clean_word,
            "pinyin": clean_pinyin,
            "tombstoned_entries": tombstoned,
            "files_modified": files_modified,
        }
