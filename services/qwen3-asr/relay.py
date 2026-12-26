"""Private Windows WebSocket ingress via a dedicated reverse SSH socket."""
import asyncio
from contextlib import suppress
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

from aiohttp import ClientSession, ClientTimeout, TraceConfig, web
from bridge import Backend, create_app
from voice_keys import KEY, LABEL, helper_path, read_windows_key

DEFAULT_SOCKET = "/run/rime-voice/upstream.sock"
PORT = 18783


def token_hash(key):
    if not KEY.fullmatch(key):
        return None
    return hashlib.sha256(key.encode("ascii")).digest()


class Gate:
    def __init__(self):
        self.mobile = None
        self.probe = None
        self.expires = 0

    def accepts(self, value):
        if not value.startswith("Bearer "):
            return False
        digest = token_hash(value[7:])
        if digest is None:
            return False
        return bool((self.mobile and hmac.compare_digest(self.mobile, digest)) or
                    (self.probe and time.monotonic() < self.expires and
                     hmac.compare_digest(self.probe, digest)))

    @web.middleware
    async def check(self, request, handler):
        if request.path != "/v1/realtime" or request.method != "GET":
            raise web.HTTPNotFound()
        auth = request.headers.getall("Authorization", [])
        if len(auth) != 1 or not self.accepts(auth[0]):
            raise web.HTTPUnauthorized()
        return await handler(request)


def load_verifier():
    helper = helper_path()
    if not helper:
        key = read_windows_key()
        if key is None:
            return None
        digest = token_hash(key)
        if not digest:
            raise ValueError("Invalid voice key")
        return digest
    # The vault child supplies only a fixed-size digest over an anonymous pipe.
    def vault(*args):
        return subprocess.run([str(helper), *args], capture_output=True, timeout=15,
                              creationflags=subprocess.CREATE_NO_WINDOW)
    result = vault("has", LABEL)
    if result.returncode == 1:
        return None
    result.check_returncode()
    result = vault("with", LABEL, "--", sys.executable, "-B", str(Path(__file__).resolve()), "digest")
    if result.returncode or len(result.stdout) != 32:
        raise ValueError("Invalid voice key")
    return result.stdout


def boot_verifier(path):
    # S4U cannot unlock the interactive user's credential store. The boot
    # runtime needs only a verifier, never the original random API key.
    value = path.read_bytes()
    if len(value) != 32:
        raise ValueError("Invalid boot verifier")
    return value


def provision_boot(path):
    digest = load_verifier()
    if not digest:
        path.unlink(missing_ok=True)
        return
    tmp = path.with_suffix(".new")
    tmp.write_bytes(digest)
    tmp.replace(path)


def ssh_args(config):
    ssh = Path(os.environ["WINDIR"]) / "System32/OpenSSH/ssh.exe"
    return [str(ssh), "-F", "NUL", "-T", "-i", config["identity"], "-o", "BatchMode=yes",
            "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "UserKnownHostsFile=" + config["known_hosts"], "-o", "HostKeyAlgorithms=ssh-ed25519",
            "-o", "ConnectTimeout=12", "-o", "ServerAliveInterval=20", "-o", "ServerAliveCountMax=3",
            "-o", "ExitOnForwardFailure=yes"]


def remote_forward(config):
    path = config.get("socket", DEFAULT_SOCKET)
    if not re.fullmatch(r"/[A-Za-z0-9._/-]+/upstream\.sock", path) or ".." in path.split("/"):
        raise ValueError("Expected an absolute Unix socket path ending in /upstream.sock")
    return f"{path}:127.0.0.1:{PORT}"


async def watch_ssh(config, state):
    base = ssh_args(config)
    destination = "rime-voice@" + config["host"]
    forward = remote_forward(config)
    proc = None
    delay = 2
    try:
        while True:
            for args in ([destination, "clear-stale"],
                         ["-N", "-R", forward, destination]):
                started = time.monotonic()
                proc = await asyncio.create_subprocess_exec(
                    *base, *args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
                if args[0] == "-N":
                    state["ssh_pid"] = proc.pid
                code = await proc.wait()
                state["ssh_pid"] = None
                if time.monotonic() - started > 60:
                    delay = 2
                if code:
                    break
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)
    finally:
        if proc and proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.terminate()
            await proc.wait()


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


