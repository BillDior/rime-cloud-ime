"""Build the independent, public-data-only ARM64 Trime BiBi 17-key client."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

from build_bundle import REPO_ROOT as ROOT, _fold_17key_tab_table, _inject_live_syllable_keyboards, _write_large_theme
from fetch_upstream import download_file, fetch_rime_ice

SOURCE = ROOT / ".cache/trime-bibi"
PATCH = ROOT / "clients/trime-bibi/zrm17.patch"
UPSTREAM = ROOT / ".cache/upstream/rime-ice"
BASE = ROOT / ".cache/apk/trime-bibi-3.3.13-arm64-v8a.apk"
REV = "378cd8d85fd855f2585701840f4ac3e84dff80a4"
BASE_SHA = "b0880d3c4baf9243d1b08213ce0b6a1985aa67f71e2ba284acdd3a88ac7d2dee"
BASE_URL = ("https://github.com/BryceWG/trime-bibi-keyboard/releases/download/3.3.13/"
            "com.osfans.trime.bibi-3.3.13-arm64-v8a-release.apk.apk")


def fetch_missing():
    if not BASE.exists():
        BASE.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=BASE.parent) as tmp:
            candidate = Path(tmp) / "upstream.apk"
            download_file(BASE_URL, candidate, timeout=180)
            if digest(candidate) != BASE_SHA:
                raise ValueError("Downloaded APK failed SHA-256 verification")
            candidate.replace(BASE)
    if not UPSTREAM.exists():
        UPSTREAM.parent.mkdir(parents=True, exist_ok=True)
        fetch_rime_ice(UPSTREAM.parent)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def checkout():
    if not SOURCE.exists():
        subprocess.run(["git", "clone", "--depth", "1", "-b", "3.3.13",
                        "https://github.com/BryceWG/trime-bibi-keyboard.git", SOURCE], check=True)
    git = ["git", "-C", str(SOURCE)]
    if subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip() != REV:
        raise ValueError("Unexpected Trime revision")
    if subprocess.run(git + ["apply", "--check", "--reverse", str(PATCH)], stderr=subprocess.DEVNULL).returncode:
        subprocess.run(git + ["apply", "--check", str(PATCH)], check=True)
        subprocess.run(git + ["apply", str(PATCH)], check=True)


def starter(dst: Path):
    # Only public Rime Ice dictionaries. Never walk a synced user directory.
    for name in ("cn_dicts", "en_dicts", "lua", "opencc"):
        shutil.copytree(UPSTREAM / name, dst / name, dirs_exist_ok=True)
    for name in ("default.yaml", "double_pinyin.schema.yaml", "melt_eng.dict.yaml", "melt_eng.schema.yaml",
                 "radical_pinyin.dict.yaml", "radical_pinyin.schema.yaml", "rime_ice.dict.yaml",
                 "rime_ice.schema.yaml", "symbols_caps_v.yaml", "symbols_v.yaml", "custom_phrase.txt"):
        shutil.copyfile(UPSTREAM / name, dst / name)
    shutil.copyfile(UPSTREAM / "LICENSE", dst / "Rime-Ice-LICENSE.txt")
    for name in ("double_pinyin", "melt_eng", "radical_pinyin", "rime_ice"):
        shutil.copyfile(ROOT / f"rime/common/{name}.custom.yaml", dst / f"{name}.custom.yaml")
    shutil.copyfile(ROOT / "rime/dicts/my_rime_ice.dict.yaml", dst / "my_rime_ice.dict.yaml")
    (dst / "my_custom.dict.yaml").write_text('---\nname: my_custom\nversion: "1"\nsort: by_weight\n...\n', encoding="utf-8")
    for name in ("double", "zrm_17key"):
        (dst / f"custom_phrase_{name}.txt").write_text("# User phrases\n", encoding="utf-8")
    for name in ("melt_eng_17key.schema.yaml", "t9_pinyin.schema.yaml", "zrm_17key.schema.yaml",
                 "zrm17.trime.yaml", "lua/zrm17_pinyin_picker.lua"):
        shutil.copyfile(ROOT / "rime/android" / name, dst / name)
    _fold_17key_tab_table(dst / "en_dicts/cn_en_double_pinyin.txt", dst / "en_dicts/cn_en_zrm_17key.txt")
    schema = dst / "zrm_17key.schema.yaml"
    s = schema.read_text(encoding="utf-8")
    # The native view defers layout changes while fingers are on the screen.
    schema.write_text(s.replace("name: auto_syl_bar\n    reset: 0", "name: auto_syl_bar\n    reset: 1"), encoding="utf-8")
    _inject_live_syllable_keyboards(dst)
    _write_large_theme(dst)


def assets():
    if not BASE.is_file() or digest(BASE) != BASE_SHA:
        raise ValueError(f"Expected verified Trime BiBi 3.3.13 arm64 APK at {BASE}")
    main = SOURCE / "app/src/main"
    if (main / "res/raw/rime_public.pem").exists():
        raise ValueError("Old installation-specific certificate in build cache. Use a fresh checkout.")
    lib = Path("arm64-v8a/librime_jni.so")
    (main / "jniLibs" / lib.parent).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as temp, zipfile.ZipFile(BASE) as base:
        target = Path(temp) / "assets"
        for name in base.namelist():
            if name.startswith("assets/shared/"):
                base.extract(name, temp)
        (main / "jniLibs" / lib).write_bytes(base.read("lib/" + lib.as_posix()))
        starter(target / "shared")
        (target / "zrm17").mkdir()
        for n in range(3):
            pcm = ROOT / f"clients/trime-bibi/samples/sample-{n}.pcm"
            shutil.copyfile(pcm, target / "zrm17" / pcm.name)
        shutil.copyfile(ROOT / "rime/android/default.custom.yaml", target / "zrm17/default.custom.yaml")
        files = {p.relative_to(target).as_posix(): digest(p) if p.is_file() else ""
                 for p in [target / "shared", *sorted((target / "shared").rglob("*"))]}
        meta = {"files": files, "sha256": hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()}
        (target / "checksums.json").write_text(json.dumps(meta), encoding="utf-8")
        # Refuse to include unrelated files left in a reused checkout.
        extra = [p.relative_to(main / "assets") for p in (main / "assets").rglob("*")
                 if p.is_file() and not (target / p.relative_to(main / "assets")).exists()]
        if extra:
            raise ValueError(f"Unexpected files in checkout assets: {extra}")
        shutil.copytree(target, main / "assets", dirs_exist_ok=True)


def write_kit(apk: Path) -> Path:
    """Only the signed keyboard and setup instructions belong in the handoff."""
    support = ROOT / "clients/trime-bibi"
    kit = apk.with_name("trime-zrm17-v14-kit.zip")
    with zipfile.ZipFile(kit, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.write(apk, apk.name)
        archive.write(support / "START.md", "START.md")
        command = (support / "install.cmd").read_text(encoding="ascii")
        archive.writestr("install.cmd", command.replace("\n", "\r\n"))
        archive.writestr("SHA256.txt", f"{digest(apk)}  {apk.name}\r\n")
    return kit


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--assets-only", action="store_true")
    args.add_argument("--fetch", action="store_true", help="Download missing upstream APK and dictionaries")
    args.add_argument("--gradle", default=str(SOURCE / ("gradlew.bat" if os.name == "nt" else "gradlew")))
    opts = args.parse_args()
    (ROOT / ".cache").mkdir(exist_ok=True)
    if opts.fetch:
        fetch_missing()
    checkout()
    assets()
    if not opts.assets_only:
        subprocess.run([opts.gradle, ":app:assembleDebug", "-PisolatedTypingTest=false", "--max-workers=6"], cwd=SOURCE, check=True)
        apk, = (SOURCE / "app/build/outputs/apk/debug").glob("*.apk")
        metadata = json.loads((apk.parent / "output-metadata.json").read_text(encoding="utf-8"))
        if metadata["applicationId"] != "com.osfans.trime.bibi.zrm17" or metadata["elements"][0]["versionCode"] != 20261231:
            raise ValueError("Unexpected Android application ID or version, refusing to package")
        out = ROOT / "dist/trime-zrm17-v14-arm64.apk"
        out.parent.mkdir(exist_ok=True)
        shutil.copyfile(apk, out)
        print(out, digest(out))
        print(write_kit(out))


if __name__ == "__main__":
    main()
