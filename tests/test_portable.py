from pathlib import Path
import hashlib
import http.client
import json
import os
import secrets
import shutil
import ssl
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy/mobile"))
import hub


class TestPortable(unittest.TestCase):
    def test_origin(self):
        self.assertEqual(hub.origin("https://ime.example.com:18780"), (18780, "DNS:ime.example.com"))
        self.assertEqual(hub.origin("https://127.0.0.1"), (443, "IP:127.0.0.1"))
        for bad in ["http://example.com", "https://a@b", "https://host:0",
                    "https://a:65536", "https://a:", "https://x?q", "https://x#y", "https://x/api"]:
            with self.assertRaises(ValueError):
                hub.origin(bad)
        self.assertEqual(hub.origin("https://a/"), (443, "DNS:a"))

    @unittest.skipUnless(shutil.which("openssl") or (os.name == "nt" and
                         Path("C:/Program Files/Git/usr/bin/openssl.exe").exists()), "needs openssl")
    def test_enrollment_over_tls(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            hub.initialize(folder, "https://127.0.0.1:18780")
            with self.assertRaises(ValueError):
                hub.initialize(folder, "https://127.0.0.1:18780")
            profile = json.loads((folder / "rime-cloud.json").read_text())
            self.assertEqual(set(profile), {"url", "certificate"})
            self.assertNotIn("PRIVATE KEY", profile["certificate"])
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(folder / "server.crt", folder / "server.key")
            trust = ssl.create_default_context(cadata=profile["certificate"])
            data = hub.mobile.Hub(folder / "data")
            key = secrets.token_hex(32)
            fingerprint = hashlib.sha256(key.encode()).hexdigest()[:16].upper()
            with hub.mobile.TLS(("127.0.0.1", 0), data, ctx) as service:
                thread = threading.Thread(target=service.serve_forever, daemon=True)
                thread.start()

                def request(path):
                    conn = http.client.HTTPSConnection(*service.server_address, context=trust, timeout=5)
                    try:
                        conn.request("POST", path, json.dumps({"id": "fixture"}),
                                     {"Authorization": "Bearer " + key})
                        response = conn.getresponse()
                        response.read()
                        return response.status
                    finally:
                        conn.close()

                try:
                    for _ in range(10):
                        self.assertEqual(request("/api/pair"), 404)
                    self.assertEqual(request("/v1/pair"), 202)
                    self.assertEqual(request("/v1/sync"), 403)
                    with self.assertRaises(ValueError):
                        hub.console(data, "approve " + fingerprint[:4])
                    hub.console(data, "approve " + fingerprint)
                    self.assertEqual(request("/v1/sync"), 200)
                    hub.console(data, "revoke " + fingerprint)
                    self.assertEqual(request("/v1/sync"), 403)
                finally:
                    service.shutdown()
                    thread.join(5)