async def probe(config, gate, folder):
    """Authorize an in-memory test key briefly, then verify revocation."""
    from bench import replay, summary
    key = secrets.token_urlsafe(32)
    headers = {"Authorization": "Bearer " + key}
    url = "https://" + config["name"] + "/rime-voice/v1/realtime?intent=transcription"
    result = {"phase": "connecting"}
    dest = folder / "probe.json"
    save(dest, result)
    async def reject_redirect(*args):
        raise RuntimeError("Relay must not redirect")
    trace = TraceConfig()
    trace.on_request_redirect.append(reject_redirect)
    async with ClientSession(timeout=ClientTimeout(total=9), trust_env=False, trace_configs=[trace]) as client:
        async def status(h):
            async with client.get(url, headers={**h, "Upgrade":"websocket", "Connection":"Upgrade"},
                                  allow_redirects=False) as resp:
                return resp.status
        try:
            # Wait for the remote socket. Never send a valid key on a redirect.
            for _ in range(25):
                try:
                    bad = await status({"Authorization": "Bearer " + secrets.token_urlsafe(32)})
                    if bad == 401:
                        break
                    result["http"] = bad
                except Exception as exc:
                    result["transport"] = type(exc).__name__
                await asyncio.sleep(2)
            else:
                raise RuntimeError("route unavailable")
            result.update(no_key=await status({}), wrong_key=bad, phase="testing", rows=[])
            if result["no_key"] != 401:
                raise RuntimeError("missing credentials accepted")
            gate.expires = time.monotonic() + 140
            gate.probe = token_hash(key)
            save(dest, result)
            for i in (0, 0, 1, 2):
                row = await replay(client, url, i, headers=headers)
                result["rows"].append(row)
                save(dest, result)
                await asyncio.sleep(.5)
            result["warm"] = summary(result["rows"][1:])
            result["phase"] = "passed" if all(
                row["terms"] and row["deltas"] for row in result["rows"]
            ) else "failed"
        except Exception as exc:
            result.update(phase="failed", error=type(exc).__name__, status=getattr(exc,"status",None))
        finally:
            gate.probe = None
            with suppress(Exception):
                result["revoked"] = await status(headers)
            save(dest, result)


async def serve(folder, boot=False):
    config = json.loads((folder / "config.json").read_text(encoding="utf-8-sig"))
    gate = Gate()
    app = create_app(Backend(18782), .48)
    app.middlewares.insert(0, gate.check)
    runner = web.AppRunner(app, access_log=None, shutdown_timeout=3)
    await runner.setup()
    state = {"pid": os.getpid(), "key": "checking", "ssh_pid": None, "boot": boot}
    jobs = []
    try:
        await web.TCPSite(runner, "127.0.0.1", PORT).start()
        # Bind the authenticated listener before allowing any tunnel traffic.
        tunnel = asyncio.create_task(watch_ssh(config, state))
        jobs.append(tunnel)
        verification = None
        next_load = 0
        while not (folder / "stop").exists():
            if tunnel.done():
                tunnel.result()
                raise RuntimeError("Tunnel stopped")
            if time.monotonic() >= next_load or (folder / "refresh").exists():
                (folder / "refresh").unlink(missing_ok=True)
                try:
                    if boot:
                        gate.mobile = boot_verifier(folder.parent / "boot" / "mobile.sha256")
                    else:
                        gate.mobile = await asyncio.to_thread(load_verifier)
                    state["key"] = "ready" if gate.mobile else "not_enrolled"
                except Exception:
                    gate.mobile = None
                    state["key"] = "invalid_or_unavailable"
                next_load = time.monotonic() + 60
            if (folder / "verify").exists() and (not verification or verification.done()):
                (folder / "verify").unlink(missing_ok=True)
                verification = asyncio.create_task(probe(config, gate, folder))
                jobs = [tunnel, verification]
            save(folder / "state.json", dict(state, updated=time.time()))
            await asyncio.sleep(2)
    finally:
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        await runner.cleanup()
        (folder / "state.json").unlink(missing_ok=True)
        (folder / "stop").unlink(missing_ok=True)


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    if sys.argv[1] == "boot-verifier":
        provision_boot(Path(sys.argv[2]))
    elif sys.argv[1] == "digest":
        if sys.stdout.isatty():
            raise SystemExit(2)
        digest = token_hash(os.environ.pop("T3_SECRET", ""))
        if not digest:
            raise SystemExit(3)
        sys.stdout.buffer.write(digest)
    else:
        asyncio.run(serve(Path(sys.argv[1]).resolve(), "--boot" in sys.argv[2:]))
