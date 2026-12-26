"""Optional Windows integration tests. Use a separate, clean machine without a running Weasel."""
from pathlib import Path
import ctypes
from ctypes import wintypes
import json
import os
import secrets
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy/mobile"))
sys.path.insert(0, str(ROOT / "clients/desktop-sync"))
import hub
import local_state
import native_rime
import rime_cloud

BUILD = os.environ.get("WEASEL_TEST_BUILD")
STOCK = os.environ.get("WEASEL_TEST_STOCK")
SNAPSHOT = ("# Rime user dictionary\n#@/db_name\tmy_rime_ice\n#@/db_type\tuserdb\n"
            "#@/tick\t7\n#@/user_id\tphone\nshou ji \t手机\tc=4 d=1 t=7\n")


@unittest.skipUnless(sys.platform == "win32" and BUILD and STOCK, "requires isolated Weasel test directories")
class TestWeaselCloud(unittest.TestCase):
    def setUp(self):
        self.api = ctypes.windll.user32
        self.api.FindWindowW.restype = wintypes.HWND
        self.api.GetDlgItem.restype = wintypes.HWND
        self.api.GetDlgItem.argtypes = [wintypes.HWND, ctypes.c_int]
        self.api.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        self.api.PostMessageW.argtypes = self.api.SendMessageW.argtypes
        self.api.IsWindowEnabled.argtypes = [wintypes.HWND]
        if self.api.FindWindowW("WeaselIPCWindow_1.0", None) or native_rime.registry("RimeUserDir"):
            self.skipTest("requires no running Weasel or registry override")
        tmp = tempfile.TemporaryDirectory(prefix="weasel cloud ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = self.root / "app"
        shutil.copytree(STOCK, self.app)
        self.user = self.root / "Rime"
        self.user.mkdir()
        (self.user / "installation.yaml").write_text("installation_id: desktop\n", encoding="utf-8")
        self.env = dict(os.environ, APPDATA=tmp.name, LOCALAPPDATA=tmp.name, TEMP=tmp.name, TMP=tmp.name)
        self.state = self.root / "RimeCloudIME"
        self.build = Path(BUILD).resolve()

    def host(self, action, *args, success=True):
        proc = subprocess.run([self.build / "TestHost.exe", action, self.user,
                               self.app / "WeaselDeployer.exe", *args],
                              cwd=self.root, env=self.env, timeout=60, capture_output=True)
        self.assertEqual(proc.returncode, 0 if success else 1, action)
        return proc.stdout.decode("utf-8")

    def serve(self):
        folder = self.root / "server"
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
        self.path = folder / "rime-cloud.json"
        data = local_state.read_json(self.path)
        data["url"] = "https://127.0.0.1:" + str(server.server_port)
        self.path.write_text(json.dumps(data))
        self.profile = rime_cloud.Profile.parse(data)

    def test_upgrade_and_restore(self):
        self.check_upgrade([])

    def test_upgrade_while_running_and_restore(self):
        self.check_upgrade(["live"])

    def check_upgrade(self, options):
        server = self.app / "WeaselServer.exe"
        original = server.read_bytes()
        subprocess.run([self.build / "TestSetup.exe", self.app, *options], cwd=self.root,
                       env=self.env, check=True, timeout=130)
        self.assertEqual(original, server.read_bytes())
        self.assertFalse(list(self.app.glob("*.bak")))

    def test_certificate_mismatch_never_sends_pairing(self):
        self.serve()
        other = self.root / "other"
        hub.initialize(other, self.profile.url)
        self.host("setup", other / "rime-cloud.json", success=False)
        self.assertFalse(self.db.listing()["pending"])

    def test_pair_merge_conflict_revocation_and_disconnect(self):
        self.serve()
        self.host("setup", self.path)
        self.host("sync", success=False)
        self.assertFalse(list(self.db.store.sync_dir.glob("*/*.txt")))
        key = next(iter(self.db.listing()["pending"]))
        self.db.authorize(key, "approve")
        self.host("pair")
        self.db.store.upsert_dict_entry("云端", "yun duan", 20)
        self.assertIn("有效词条 1 条", self.host("sync"))
        old = SNAPSHOT.replace("user_id\tphone", "user_id\tdesktop")
        state = local_state.load(self.state)
        self.assertTrue(self.db.exchange(key, dict(id="desktop", base=state["base"], snapshot=old))[1]["saved"])
        self.assertIn("有效词条 2 条", self.host("sync"))
        self.db.store.ban_word("手机", "shou ji")
        self.assertIn("有效词条 1 条", self.host("sync"))
        self.host("on")
        self.assertTrue(local_state.load(self.state)["weasel_auto"])
        self.host("off")
        self.db.authorize(key, "revoke")
        last = local_state.load(self.state)["last"]
        self.host("sync", success=False)
        self.assertEqual(local_state.load(self.state)["last"], last)
        self.host("disconnect")
        self.assertFalse(local_state.load(self.state))
        self.assertFalse(list(self.state.glob("*.dpapi")))

    def test_real_tray_and_previous_identity(self):
        self.serve()
        self.state.mkdir()
        store = local_state.WindowsStore(self.state)
        state = local_state.configure(self.state, self.profile, "desktop", store)
        desktop = rime_cloud.Client(self.profile, store.get(state["account"]))
        mobile = rime_cloud.Client(self.profile, secrets.token_hex(32))
        for client, name in ((desktop, "desktop"), (mobile, "phone")):
            self.assertFalse(client.pair(name))
            self.db.authorize(rime_cloud.digest(client.key), "approve")
        mobile.exchange("phone", "", SNAPSHOT)
        self.db.store.upsert_dict_entry("云端", "yun duan", 20)
        shutil.copy2(self.build / "WeaselServer.exe", self.app)
        api = self.api
        child = subprocess.Popen([self.app / "WeaselServer.exe"], cwd=self.app, env=self.env,
                                 creationflags=subprocess.CREATE_NO_WINDOW)

        def wait(predicate, timeout=30):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                self.assertIsNone(child.poll(), "WeaselServer exited")
                result = predicate()
                if result:
                    return result
                time.sleep(0.15)
            self.fail("timed out waiting for Weasel")

        def window(cls=None, title=None):
            hwnd = api.FindWindowW(cls, title)
            if hwnd:
                pid = wintypes.DWORD()
                api.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
                if pid.value == child.pid:
                    return hwnd

        def text(hwnd, control):
            buf = ctypes.create_unicode_buffer(2048)
            api.SendMessageW(api.GetDlgItem(hwnd, control), 13, 2048, ctypes.addressof(buf))
            return buf.value

        ipc = None
        try:
            ipc = wait(lambda: window(cls="WeaselIPCWindow_1.0"))
            api.PostMessageW(ipc, 0x111, 40101, 0)
            dialog = wait(lambda: window(title="小狼毫 · 云词库设置"))
            wait(lambda: state["fingerprint"] in text(dialog, 710))
            api.PostMessageW(dialog, 0x111, 713, 0)
            wait(lambda: not api.IsWindowEnabled(api.GetDlgItem(dialog, 713)))
            def ready():
                result = ctypes.c_size_t()
                self.assertTrue(api.SendMessageTimeoutW(wintypes.HWND(ipc), 0, 0, 0, 2, 2000, ctypes.byref(result)))
                return api.IsWindowEnabled(api.GetDlgItem(dialog, 713))
            wait(ready, timeout=60)
            self.assertIn("有效词条 2 条", text(dialog, 710))
            self.assertIn("云端", mobile.exchange("phone", "", SNAPSHOT)["peers"]["desktop"])
            api.PostMessageW(dialog, 0x10, 0, 0)
            wait(lambda: not window(title="小狼毫 · 云词库设置"))
            api.PostMessageW(ipc, 0x111, 40102, 0)
            popup = wait(lambda: window(title="小狼毫 · 云词库"))
            self.assertIn("有效词条 2 条", text(popup, 65535))
            api.PostMessageW(popup, 0x111, 1, 0)
        finally:
            if ipc:
                api.PostMessageW(ipc, 0x10, 0, 0)
            try:
                child.wait(15)
            except subprocess.TimeoutExpired:
                child.terminate()
                child.wait(5)
        self.assertEqual(child.returncode, 0)
