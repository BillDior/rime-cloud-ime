from __future__ import annotations

import base64
import http.client
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
_HUB_DIR = REPO_ROOT / "services/rime-hub"
if str(_HUB_DIR) not in sys.path:
    sys.path.insert(0, str(_HUB_DIR))

import dict_store  # noqa: E402

_hub_spec = importlib.util.spec_from_file_location("rime_hub_server", _HUB_DIR / "server.py")
assert _hub_spec and _hub_spec.loader
hub_server = importlib.util.module_from_spec(_hub_spec)
sys.modules["rime_hub_server"] = hub_server
_hub_spec.loader.exec_module(hub_server)


class TestRimeHub(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="rime_hub_test_")
        self.root = Path(self.tmp.name)
        self.data_dir = self.root / "dicts"
        self.sync_dir = self.root / "sync"
        self.token = "synthetic-test-token-123"
        self.store = dict_store.DictStore(self.data_dir, self.sync_dir)
        self.httpd = hub_server.RimeHubServer(
            ("127.0.0.1", 0),
            store=self.store,
            token=self.token,
        )
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)
        self.tmp.cleanup()

    def _req(
        self,
        method: str,
        path: str,
        *,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            data = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, resp_headers, data
        finally:
            conn.close()

    def _bearer(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def _basic(self, user: str = "rime") -> dict[str, str]:
        raw = base64.b64encode(f"{user}:{self.token}".encode("utf-8")).decode("ascii")
        return {"Authorization": f"Basic {raw}"}

    def test_health_ui_and_auth(self) -> None:
        status, _, data = self._req("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["status"], "ok")

        status, hdrs, data = self._req("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", hdrs["content-type"])
        self.assertIn(b"Rime Hub", data)

        # Unauthenticated API & DAV must reject
        for path in ("/api/dict", "/api/phrases", "/api/userdb", "/dav/"):
            status, hdrs, _ = self._req("GET", path)
            self.assertEqual(status, 401, f"{path} should require auth")
            self.assertIn("www-authenticate", hdrs)

        # Both Bearer and Basic work
        status, _, _ = self._req("GET", "/api/dict", headers=self._bearer())
        self.assertEqual(status, 200)
        status, _, _ = self._req("GET", "/api/dict", headers=self._basic())
        self.assertEqual(status, 200)

    def test_dict_and_phrase_crud_and_export(self) -> None:
        h = {**self._bearer(), "Content-Type": "application/json"}
        payload = json.dumps({"word": "测试词汇", "pinyin": "ce shi ci hui", "weight": 250}).encode("utf-8")
        status, _, data = self._req("POST", "/api/dict", body=payload, headers=h)
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(data)["item"]["word"], "测试词汇")

        status, _, data = self._req("GET", "/api/dict?q=ce", headers=self._bearer())
        self.assertEqual(status, 200)
        items = json.loads(data)["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["weight"], 250)

        status, hdrs, raw_yaml = self._req("GET", "/api/dict/export", headers=self._bearer())
        self.assertEqual(status, 200)
        text = raw_yaml.decode("utf-8")
        self.assertIn("测试词汇\tce shi ci hui\t250", text)
        # Header before "..." is valid YAML
        header_yaml = text.split("---", 1)[1].split("...", 1)[0]
        meta = yaml.safe_load(header_yaml)
        self.assertEqual(meta["name"], "my_custom")
        self.assertIn("attachment", hdrs["content-disposition"])

        status, _, data = self._req("DELETE", "/api/dict?word=%E6%B5%8B%E8%AF%95%E8%AF%8D%E6%B1%87", headers=self._bearer())
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["removed"], 1)

        # Phrases CRUD
        p_body = json.dumps({"text": "收到，马上处理", "code": "sdms", "weight": 20}).encode("utf-8")
        status, _, _ = self._req("POST", "/api/phrases", body=p_body, headers=h)
        self.assertEqual(status, 201)
        status, _, data = self._req("GET", "/api/phrases", headers=self._bearer())
        self.assertEqual(len(json.loads(data)["items"]), 1)
        status, _, data = self._req("DELETE", "/api/phrases?text=%E6%94%B6%E5%88%B0%EF%BC%8C%E9%A9%AC%E4%B8%8A%E5%A4%84%E7%90%86", headers=self._bearer())
        self.assertEqual(json.loads(data)["removed"], 1)

    def test_userdb_aggregate_promote_and_ban(self) -> None:
        win_dir = self.sync_dir / "windows-pc"
        and_dir = self.sync_dir / "android-fold"
        win_dir.mkdir(parents=True)
        and_dir.mkdir(parents=True)

        (win_dir / "my_rime_ice.userdb.txt").write_text(
            "# Rime user dictionary\n"
            "ruan lu you \t软路由\tc=5 d=1.0 t=100\n"
            "cuo bie zi \t错别字词\tc=2 d=1.0 t=90\n",
            encoding="utf-8",
        )
        (and_dir / "my_rime_ice.userdb.txt").write_text(
            "# Rime user dictionary\n"
            "ruan lu you \t软路由\tc=3 d=1.0 t=120\n"
            "zhe die ping \t折叠屏\tc=4 d=1.0 t=130\n",
            encoding="utf-8",
        )

        status, _, data = self._req("GET", "/api/userdb", headers=self._bearer())
        self.assertEqual(status, 200)
        parsed = json.loads(data)
        self.assertEqual(len(parsed["devices"]), 2)
        by_word = {it["word"]: it for it in parsed["items"]}
        self.assertEqual(by_word["软路由"]["count"], 8)
        self.assertEqual(by_word["软路由"]["devices"], ["android-fold", "windows-pc"])

        # Promote 折叠屏 to my_custom.dict.yaml
        h = {**self._bearer(), "Content-Type": "application/json"}
        status, _, _ = self._req(
            "POST",
            "/api/userdb/promote",
            body=json.dumps({"word": "折叠屏", "pinyin": "zhe die ping", "weight": 300}).encode("utf-8"),
            headers=h,
        )
        self.assertEqual(status, 201)
        self.assertIn("折叠屏\tzhe die ping\t300", self.store.export_dict_yaml())

        # Ban 错别字词 -> tombstoned c=-1 in snapshot and hidden from active userdb
        status, _, data = self._req(
            "POST",
            "/api/userdb/ban",
            body=json.dumps({"word": "错别字词"}).encode("utf-8"),
            headers=h,
        )
        self.assertEqual(status, 200)
        ban_res = json.loads(data)
        self.assertEqual(ban_res["tombstoned_entries"], 1)
        self.assertEqual(ban_res["files_modified"], 1)
        win_snap = (win_dir / "my_rime_ice.userdb.txt").read_text(encoding="utf-8")
        self.assertIn("错别字词\tc=-1", win_snap)

        status, _, data = self._req("GET", "/api/userdb", headers=self._bearer())
        words = [it["word"] for it in json.loads(data)["items"]]
        self.assertNotIn("错别字词", words)

    def test_webdav_full_lifecycle_and_path_traversal_guard(self) -> None:
        h = self._basic("android")

        status, hdrs, _ = self._req("OPTIONS", "/dav/", headers=h)
        self.assertEqual(status, 200)
        self.assertEqual(hdrs["dav"], "1")
        self.assertIn("PROPFIND", hdrs["allow"])

        status, _, _ = self._req("MKCOL", "/dav/android-fold", headers=h)
        self.assertEqual(status, 201)

        sample = b"# snapshot\nni hao \t\xe4\xbd\xa0\xe5\xa5\xbd\tc=1 d=1 t=1\n"
        status, _, _ = self._req("PUT", "/dav/android-fold/test.userdb.txt", body=sample, headers=h)
        self.assertEqual(status, 201)

        status, _, data = self._req("GET", "/dav/android-fold/test.userdb.txt", headers=h)
        self.assertEqual(status, 200)
        self.assertEqual(data, sample)

        status, hdrs, data = self._req("HEAD", "/dav/android-fold/test.userdb.txt", headers=h)
        self.assertEqual(status, 200)
        self.assertEqual(int(hdrs["content-length"]), len(sample))
        self.assertEqual(data, b"")

        status, hdrs, xml_data = self._req(
            "PROPFIND",
            "/dav/android-fold/",
            headers={**h, "Depth": "1"},
        )
        self.assertEqual(status, 207)
        self.assertIn("xml", hdrs["content-type"])
        self.assertIn(b"test.userdb.txt", xml_data)

        status, _, _ = self._req(
            "MOVE",
            "/dav/android-fold/test.userdb.txt",
            headers={**h, "Destination": f"http://127.0.0.1:{self.port}/dav/android-fold/moved.userdb.txt"},
        )
        self.assertEqual(status, 201)

        status, _, _ = self._req("DELETE", "/dav/android-fold/moved.userdb.txt", headers=h)
        self.assertEqual(status, 204)

        # Path traversal must be blocked
        for bad_path in ("/dav/../dicts/my_custom.dict.yaml", "/dav/%2e%2e/secret.txt", "/dav/a/../../x"):
            status, _, _ = self._req("GET", bad_path, headers=h)
            self.assertEqual(status, 403, f"Traversal {bad_path} must return 403")


if __name__ == "__main__":
    unittest.main()
