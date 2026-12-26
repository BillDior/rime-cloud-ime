"""Protocol tests use in-memory generated frames, never the microphone."""
import asyncio
import base64
import unittest
import aiohttp
from aiohttp import web

from bench import UPDATE
from bridge import create_app, EVENT, clean, MAX_BYTES, Turn, preview_suffix, wav, FRAME, segment_at


class Fake:
    async def startup(self, _):
        self.seen = []

    async def cleanup(self, _):
        pass

    async def decode(self, pcm):
        self.seen.append(len(pcm))
        return ["打开", "打开 Git", "打开 GitHub。"][min(len(self.seen) - 1, 2)]


class TestBridge(unittest.IsolatedAsyncioTestCase):
    def test_english_spacing_and_corrections(self):
        self.assertEqual(preview_suffix("请在 Android", "请在android上打开"), "上打开")
        self.assertEqual(preview_suffix("打 开", "打开 GitHub"), " GitHub")
        self.assertEqual(preview_suffix("WiFi设置", "Wi-Fi 设置。明天"), "。明天")
        self.assertEqual(preview_suffix("10-2", "1024"), "")
        self.assertEqual(preview_suffix("打开", "打"), "")
        self.assertEqual(preview_suffix("打开", "打卡完成"), "")

    def test_pad_short_encoder_window_only(self):
        import io
        import wave
        for ms, expected in [(100,800), (480,800), (640,800), (800,800),
                             (3685,3685), (8000,8000), (8640,8800)]:
            raw = b"\x01\x02" * (ms * 16)
            with wave.open(io.BytesIO(wav(raw)), "rb") as fp:
                self.assertEqual(fp.getnframes(), expected * 16)
                self.assertEqual(fp.readframes(fp.getnframes()), raw.ljust(expected * 32, b"\0"))

    async def asyncSetUp(self):
        self.back = Fake()
        self.runner = web.AppRunner(create_app(self.back, 0.48))
        await self.runner.setup()
        await web.TCPSite(self.runner, "127.0.0.1", 0).start()
        self.url = f"http://127.0.0.1:{self.runner.addresses[0][1]}/v1/realtime?intent=transcription"
        self.client = aiohttp.ClientSession()

    async def asyncTearDown(self):
        await self.client.close()
        await self.runner.cleanup()

    async def connect(self):
        sock = await self.client.ws_connect(self.url)
        await sock.send_json(UPDATE)
        self.assertEqual((await sock.receive_json(timeout=1))["type"], "session.updated")
        return sock

    async def audio(self, sock, size=15360):
        await sock.send_json({"type": "input_audio_buffer.append",
                              "audio": base64.b64encode(b"\x01" * size).decode()})

    async def test_previews_and_final_tail(self):
        ws = await self.connect()
        for part in ("打", "开 Git"):
            await self.audio(ws)
            event = await ws.receive_json(timeout=1)
            self.assertEqual((event["type"],event["delta"]), (EVENT + "delta", part))
        await self.audio(ws, 200)
        for _ in range(2):
            await ws.send_json({"type":"input_audio_buffer.commit"})
        events = [m.json() async for m in ws if m.type == aiohttp.WSMsgType.TEXT]
        self.assertEqual([m["type"] for m in events], ["input_audio_buffer.committed", EVENT+"completed"])
        self.assertEqual(events[-1]["transcript"], "打开 GitHub。")
        self.assertEqual(len({x['item_id'] for x in events}),1)
        self.assertEqual(self.back.seen, [15360,30720,30920])

    async def test_cancel_then_short_utterance(self):
        ws = await self.connect()
        await self.audio(ws, 3200)
        await ws.send_json({"type":"input_audio_buffer.clear"})
        self.assertEqual([m async for m in ws], [])
        await asyncio.sleep(0.05)
        ws = await self.connect()
        await self.audio(ws, 6400)
        await ws.send_json({"type":"input_audio_buffer.commit"})
        events = [m.json() async for m in ws]
        self.assertEqual(self.back.seen,[6400])
        self.assertEqual(events[-1]['transcript'],"打开")

    async def test_malformed_and_untrusted(self):
        with self.assertRaises(aiohttp.WSServerHandshakeError):
            await self.client.ws_connect(self.url,origin="https://example.org")
        ws = await self.connect()
        await ws.send_json({"type":"input_audio_buffer.append","audio":"?"})
        self.assertEqual((await ws.receive_json(timeout=1))["type"],"error")
        await ws.close()
        self.assertFalse(self.back.seen)

    async def test_revised_prefix(self):
        self.assertEqual(clean("language Chinese<asr_text>这是中文。"),"这是中文。")
        out = []
        async def send(obj):
            out.append(obj)
        async def decode(pcm):
            return "天气" if len(pcm) == 25600 else "天启"
        turn = Turn(send,decode,0.48)
        job=asyncio.create_task(turn.produce())
        for _ in range(2):
            turn.append(base64.b64encode(b"\x01" * 25600).decode())
            await asyncio.sleep(.01)
        turn.commit()
        await asyncio.wait_for(job,1)
        self.assertEqual([e.get("delta") for e in out if "delta" in e],["天气"])
        self.assertEqual(out[-1]["transcript"],"天启")
        with self.assertRaises(ValueError):
            Turn(send,decode,0.48).append(base64.b64encode(bytes(MAX_BYTES+2)).decode())

    async def test_silent_interval_waits_for_commit(self):
        ws = await self.connect()
        await self.audio(ws)
        await ws.receive_json(timeout=1)
        await ws.send_json({"type": "input_audio_buffer.append",
                            "audio": base64.b64encode(bytes(15360)).decode()})
        await asyncio.sleep(0.05)
        self.assertEqual(self.back.seen, [15360])
        await ws.send_json({"type": "input_audio_buffer.commit"})
        self.assertEqual([m.json()["type"] async for m in ws],
                         ["input_audio_buffer.committed", EVENT + "completed"])
        self.assertEqual(self.back.seen, [15360,30720])

    async def test_internal_pause_is_not_a_commit(self):
        sound = b"\x01" * (FRAME * 150)
        silence = bytes(FRAME * 25)
        self.assertEqual(segment_at(sound + silence), 0)
        self.assertEqual(segment_at(sound * 2) % FRAME, 0)
        self.assertGreater(segment_at(sound * 2), 0)
        raw = sound + silence + sound
        parts, events = [], []
        async def decode(pcm):
            parts.append(pcm)
            return "第一句。" if len(parts) == 1 else "第二句。"
        async def send(event):
            events.append(event)
        turn = Turn(send, decode, .48)
        turn.append(base64.b64encode(raw).decode())
        turn.commit()
        await turn.produce()
        self.assertEqual(b"".join(parts), raw)
        self.assertEqual(len(parts), 2)
        self.assertEqual([e["type"] for e in events], ["input_audio_buffer.committed", EVENT+"completed"])
        self.assertEqual(events[-1]["transcript"], "第一句。第二句。")

    async def test_short_audio_after_pause_waits_until_release(self):
        raw = b"\x01" * (FRAME * 150) + bytes(FRAME * 25) + b"\x01" * (FRAME * 6)
        parts, events = [], []
        first = asyncio.Event()
        async def decode(pcm):
            parts.append(pcm)
            first.set()
            return "第一句。" if len(parts) == 1 else "好。"
        async def send(event):
            events.append(event)
        turn = Turn(send, decode, .48)
        turn.append(base64.b64encode(raw).decode())
        job = asyncio.create_task(turn.produce())
        await asyncio.wait_for(first.wait(), 1)
        self.assertEqual(len(parts), 1)
        self.assertFalse(events)
        turn.commit()
        await asyncio.wait_for(job, 1)
        self.assertEqual(b"".join(parts), raw)
        self.assertEqual(events[-1]["transcript"], "第一句。好。")


if __name__ == "__main__":
    unittest.main()
