"""Create the desktop-only GitHub Release assets without reading a Rime installation."""
from __future__ import annotations

import argparse
from hashlib import sha256
import importlib.metadata as metadata
from pathlib import Path
import platform
import ssl
import subprocess
import sys
import tempfile
import zipfile

from build_bundle import DESKTOP_SYNC, REPO_ROOT, SYNC_MODULES

VERSION = "1.0.0"
PREFIX = f"RimeCloudSync-{VERSION}"


def build_zipapp(output: Path) -> Path:
    dest = output / f"{PREFIX}-macos.pyz"
    with dest.open("wb") as stream:
        stream.write(b"#!/usr/bin/env python3\n")
        with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("__main__.py", "from cloud import main\nraise SystemExit(main())\n")
            for name in SYNC_MODULES:
                archive.write(DESKTOP_SYNC / name, name)
    dest.chmod(0o755)
    return dest


def dependency_file(package, name):
    return next(f.locate() for f in metadata.files(package) if f.name == name)


def windows_notices(dest: Path):
    root = Path(sys.base_prefix)
    notices = {
        f"Python {platform.python_version()}": root / "LICENSE.txt",
        "Tcl/Tk": next((root / "tcl").glob("tk*/license.terms")),
        "PyInstaller bootloader " + metadata.version("pyinstaller"): dependency_file("pyinstaller", "COPYING.txt"),
        ssl.OPENSSL_VERSION + " / Copyright The OpenSSL Project Authors": dependency_file("packaging", "LICENSE.APACHE"),
    }
    dest.write_text("\n\n".join(f"{name}\n\n{path.read_text(encoding='utf-8')}"
                               for name, path in notices.items()), encoding="utf-8")


def build_windows(output: Path):
    if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64") or sys.maxsize < 2**32:
        raise SystemExit("Build the Windows executable with 64-bit Python on Windows x64.")
    dest = output / f"{PREFIX}-windows-x64.exe"
    notices = output / "THIRD-PARTY-NOTICES.txt"
    windows_notices(notices)
    with tempfile.TemporaryDirectory() as work:
        subprocess.run([
            sys.executable, "-m", "PyInstaller", "--onefile", "--windowed", "--noupx",
            "--noconfirm", "--clean", "--name", dest.stem, "--distpath", output,
            "--workpath", work, "--specpath", work, "--add-data", str(notices) + ":.",
            DESKTOP_SYNC / "cloud.py",
        ], check=True)
    return dest, notices


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=REPO_ROOT / "dist/desktop")
    parser.add_argument("--zipapp-only", action="store_true", help="只构建无需解压的 Python 应用")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    assets = [build_zipapp(output)]
    if not args.zipapp_only:
        assets.extend(build_windows(output))
    checksums = "".join(f"{sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in assets)
    (output / "SHA256SUMS.txt").write_text(checksums, encoding="ascii", newline="\n")
    print(checksums, end="")


if __name__ == "__main__":
    main()
