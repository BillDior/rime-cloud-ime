"""Run the Android instrumentation against a temporary local hub with synthetic words only."""
import argparse
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services/rime-hub"))
import mobile


class Fixture(mobile.Hub):
    """Approve the first isolated test device in this disposable database only."""

    def pair(self, key, device):
        code, response = super().pair(key, device)
        if code == 202 and device != "fixture" and len(self.devices) == 1:
            self.authorize(key, "approve")
        return code, response


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--serial", required=True)
    args.add_argument("--adb", default="adb")
    args.add_argument("--openssl", default="openssl")
    opt = args.parse_args()
    package = "com.osfans.trime.bibi.zrm17.typingtest"

    def adb(*command, **options):
        return subprocess.run([opt.adb, "-s", opt.serial, *command], check=True, **options)

    abi = adb("shell", "getprop", "ro.product.cpu.abilist", capture_output=True).stdout
    if b"x86_64" not in abi:
        raise SystemExit("Only run this fixture on an x86_64 test emulator")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        cert, key = root / "localhost.crt", root / "localhost.key"
        subprocess.run([opt.openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                        "-days", "1", "-subj", "/CN=127.0.0.1", "-addext",
                        "subjectAltName=IP:127.0.0.1", "-keyout", str(key), "-out", str(cert)],
                       stderr=subprocess.PIPE, check=True)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        hub = Fixture(root / "state")
        peer = mobile.digest("synthetic-peer")
        hub.pair(peer, "fixture")
        hub.authorize(peer, "approve")
        row = ["下班", "运动", 3, int(time.time()) // 86400, 0, 0]
        req = dict(id="fixture", linksV1=[row])
        hub.exchange(peer, req)
        with mobile.TLS(("127.0.0.1", 0), hub, ctx) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            port = "tcp:28789"
            remote = f"/sdcard/Android/data/{package}/files/localhost-hub-test.crt"
            adb("reverse", "--no-rebind", port, "tcp:" + str(server.server_port))
            try:
                adb("shell", "mkdir", "-p", remote.rsplit("/", 1)[0])
                adb("push", str(cert), remote, capture_output=True)
                log = adb("shell", "am", "instrument", "-w", "-e", "typing", "true",
                          "-e", "engine", "true", package + ".test/com.osfans.trime.VoicePreviewSmoke",
                          stdout=subprocess.PIPE, timeout=330).stdout.decode("utf8")
                print(log)
                if "INSTRUMENTATION_CODE: -1" not in log or "peers=PASS" not in log:
                    raise SystemExit("instrumentation failed")
                result = hub.exchange(peer, req)[1]["linksV1"]["others"]
                if len(result) != 1 or result[0][:3] != ["下班", "回家", 2]:
                    raise SystemExit("unexpected aggregate")
                print("HTTPS PASS: paired, Android snapshot verified by second device, retry did not double hits")
            finally:
                server.shutdown()
                adb("reverse", "--remove", port)
                adb("shell", "rm", "-f", remote)


if __name__ == "__main__":
    main()
