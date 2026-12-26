"""Credential providers for interactive Windows sessions.

The default provider is the Windows Credential Manager. An optional local
helper can instead inject the key into a child process; no key goes in JSON.
"""
import getpass
import hmac
import json
from pathlib import Path
import re
import subprocess
import sys

LABEL = "qwen-asr"
SERVICE = "rime-cloud-ime"
KEY = re.compile(r"[A-Za-z0-9._~-]{32,128}")


def helper_path():
    settings = Path.home() / ".rime-cloud-ime" / "voice.json"
    if not settings.exists():
        return None
    name = json.loads(settings.read_text(encoding="utf-8-sig")).get("credential_helper")
    if not name:
        return None
    path = Path(name)
    if not path.is_absolute() or not path.is_file():
        raise ValueError("Invalid local credential helper")
    return path


def win_vault():
    # Import only on interactive Windows when using the default provider.
    from keyring.backends.Windows import WinVaultKeyring
    return WinVaultKeyring()


def read_windows_key():
    return win_vault().get_password(SERVICE, LABEL)


def enroll():
    helper = helper_path()
    if helper:
        if subprocess.call([str(helper), "has", LABEL]) == 0:
            return 0
        return subprocess.call([str(helper), "set", LABEL])
    if not sys.stdin.isatty():
        raise SystemExit("Use an interactive terminal")
    vault = win_vault()
    if vault.get_password(SERVICE, LABEL) is not None:
        print("Mobile key already registered. Nothing changed.")
        return 0
    key = getpass.getpass("Mobile API key (hidden): ")
    if not KEY.fullmatch(key):
        raise SystemExit("Use a random key with 32-128 characters: A-Z a-z 0-9 . _ ~ -")
    confirm = getpass.getpass("Repeat API key (hidden): ")
    if not KEY.fullmatch(confirm) or not hmac.compare_digest(key, confirm):
        raise SystemExit("Keys do not match. Nothing changed.")
    vault.set_password(SERVICE, LABEL, key)
    return 0


if __name__ == "__main__":
    raise SystemExit(enroll())
