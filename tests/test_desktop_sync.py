"""Desktop client contract tests. Only disposable Hub, Rime and credential folders."""
from pathlib import Path
import json
import os
import plistlib
import secrets
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy/mobile"))
sys.path.insert(0, str(ROOT / "clients/desktop-sync"))
import hub
import cloud
import local_state as local
import native_rime
import schedule
from rime_cloud import (
    Client, CloudError, DATABASE, Profile, RESTORE, SNAPSHOT, digest, fingerprint,
    synchronize, validate,
)

MANAGER = os.environ.get("RIME_DICT_MANAGER")
OPENSSL = shutil.which("openssl") or (os.name == "nt" and
                                     Path("C:/Program Files/Git/usr/bin/openssl.exe").is_file())
LOCAL = "dian nao \t电脑\tc=3 d=1 t=7\n"
MOBILE = "shou ji \t手机\tc=4 d=1 t=7\n"
OLD = "li shi \t历史\tc=2 d=1 t=7\n"


def snapshot(device, records=LOCAL):
    return ("# Rime user dictionary\n#@/db_name\tmy_rime_ice\n#@/db_type\tuserdb\n"
            "#@/tick\t7\n#@/user_id\t" + device + "\n" + records)


def setup_rime(folder):
    folder.mkdir(exist_ok=True)
    (folder / "installation.yaml").write_text(
        f'installation_id: "desktop"  # local\nsync_dir: \'{(folder / "sync").as_posix()}\'\n',
        encoding="utf-8")


