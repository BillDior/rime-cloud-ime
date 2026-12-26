import io
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/rime-hub"))
import mobile


def snapshot(device="phone", count=4):
    return ("# Rime user dictionary\n#@/db_name\tmy_rime_ice\n#@/db_type\tuserdb\n"
            f"#@/tick\t7\n#@/user_id\t{device}\n"
            + (f"ce shi \t测试\tc={count} d=1 t=7\n" if count else ""))


class TestMobile(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.hub = mobile.Hub(Path(folder.name))
        self.key = mobile.digest("test-device-fingerprint")
        self.hub.pair(self.key, "phone")

    def post(self, text, base=""):
        return self.hub.exchange(self.key, dict(id="phone", snapshot=text, base=base))

    def test_auth(self):
        self.assertEqual(self.post(snapshot())[0], 403)
        self.hub.authorize(self.key, "approve")
        self.assertEqual(self.hub.exchange(self.key, {"id": "other"})[0], 403)
        self.assertEqual(mobile.Hub(self.hub.root).pair(self.key, "phone")[0], 200)
        self.hub.authorize(self.key, "revoke")
        self.assertEqual(self.post(snapshot())[0], 403)
        self.assertNotIn(self.key, mobile.Hub(self.hub.root).devices)

    def test_reject_invalid(self):
        self.hub.authorize(self.key, "approve")
        for bad in ("../a", "/sdcard", ".", "rime-hub-restore", "rime-hub-managed", ""):
            with self.assertRaises(ValueError):
                self.hub.pair(self.key, bad)
        for bad in (snapshot("other"), "broken", snapshot()+"bad row", snapshot()+"\0"):
            with self.assertRaises(ValueError):
                self.post(bad)
        self.assertFalse(self.hub.store.list_devices())

    def test_conflict_and_history(self):
        self.hub.authorize(self.key, "approve")
        data = snapshot()
        res = self.post(data)[1]
        self.assertTrue(res["saved"])
        self.assertEqual(self.post(data)[1], res)
        for text, base in [(snapshot(count=1), ""), (snapshot(count=0), res["base"]), (None, "")]:
            conflict = self.post(text, base)[1]
            self.assertTrue(conflict["merge"])
            self.assertFalse(conflict["saved"])
            self.assertIn("rime-hub-restore", conflict["peers"])
        self.assertEqual(self.hub.store.aggregate_userdb()[0]["count"], 4)
        self.assertTrue(self.post(snapshot(count=8), res["base"])[1]["saved"])
        paths = list((self.hub.root/"history"/"phone").glob("*.txt"))
        self.assertEqual(paths[0].read_text(encoding="utf-8"), data)

    def test_multiple_devices(self):
        self.hub.authorize(self.key, "approve")
        other = mobile.digest("other-test-device")
        self.hub.pair(other, "second")
        self.hub.authorize(other, "approve")
        self.post(snapshot())
        incoming = self.hub.exchange(other, dict(id="second"))[1]
        self.assertEqual(incoming["peers"], {"phone": snapshot()})
        self.hub.store.upsert_dict_entry("苹果", "ping guo", 20)
        self.hub.store.ban_word("测试")
        response = self.post(snapshot())[1]
        managed = response["peers"][mobile.MANAGED]
        self.assertIn("苹果\tc=20", managed)
        self.assertIn("测试\tc=-", managed)
        self.assertFalse(self.hub.store.aggregate_userdb())

    def test_backup_excludes_credentials_and_lab(self):
        self.hub.authorize(self.key, "lab")
        self.post(snapshot())
        self.assertFalse(self.hub.store.list_devices())
        self.assertTrue(self.hub.lab.list_devices())
        other = mobile.digest("production-test")
        self.hub.pair(other, "second")
        self.hub.authorize(other, "approve")
        self.hub.exchange(other, dict(id="second", snapshot=snapshot("second")))
        class Writer(io.BytesIO):
            def close(self):
                pass
        stream = Writer()
        request = SimpleNamespace(settimeout=lambda _: None, makefile=lambda _: stream)
        mobile.Backup(request, None, SimpleNamespace(hub=self.hub))
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r:gz") as archive:
            self.assertEqual(set(archive.getnames()), {"dicts/blacklist.txt", "dicts/my_custom.dict.yaml",
                "dicts/custom_phrase_double.txt", "sync/second/" + mobile.NAME})
            self.assertEqual(archive.extractfile("sync/second/" + mobile.NAME).read().decode(), snapshot("second"))
