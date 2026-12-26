"""Test configuration and socket cleanup without a live vault, VPS, or GPU."""
import json
from pathlib import Path
import secrets
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import clear_stale
import relay
import voice_keys


class TestSettings(unittest.TestCase):
    def test_template_and_forward_target(self):
        config = json.loads(Path(__file__).with_name("relay.example.json").read_text(encoding="utf-8"))
        self.assertEqual(config["socket"], str(clear_stale.SOCKET).replace("\\", "/"))
        self.assertEqual(relay.remote_forward(config), relay.remote_forward({}))
        self.assertIn("unix/" + config["socket"],
                      Path(__file__).with_name("relay.caddy").read_text(encoding="utf-8"))
        self.assertEqual(relay.remote_forward({"socket": "/var/run/demo/upstream.sock"}),
                         "/var/run/demo/upstream.sock:127.0.0.1:18783")
        for value in ("../../upstream.sock", "/run/../upstream.sock", "tcp:22", "/tmp/other"):
            with self.assertRaises(ValueError):
                relay.remote_forward({"socket": value})

    def test_missing_helper_never_switches_vault(self):
        with tempfile.TemporaryDirectory() as d, patch.object(Path, "home", return_value=Path(d)):
            self.assertIsNone(voice_keys.helper_path())
            settings = Path(d) / ".rime-cloud-ime" / "voice.json"
            settings.parent.mkdir()
            settings.write_text('{"credential_helper": "missing.cmd"}', encoding="utf-8-sig")
            with self.assertRaises(ValueError):
                voice_keys.helper_path()

    def test_verifier_provision_rotate_and_revoke(self):
        with tempfile.TemporaryDirectory() as d, patch.object(relay, "helper_path", return_value=None), \
                patch.object(relay, "read_windows_key") as read_key:
            path = Path(d) / "mobile.sha256"
            gate = relay.Gate()
            old = None
            for _ in range(2):
                key = secrets.token_urlsafe(36)
                read_key.return_value = key
                relay.provision_boot(path)
                gate.mobile = relay.boot_verifier(path)
                self.assertTrue(gate.accepts("Bearer " + key))
                if old is not None:
                    self.assertFalse(gate.accepts("Bearer " + old))
                old = key
            read_key.return_value = None
            relay.provision_boot(path)
            self.assertFalse(path.exists())


class TestSocketCleanup(unittest.TestCase):
    """Simulate Linux socket metadata, including replacement during a probe."""
    def setUp(self):
        self.path = Mock()
        self.item = SimpleNamespace(st_mode=stat.S_IFSOCK, st_uid=1000, st_dev=1, st_ino=5)
        self.path.lstat.return_value = self.item
        self.enterContext(patch.object(clear_stale.os, "getuid", return_value=1000, create=True))
        self.enterContext(patch.object(clear_stale.socket, "AF_UNIX", 1, create=True))
        factory = self.enterContext(patch.object(clear_stale.socket, "socket"))
        self.connect = factory.return_value.__enter__.return_value.connect

    def test_wrong_type_or_owner(self):
        for mode, uid in [(stat.S_IFREG, 1000), (stat.S_IFLNK, 1000), (stat.S_IFSOCK, 0)]:
            self.item.st_mode, self.item.st_uid = mode, uid
            self.assertEqual(clear_stale.clear_stale(self.path), 2)
        self.connect.assert_not_called()
        self.path.unlink.assert_not_called()

    def test_live_unreachable_or_replaced(self):
        self.assertEqual(clear_stale.clear_stale(self.path), 3)
        self.connect.side_effect = TimeoutError
        self.assertEqual(clear_stale.clear_stale(self.path), 2)
        self.connect.side_effect = ConnectionRefusedError
        self.path.lstat.side_effect = [self.item, SimpleNamespace(st_dev=1, st_ino=6)]
        self.assertEqual(clear_stale.clear_stale(self.path), 2)
        self.path.unlink.assert_not_called()

    def test_refused_and_unchanged(self):
        self.connect.side_effect = ConnectionRefusedError
        self.assertEqual(clear_stale.clear_stale(self.path), 0)
        self.path.unlink.assert_called_once_with()

    def test_absent(self):
        self.path.lstat.side_effect = FileNotFoundError
        self.assertEqual(clear_stale.clear_stale(self.path), 0)
        self.path.unlink.assert_not_called()
