"""Audit staged sources or all versions reachable from one release branch. Never print matched values."""
import argparse
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRIVATE_NAMES = {
    "devices.json", "server.key", "id_ed25519", "id_rsa", "authorized_keys", "config.json",
    "known_hosts", "my_custom.dict.yaml", "my_contacts.dict.yaml", "custom_phrase_double.txt",
    "rime-cloud.json", "installation.yaml", ".env", "profile.json", "state.json",
}
EXTENSIONS = (".apk", ".pem", ".key", ".pfx", ".crt", ".cer", ".der", ".p12", ".jks", ".keystore",
              ".userdb.txt", ".vcf", ".log", ".db", ".sqlite", ".bundle", ".zip", ".tar.gz", ".dpapi")
PATTERNS = {
    "key or certificate": re.compile(rb"-----BEGIN (?:[A-Z ]*PRIVATE KEY-----|CERTIFICATE-----\s+[A-Za-z0-9+/]{20,})"),
    "credential": re.compile(rb"(?:gh[pousr]_\w{24,}|github_pat_\w{20,}|AKIA[A-Z0-9]{16}|AIza\w{30,}|https?://[^ /\s]+:[^ /\s]+@)"),
    "local home": re.compile(rb"(?i)(?:[A-Z]:[/\\]Users[/\\]|/(?:home|Users)/[^/\s]+/|[.]ts[.]net\b)"),
}
IP = re.compile(rb"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
EXAMPLES = {b"127.0.0.1", b"0.0.0.0", b"100.64.0.10"}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def inspect(path, data):
    if path.startswith("services/qwen3-asr/"):
        name = Path(path).name.lower()
        if (name in {"voice.json", "mobile.sha256", "local-service.json"}
                or name.endswith((".gguf", ".pcm", ".wav", "_ed25519", "_ed25519.pub"))
                or path.split("/")[2] in {"logs", "boot", "relay", "venv"}):
            yield "private voice runtime artifact"
        # The relay settings in source must be example values only.
        if name == "relay.example.json":
            try:
                settings = json.loads(data)
                if settings != {
                    "host": "relay.example.com", "name": "voice.example.com",
                    "identity": r"C:\path\to\private\voice_ed25519",
                    "known_hosts": r"C:\path\to\private\known_hosts",
                    "socket": "/run/rime-voice/upstream.sock",
                }:
                    yield "non-example voice relay config"
            except ValueError:
                yield "invalid voice relay example"
    if (Path(path).name in PRIVATE_NAMES or path.lower().endswith(EXTENSIONS)
            or path.startswith((".local/", ".cache/", "dist/", "deploy/data/"))):
        yield "private path or generated output"
    if b"\x00" in data:
        if not re.fullmatch(r"clients/trime-bibi/samples/sample-[012]\.pcm", path):
            yield "unreviewed binary"
        return
    for label, pattern in PATTERNS.items():
        if pattern.search(data):
            yield label
    if set(IP.findall(data)) - EXAMPLES:
        yield "non-example IPv4 address"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", metavar="REF", help="scan the full ancestry of a branch or commit")
    args = parser.parse_args()
    if args.history:
        ref = git("rev-parse", "--verify", "--end-of-options", args.history + "^{commit}").decode().strip()
        trees = git("rev-list", ref).decode().splitlines()
    else:
        trees = [None]
    files = set()
    hits = 0
    for tree in trees:
        rows = git("ls-tree", "-r", "-z", tree) if tree else git("ls-files", "-s", "-z")
        for row in rows.split(b"\0"):
            if not row:
                continue
            meta, path = row.split(b"\t", 1)
            oid = meta.split()[2 if tree else 1].decode()
            path = path.decode("utf-8", "replace")
            if (path, oid) in files:
                continue
            files.add((path, oid))
            data = git("cat-file", "blob", oid)
            for reason in inspect(path, data):
                print(f"{(tree or 'index')[:10]}  {path}  {reason}")
                hits += 1
    print(f"{len(files)} file versions, {hits} findings")
    return int(bool(hits or not files))


if __name__ == "__main__":
    raise SystemExit(main())
