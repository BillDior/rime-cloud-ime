"""Build the independent, public-data-only ARM64 Trime BiBi 17-key client."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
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
VERSION_FILE = ROOT / "clients/trime-bibi/version.properties"
_version = dict(line.split("=", 1) for line in VERSION_FILE.read_text(encoding="ascii").splitlines()
                if line.strip() and not line.lstrip().startswith("#"))
VERSION = _version["versionName"]
VERSION_CODE = int(_version["versionCode"])
if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", VERSION):
    raise ValueError("Android versionName must use major.minor.patch")
GRAMMAR = "wanxiang-lts-zh-hans.gram"
GRAMMAR_SHA = "f524299e34277883f36068ec2cd036bac91d16656c39f66279c91408aa0a742b"
GRAMMAR_PATCH = ROOT / "clients/trime-bibi/wanxiang-17key.yaml"
VOICE_LIBS = {
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/v2.0.4/sherpa-onnx-static-link-onnxruntime-2.0.4.aar":
        "0a8a733aeec4da28f0a22375606ee1c7d8b9c7125babd707a9a0d4e3a3975087",
    "https://repo.maven.apache.org/maven2/com/squareup/okhttp3/okhttp/4.12.0/okhttp-4.12.0.jar":
        "b1050081b14bb7a3a7e55a4d3ef01b5dcfabc453b4573a4fc019767191d5f4e0",
    "https://repo.maven.apache.org/maven2/com/squareup/okio/okio-jvm/3.6.0/okio-jvm-3.6.0.jar":
        "67543f0736fc422ae927ed0e504b98bc5e269fda0d3500579337cb713da28412",
}


def voice_dependencies(fetch: bool):
    for url, sha in VOICE_LIBS.items():
        path = BASE.parent / url.rsplit("/", 1)[-1]
        if fetch and not path.exists():
            with tempfile.TemporaryDirectory(dir=BASE.parent) as tmp:
                downloaded = Path(tmp) / path.name
                download_file(url, downloaded, timeout=180)
                if digest(downloaded) != sha:
                    raise ValueError(f"Unverified download: {path.name}")
                downloaded.replace(path)
        if not path.is_file() or digest(path) != sha:
            raise ValueError(f"Missing or invalid {path.name}. Use --fetch for missing dependencies.")


def check_voice_apk(apk: Path):
    with zipfile.ZipFile(apk) as z:
        files = z.namelist()
        native = sorted(s for s in files if s.endswith(".so"))
        if native != ["lib/arm64-v8a/librime_jni.so", "lib/arm64-v8a/libsherpa-onnx-jni.so"]:
            raise ValueError(f"Unexpected native libraries: {native}")
        if any(s.endswith((".onnx", ".zip", ".keystore", "voice-key.v1")) or "x-asr-480ms" in s for s in files):
            raise ValueError("Unexpected model or credentials in APK")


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
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checkout():
    if not SOURCE.exists():
        raise FileNotFoundError(f"Prepare the approved Trime checkout at {SOURCE} ({REV}) first")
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


def prepare_spelling_strip(target: Path):
    """Use the exact Lua slot order, including alternative codes for the same reading."""
    shared = target / "shared"
    script = shared / "lua/zrm17_pinyin_picker.lua"
    source = script.read_text(encoding="utf-8")
    marker = "local native_strip = false"
    if source.count(marker) != 1:
        raise ValueError("Missing native spelling strip switch")
    table = source.split("local ZRM17_SYLLABLES = {", 1)[1].split("\n}", 1)[0]
    rows = []
    for code, entries in re.findall(r'\["([a-z]{2})"\]\s*=\s*\{(.+)\}', table):
        cells = re.findall(r'\{"([a-z]+)",\s*"([a-z]{2})"\}', entries)
        if not 1 <= len(cells) <= 4:
            raise ValueError(f"Invalid spelling strip row {code}")
        rows.append("\t".join([code, *(f"{py}:{raw}" for py, raw in cells)]))
    if not rows:
        raise ValueError("Empty spelling strip table")
    (target / "zrm17/readings.tsv").write_text("\n".join(rows) + "\n", encoding="ascii", newline="\n")
    script.write_text(source.replace(marker, "local native_strip = true"), encoding="utf-8", newline="\n")
    for name in ("zrm17.trime.yaml", "zrm17_large.trime.yaml"):
        theme = shared / name
        text = theme.read_text(encoding="utf-8").replace("swipe_left: More_candidates, swipe_right: Prev_candidates, ", "")
        theme.write_text(text, encoding="utf-8", newline="\n")


def smart_assets(target: Path):
    """Build offline lookups exclusively from the public dictionaries in this APK."""
    shared = target / "shared"
    # Preserve the spelling and capitalization of the most useful variant per word.
    fold = str.maketrans("etuodgkcn", "wryisfjxb")
    seed = ("a I an am at in is on it of to my me no yes you we us hi hello world good thanks "
            "OK AI OpenAI ChatGPT GitHub Google Apple Android iPhone macOS Windows Rime WiFi "
            "Tailscale HTTP HTTPS Docker Linux Python Kotlin Java JavaScript TypeScript Home "
            "Assistant vivo Microsoft Xiaomi WeChat QQ URL SMS VPN API USB JSON HTML CSS SQL "
            "Claude Gemini Codex please test for the be do and are how what why when who where").split()
    words = {word.lower(): word for word in seed}
    for name in ("en_ext", "en"):
        for line in (shared / f"en_dicts/{name}.dict.yaml").read_text(encoding="utf8").splitlines():
            word = line.split("\t", 1)[0]
            if "\t" in line and re.fullmatch("[A-Za-z]{1,40}", word):
                words.setdefault(word.lower(), word)
    records = [f"{key.translate(fold)} {word}" for key, word in words.items()]
    (shared / "lua/zrm17_words.lua").write_text("return [[\n" + "\n".join(records) + "\n]]\n",
                                                encoding="ascii", newline="\n")
    schema = shared / "zrm_17key.schema.yaml"
    data = schema.read_text(encoding="utf-8")
    anchor = "    - script_translator\n"
    if data.count(anchor) != 1:
        raise ValueError("17-key translator list changed")
    schema.write_text(data.replace(anchor, "    - lua_translator@*zrm17_pinyin_picker*english\n" + anchor),
                      encoding="utf8", newline="\n")
    vocab = {}
    for line in (shared / "cn_dicts/base.dict.yaml").read_text(encoding="utf8").splitlines():
        fields = line.split("\t")
        if len(fields) == 3 and fields[2].isdigit() and re.fullmatch("[\u4e00-\u9fff]{2,4}", fields[0]):
            vocab[fields[0]] = int(fields[2])
    top = sorted(vocab, key=vocab.get, reverse=True)[:60000]
    (target / "zrm17/segments.txt").write_text("\n".join(top), encoding="utf8", newline="\n")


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
        prepare_spelling_strip(target)
        smart_assets(target)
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


def grammar_assets():
    """Isolated debug overlay, never copied to a regular APK or the user's data."""
    model = UPSTREAM.parent / GRAMMAR
    if not model.is_file() or digest(model) != GRAMMAR_SHA:
        raise ValueError("Missing or unverified Wanxiang model. Run scripts/fetch_upstream.py --with-grammar and verify the release.")
    overlay = SOURCE / "build/wanxiang-assets"
    shared = overlay / "shared"
    shared.mkdir(parents=True, exist_ok=True)
    allowed = {"checksums.json", "shared/" + GRAMMAR, "shared/zrm_17key.custom.yaml"}
    if any(p.is_symlink() or (p.is_file() and p.relative_to(overlay).as_posix() not in allowed)
           for p in overlay.rglob("*")):
        raise ValueError("Unexpected file in grammar overlay")
    manifest = SOURCE / "app/src/main/assets/checksums.json"
    files = json.loads(manifest.read_text(encoding="utf-8"))["files"]
    if not (shared / GRAMMAR).is_file() or digest(shared / GRAMMAR) != GRAMMAR_SHA:
        shutil.copyfile(model, shared / GRAMMAR)
    shutil.copyfile(GRAMMAR_PATCH, shared / "zrm_17key.custom.yaml")
    files["shared/" + GRAMMAR] = GRAMMAR_SHA
    files["shared/zrm_17key.custom.yaml"] = digest(GRAMMAR_PATCH)
    data = {"files": files, "sha256": hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()}
    (overlay / "checksums.json").write_text(json.dumps(data), encoding="utf-8")


