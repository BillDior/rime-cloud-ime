"""Exercise the local ingress with ephemeral credentials and no upstream traffic."""
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import unittest

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from multidict import CIMultiDict

from relay import Gate, token_hash


class TestIngress(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.gate = Gate()
        self.key = secrets.token_urlsafe(32)
        self.path = "/v1/realtime?intent=transcription"
        app = web.Application(middlewares=[self.gate.check])

        async def upstream(request):
            return web.Response(status=204)

        app.router.add_get("/v1/realtime", upstream)
        app.router.add_get("/health", upstream)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def status(self, key=None, path=None):
        headers = {"Authorization": "Bearer " + key} if key else {}
        async with self.client.get(path or self.path, headers=headers) as response:
            return response.status

    async def test_mobile_and_duplicate_headers(self):
        self.assertEqual(await self.status(self.key), 401)
        self.gate.mobile = token_hash(self.key)
        self.assertEqual(await self.status(), 401)
        self.assertEqual(await self.status(secrets.token_urlsafe(32)), 401)
        self.assertEqual(await self.status(self.key), 204)
        self.assertEqual(await self.status(self.key, "/health"), 404)
        both = CIMultiDict([("Authorization", "Bearer " + self.key)] * 2)
        async with self.client.get(self.path, headers=both) as response:
            self.assertEqual(response.status, 401)
        self.gate.mobile = None
        self.assertEqual(await self.status(self.key), 401)

    async def test_probe_expiry(self):
        self.gate.probe = token_hash(self.key)
        self.gate.expires = time.monotonic() + 10
        self.assertEqual(await self.status(self.key), 204)
        self.gate.expires = time.monotonic() - 1
        self.assertEqual(await self.status(self.key), 401)

    def test_child_verifier(self):
        # The synthetic value exists only in this test and its direct child.
        result = subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("relay.py")), "digest"],
                                env=dict(os.environ, T3_SECRET=self.key), capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0)
        self.assertTrue(result.stdout == token_hash(self.key))
        self.assertFalse(result.stderr)
        self.assertIsNone(token_hash(""))
        self.assertIsNone(token_hash(" " * 48))