class TestDesktop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        setup_rime(self.folder)

    def test_profile_and_device(self):
        for url in ("http://host", "https://example.org/path", "https://a@b",
                    "https://x:0", "https://x:99999", "https://x?q", "https://x#"):
            with self.assertRaises(CloudError):
                Profile.parse({"url": url})
        for extras in ({"token": "unused"}, {"certificate": "malformed"}):
            with self.assertRaises(CloudError):
                Profile.parse({"url": "https://example.org", **extras})
        self.assertEqual(Profile.parse({"url": "https://example.org/"}).url, "https://example.org")
        self.assertEqual(native_rime.installation(self.folder), ("desktop", self.folder / "sync"))
        path = self.folder / "installation.yaml"
        for entry in ("../other", RESTORE, "a\ninstallation_id: b", "a\nsync_dir: relative"):
            path.write_text("installation_id: " + entry, encoding="utf-8")
            with self.assertRaises(CloudError):
                native_rime.installation(self.folder)

    def test_reject_invalid_peers_and_receipts(self):
        native = Mock(device="desktop")
        native.export.return_value = snapshot("desktop")
        client = Mock()
        good = dict(saved=True, merge=False, base=digest(snapshot("desktop")), peers={})
        for update in ({"peers": {"../phone": snapshot("../phone")}},
                       {"peers": {"phone": snapshot("other")}},
                       {"peers": {"phone": snapshot("phone") + "#@/db_name\tother\n"}},
                       {"peers": {"phone": snapshot("phone", "bad\n")}},
                       {"base": "a" * 64}, {"merge": True}, {"saved": False}):
            client.exchange.return_value = {**good, **update}
            with self.assertRaises(CloudError):
                synchronize(client, native, "")
        native.merge.assert_not_called()
        self.assertEqual(validate(snapshot("desktop", LOCAL + MOBILE.replace("c=4", "c=-1")), "desktop"), 1)

    def test_no_overwrite_after_failed_restore(self):
        native = Mock(device="desktop")
        native.merge.return_value = native.export.return_value = snapshot("desktop")
        client = Mock()
        client.exchange.return_value = dict(saved=False, merge=True, base=digest(snapshot("desktop", OLD)),
                                            peers={RESTORE: snapshot(RESTORE, OLD)})
        with self.assertRaisesRegex(CloudError, "缺少记录"):
            synchronize(client, native, "")
        client.exchange.assert_called_once()

    def test_no_stale_backup_and_no_run_during_typing(self):
        native = native_rime.Native(self.folder, "unused", automatic=True)
        native.snapshot.parent.mkdir(parents=True)
        native.snapshot.write_text(snapshot("desktop"), encoding="utf-8")
        self.assertIsNone(native.export())
        (self.folder / (DATABASE + ".userdb")).mkdir()
        with patch.object(native_rime, "idle_seconds", return_value=2), patch("subprocess.run") as proc:
            with self.assertRaisesRegex(CloudError, "推迟"):
                native.export()
            proc.assert_not_called()
        with patch.object(native, "run") as run, patch("time.monotonic", side_effect=[0, 4]):
            with self.assertRaisesRegex(CloudError, "新的 Rime 快照"):
                native.export()
            run.assert_called_once_with("/dict", "backup", DATABASE)

    def test_lock_and_local_account(self):
        with local.exclusive(self.folder):
            with self.assertRaises(CloudError), local.exclusive(self.folder):
                self.fail("duplicate job")
        with local.exclusive(self.folder):
            store = Mock()
            profile = Profile("https://example.org")
            state = local.configure(self.folder, profile, "desktop", store)
            key = store.put.call_args.args[1]
            self.assertTrue(key not in json.dumps(local.load(self.folder)))
            self.assertEqual(state["fingerprint"], fingerprint(key))
            self.assertFalse(state["automatic"])
            self.assertEqual(state, local.configure(self.folder, profile, "desktop", store))
            store.put.assert_called_once()
            with self.assertRaises(CloudError):
                local.configure(self.folder, Profile("https://other.example.org"), "desktop", store)
            state["profile"]["url"] = "https://other.example.org"
            local.save(self.folder, state)
            store.get.return_value = key
            with patch.object(local, "state_dir", return_value=self.folder), \
                    patch.object(cloud, "user_dir", return_value=self.folder), \
                    patch.object(local, "WindowsStore", return_value=store), \
                    patch.object(local, "MacStore", return_value=store), patch.object(cloud, "Client") as client:
                self.assertEqual(cloud.run("pair")[0], 1)
                client.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_dpapi(self):
        store = local.WindowsStore(self.folder)
        key = secrets.token_hex(32)
        store.put("test", key)
        self.assertTrue(key.encode() not in store.path("test").read_bytes())
        self.assertTrue(store.get("test") == key)
        store.delete("test")
        self.assertFalse(store.path("test").exists())

    def test_schedule(self):
        agent = plistlib.loads(schedule.agent())
        self.assertEqual(agent["StartInterval"], 1800)
        self.assertEqual(agent["ProgramArguments"][-1], "tick")
        with patch.object(local, "state_dir", return_value=self.folder), \
                patch.object(cloud, "idle_seconds", return_value=3), patch.object(cloud, "Client") as client:
            self.assertEqual(cloud.run("tick")[0], 0)
            local.save(self.folder, {"automatic": True})
            self.assertEqual(cloud.run("tick")[0], 0)
            client.assert_not_called()

    def test_portable_program_is_installed_only_on_opt_in(self):
        download = self.folder / "download.exe"
        download.write_bytes(b"version1")
        with patch.object(schedule, "state_dir", return_value=self.folder), \
                patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(download)):
            installed = self.folder / "bin/RimeCloudSync.exe"
            schedule.windows_command("off")
            self.assertFalse(installed.exists())
            self.assertEqual(schedule.windows_command("links"), (str(installed), ""))
            self.assertEqual(installed.read_bytes(), b"version1")
            download.write_bytes(b"version2")
            self.assertEqual(schedule.windows_command("on"), (str(installed), ""))
            self.assertEqual(installed.read_bytes(), b"version2")

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell")
    def test_task_script_and_upgrade(self):
        shell = ["powershell.exe", "-NoProfile", "-NonInteractive"]
        subprocess.run([*shell, "-Command", "$ErrorActionPreference='Stop'; "
                        "$null=[scriptblock]::Create($env:TEST_TASK)"],
                       env={**os.environ, "TEST_TASK": schedule.WINDOWS}, check=True)
        source, target = self.folder / "bundle", self.folder / "Rime"
        keep = ("sync/desktop/" + SNAPSHOT, "installation.yaml", "my_custom.dict.yaml",
                "my_contacts.dict.yaml", "custom_phrase_double.txt", "my_rime_ice.userdb/CURRENT")
        for name in (*keep, "cloud-sync/cloud.py"):
            for directory in (source, target):
                path = directory / name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_text(directory.name)
        result = subprocess.run([*shell, "-File", ROOT / "scripts/install_windows.ps1",
                                 "-BundleDir", source, "-TargetDir", target], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in keep:
            self.assertEqual((target / name).read_text(), "Rime")
        self.assertEqual((target / "cloud-sync/cloud.py").read_text(), "bundle")
        self.assertFalse((target / "cloud-sync/cloud-sync").exists())


class TestEngine(native_rime.Native):
    """Drive the same native backup/restore operations without touching the installed IME."""

    def run(self, *args):
        exe = Path(MANAGER).resolve()
        if args[0] == "/dict":
            args = ("--" + args[1], *args[2:])
        env = {**os.environ, "PATH": str(exe.parents[1] / "lib") + os.pathsep + os.environ["PATH"]}
        subprocess.run([exe, *args], cwd=self.folder, env=env, check=True, capture_output=True, timeout=20)


@unittest.skipUnless(OPENSSL, "requires openssl")
class TestDesktopTLS(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        self.folder = folder / "desktop"
        setup_rime(self.folder)
        hub.initialize(folder, "https://127.0.0.1:18780")
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(folder / "server.crt", folder / "server.key")
        self.db = hub.mobile.Hub(folder / "data")
        server = hub.mobile.TLS(("127.0.0.1", 0), self.db, ctx)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)
        profile = local.read_json(folder / "rime-cloud.json")
        profile["url"] = "https://127.0.0.1:" + str(server.server_port)
        self.profile = Profile.parse(profile)
        self.desktop = Client(self.profile, secrets.token_hex(32))

    def approve(self, client, device):
        self.assertFalse(client.pair(device))
        self.db.authorize(digest(client.key), "approve")
        self.assertTrue(client.pair(device))

    def test_authorization_and_two_way_merge(self):
        native = Mock(device="desktop")
        with self.assertRaisesRegex(CloudError, "管理页"):
            synchronize(self.desktop, native, "")
        native.export.assert_not_called()
        self.assertFalse(list(self.db.store.sync_dir.glob("*/*.txt")))
        self.approve(self.desktop, "desktop")
        native.export.return_value = None
        self.assertFalse(synchronize(self.desktop, native, "")["saved"])
        phone = Client(self.profile, secrets.token_hex(32))
        self.approve(phone, "phone")
        phone.exchange("phone", "", snapshot("phone", MOBILE))
        native.export.return_value = snapshot("desktop")
        native.merge.return_value = snapshot("desktop", LOCAL + MOBILE)
        receipt = synchronize(self.desktop, native, "")
        self.assertEqual(receipt["count"], 2)
        self.assertEqual(receipt["base"], digest(native.merge.return_value))
        self.assertEqual(phone.exchange("phone", "", snapshot("phone", MOBILE))["peers"]["desktop"],
                         native.merge.return_value)
        native.export.return_value = native.merge.return_value
        self.assertEqual(synchronize(self.desktop, native, receipt["base"], receipt["peers_digest"]), receipt)
        native.merge.assert_called_once()
        self.db.authorize(digest(self.desktop.key), "revoke")
        native.export.reset_mock()
        with self.assertRaises(CloudError):
            synchronize(self.desktop, native, receipt["base"])
        native.export.assert_not_called()

    def test_pin_checked_before_pair(self):
        self.desktop.pin = b"different"
        with self.assertRaisesRegex(CloudError, "证书"):
            self.desktop.pair("desktop")
        self.assertFalse(self.db.listing()["pending"])

    def test_panel_commands(self):
        store = Mock()
        native = Mock(device="desktop")
        native.export.return_value = snapshot("desktop")
        with patch.object(local, "state_dir", return_value=self.folder), \
                patch.object(local, "WindowsStore", return_value=store), \
                patch.object(local, "MacStore", return_value=store), \
                patch.object(cloud, "user_dir", return_value=self.folder), \
                patch.object(cloud, "installed_engine"), patch.object(cloud, "Native", return_value=native), \
                patch.object(cloud, "idle_seconds", return_value=120), patch.object(cloud, "schedule") as jobs:
            store.get.side_effect = lambda account: store.put.call_args.args[1]
            self.assertIn("核对", cloud.operation("setup", self.profile))
            self.assertEqual(cloud.run("on")[0], 1)
            jobs.assert_not_called()
            self.db.authorize(next(iter(self.db.listing()["pending"])), "approve")
            self.assertIn("有效词条 1 条", cloud.operation("sync"))
            self.assertIn("30 分钟", cloud.operation("on"))
            jobs.assert_called_once_with(True)
            self.assertIn("有效词条 1 条", cloud.operation("tick"))
            self.assertIn("关闭", cloud.operation("off"))
            jobs.assert_called_with(False)
            cloud.operation("disconnect")
            store.delete.assert_called_once()
            self.assertFalse(local.load(self.folder))

    @unittest.skipUnless(MANAGER, "set RIME_DICT_MANAGER to librime's rime_dict_manager executable")
    def test_real_librime_migration_and_server_dictionary(self):
        old = Client(self.profile, secrets.token_hex(32))
        self.approve(old, "desktop")
        old.exchange("desktop", "", snapshot("desktop", OLD))
        self.db.authorize(digest(old.key), "revoke")
        self.approve(self.desktop, "desktop")
        phone = Client(self.profile, secrets.token_hex(32))
        self.approve(phone, "phone")
        phone.exchange("phone", "", snapshot("phone", MOBILE))
        self.db.store.upsert_dict_entry("云端", "yun duan", 20)
        native = TestEngine(self.folder, MANAGER)
        native.merge({"fixture": snapshot("fixture")})
        receipt = synchronize(self.desktop, native, "")
        self.assertEqual(receipt["count"], 4)
        self.assertEqual(receipt["base"], digest(native.export()))
        received = phone.exchange("phone", "", snapshot("phone", MOBILE))["peers"]["desktop"]
        for word in ("电脑", "手机", "历史", "云端"):
            self.assertIn("\t" + word + "\t", received)
        self.db.store.ban_word("手机", "shou ji")
        receipt = synchronize(self.desktop, native, receipt["base"], receipt["peers_digest"])
        self.assertEqual(receipt["count"], 3)
        self.assertEqual(receipt["base"], digest(native.export()))
        native.mac = True
        self.db.store.upsert_dict_entry("鼠须管", "shu xu guan", 2)
        receipt = synchronize(self.desktop, native, receipt["base"], receipt["peers_digest"])
        self.assertEqual(receipt["count"], 4)
        self.assertIn("鼠须管", native.export())
        self.assertFalse(list(native.sync.glob("rime-cloud-*")))