def check_grammar_apk(apk: Path, enabled: bool):
    with zipfile.ZipFile(apk) as z:
        models = [n for n in z.namelist() if n.endswith(".gram")]
        patch = "assets/shared/zrm_17key.custom.yaml"
        if models != (["assets/shared/" + GRAMMAR] if enabled else []) or (patch in z.namelist()) != enabled:
            raise ValueError("Unexpected grammar resources")
        if enabled:
            files = json.loads(z.read("assets/checksums.json"))["files"]
            with z.open(models[0]) as stream:
                if (hashlib.file_digest(stream, "sha256").hexdigest() != GRAMMAR_SHA or
                        files.get("shared/" + GRAMMAR) != GRAMMAR_SHA or
                        files.get("shared/zrm_17key.custom.yaml") != digest(GRAMMAR_PATCH) or
                        z.read(patch) != GRAMMAR_PATCH.read_bytes()):
                    raise ValueError("Grammar model, patch or manifest mismatch")


def write_kit(apk: Path) -> Path:
    """Only the signed keyboard and setup instructions belong in the handoff."""
    support = ROOT / "clients/trime-bibi"
    kit = apk.with_name(f"trime-zrm17-v{VERSION}-kit.zip")
    with zipfile.ZipFile(kit, "w") as archive:
        def add(name: str, data: bytes):
            # Do not let local timestamps or Windows file attributes change the kit hash.
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
        add(apk.name, apk.read_bytes())
        for name in ("START.md", "VOICE-NOTICES.md"):
            add(name, (support / name).read_text(encoding="utf-8").encode("utf-8"))
        command = (support / "install.cmd").read_text(encoding="ascii")
        add("install.cmd", command.replace("\n", "\r\n").encode("ascii"))
        add("SHA256.txt", f"{digest(apk)}  {apk.name}\r\n".encode("ascii"))
    return kit


