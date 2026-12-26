"""Portable single-owner Rime sync host. Use init once, then run."""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socketserver
import ssl
import subprocess
import sys
import threading
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services/rime-hub"))

import mobile


def origin(url):
    if not re.fullmatch(r"https://[A-Za-z0-9.:\[\]-]+/?", url):
        raise ValueError("需要 HTTPS 地址，不含密码、路径和查询参数")
    parsed = urlsplit(url)
    host = parsed.hostname
    if not host or parsed.netloc.endswith(":") or parsed.port == 0:
        raise ValueError("地址或端口无效")
    try:
        ipaddress.ip_address(host)
        san = "IP:" + host
    except ValueError:
        if len(host) > 253 or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                                      for label in host.split(".")):
            raise ValueError("请使用有效的域名或 IP")
        san = "DNS:" + host
    return parsed.port or 443, san


def initialize(folder, url, cert=None, key=None):
    _, san = origin(url)
    if bool(cert) != bool(key):
        raise ValueError("--cert 与 --key 需要同时提供")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    public, private = folder / "server.crt", folder / "server.key"
    if any((folder / f).exists() for f in ("server.crt", "server.key", "config.json", "rime-cloud.json")):
        raise ValueError("已有配置，拒绝覆盖。可直接执行 run")
    if cert:
        # User-managed certificate files remain in their original location for renewal.
        public, private = cert.resolve(strict=True), key.resolve(strict=True)
    else:
        openssl = shutil.which("openssl")
        if not openssl and os.name == "nt":
            fallback = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git/usr/bin/openssl.exe"
            openssl = str(fallback) if fallback.is_file() else None
        if not openssl:
            raise ValueError("请安装 OpenSSL 1.1.1+，或提供已有的 HTTPS 证书和密钥")
        subprocess.run([openssl, "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                        "-nodes", "-days", "730", "-subj", "/CN=Rime Cloud IME",
                        "-addext", "subjectAltName=" + san, "-addext", "basicConstraints=critical,CA:FALSE",
                        "-addext", "extendedKeyUsage=serverAuth", "-keyout", str(private), "-out", str(public)],
                       check=True)
        private.chmod(0o600)
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(public, private)
    config = {"url": url.rstrip("/"), "cert": str(public) if cert else public.name,
              "key": str(private) if cert else private.name}
    (folder / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    profile = {"url": config["url"]}
    if not cert:
        profile["certificate"] = public.read_text(encoding="ascii").strip()
    (folder / "rime-cloud.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")
    print("手机只需导入", folder / "rime-cloud.json")
    print("请保管好其余文件。重新启动请执行 run，无需重复初始化。")


def console(hub, line):
    args = line.lower().split()
    listing = hub.listing()
    if not args or args == ["list"]:
        for group, label in [("pending", "待授权"), ("devices", "已授权")]:
            print(label, ", ".join(k[:16].upper() for k in listing[group]) or "无")
        return
    if len(args) != 2 or args[0] not in ("approve", "revoke"):
        raise ValueError("命令应为 list、approve 指纹、revoke 指纹或 quit")
    group = "pending" if args[0] == "approve" else "devices"
    fingerprint = args[1].replace("-", "")
    matches = [k for k in listing[group] if k[:16] == fingerprint]
    if len(matches) != 1:
        raise ValueError("指纹不匹配或已过期，请重新核对")
    hub.authorize(matches[0], args[0])
    print("已授权" if group == "pending" else "已撤销")


def run(folder, bind, background):
    config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    port, _ = origin(config["url"])
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(folder / config["cert"], folder / config["key"])
    hub = mobile.Hub(folder / "data")
    if background and not hasattr(socketserver, "ThreadingUnixStreamServer"):
        raise ValueError("此平台不支持 Unix 管理套接字，请在交互终端中使用 run")
    with mobile.TLS((bind, port), hub, ctx) as server:
        if hasattr(socketserver, "ThreadingUnixStreamServer"):
            admin = mobile.local(folder / "control.sock", mobile.Admin, hub)
            print("管理套接字", folder / "control.sock", flush=True)
        print("同步服务已启动", config["url"], flush=True)
        if background:
            server.serve_forever()
            return
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            while True:
                line = input("list | approve 指纹 | revoke 指纹 | quit > ").strip()
                if line == "quit":
                    return
                try:
                    console(hub, line)
                except ValueError as exc:
                    print(str(exc) or "设备 ID 已被授权，或申请超时")
        finally:
            server.shutdown()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=ROOT / ".local/hub")
    actions = parser.add_subparsers(dest="action", required=True)
    setup = actions.add_parser("init")
    setup.add_argument("url")
    setup.add_argument("--cert", type=Path)
    setup.add_argument("--key", type=Path)
    serve = actions.add_parser("run")
    serve.add_argument("--bind", default="0.0.0.0")
    serve.add_argument("--background", action="store_true", help="仅 Unix，前台运行但不读终端输入，供服务管理器使用")
    args = parser.parse_args()
    os.umask(0o077)
    folder = args.dir.resolve()
    if args.action == "init":
        initialize(folder, args.url, args.cert, args.key)
    else:
        run(folder, args.bind, args.background)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        pass
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(str(exc))