def package_apk(with_grammar: bool = False):
    apk, = (SOURCE / "app/build/outputs/apk/debug").glob("*.apk")
    metadata = json.loads((apk.parent / "output-metadata.json").read_text(encoding="utf-8"))
    if (metadata["applicationId"] != "com.osfans.trime.bibi.zrm17" or
            metadata["elements"][0]["versionCode"] != VERSION_CODE or
            metadata["elements"][0]["versionName"] != VERSION):
        raise ValueError("Unexpected Android application ID or version, refusing to package")
    check_voice_apk(apk)
    check_grammar_apk(apk, with_grammar)
    folder = ROOT / "dist"
    if with_grammar:
        folder = folder / f"trime-v{VERSION}-grammar"
    out = folder / f"trime-zrm17-v{VERSION}-arm64.apk"
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(apk, out)
    kit = write_kit(out)
    for artifact in (out, kit):
        checksum = digest(artifact)
        artifact.with_name(artifact.name + ".sha256").write_text(
            f"{checksum}  {artifact.name}\n", encoding="ascii")
        print(artifact, checksum)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--assets-only", action="store_true")
    args.add_argument("--with-grammar", action="store_true", help="Include verified Wanxiang and 17-key multi-commit context")
    args.add_argument("--offline", action="store_true", help="Build from verified local caches only")
    args.add_argument("--fetch", action="store_true", help="Download missing upstream APK and dictionaries")
    args.add_argument("--gradle", default=str(SOURCE / ("gradlew.bat" if os.name == "nt" else "gradlew")))
    opts = args.parse_args()
    (ROOT / ".cache").mkdir(exist_ok=True)
    if opts.fetch and opts.offline:
        args.error("--offline and --fetch are mutually exclusive")
    if opts.fetch:
        fetch_missing()
    checkout()
    voice_dependencies(opts.fetch)
    assets()
    if opts.with_grammar:
        grammar_assets()
    if not opts.assets_only:
        flags = ["--offline"] if opts.offline else []
        if opts.with_grammar:
            flags.append("-PwithWanxiang=true")
        subprocess.run([opts.gradle, ":app:assembleDebug", "-PisolatedTypingTest=false",
                        "--max-workers=2", "-Dorg.gradle.jvmargs=-Xmx2048m -Dfile.encoding=UTF-8",
                        "-Pkotlin.compiler.execution.strategy=in-process", *flags], cwd=SOURCE, check=True)
        package_apk(opts.with_grammar)


if __name__ == "__main__":
    main()
