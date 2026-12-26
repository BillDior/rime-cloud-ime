"""Loopback-only Realtime transcription bridge for BiBi's external PCM input."""
import argparse
import asyncio
import base64
import binascii
from contextlib import suppress
import io
import json
import logging
import re
import secrets
from pathlib import Path
import wave

from aiohttp import ClientSession, ClientTimeout, FormData, WSMsgType, web

RATE = 16000
MAX_BYTES = RATE * 2 * 45
MODEL = "Qwen3-ASR-1.7B"
EVENT = "conversation.item.input_audio_transcription."


def wav(pcm):
    # The b13721 Vulkan encoder stalled twice on 640 ms input. Its audio
    # windows are 8 s. Pad only a short last window, without delaying capture.
    tail = len(pcm) % (8 * RATE * 2)
    minimum = RATE * 2 * 8 // 10
    if 0 < tail < minimum:
        pcm = pcm + bytes(minimum - tail)
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as out:
        out.setparams((1, 2, RATE, 0, 'NONE', ''))
        out.writeframes(pcm)
    return buf.getvalue()


def clean(text):
    text = text.rsplit("<asr_text>", 1)[-1].strip()
    return re.sub(r"^language\s+(Chinese|English|Cantonese|unknown)\s*", "", text).strip()


def preview_suffix(sent, candidate):
    # A new pass may change spaces or capitalization around English words.
    # BiBi can only append until completed, so defer actual corrections.
    if candidate.startswith(sent):
        return candidate[len(sent):]
    # Wi-Fi and WiFi frequently alternate between preview and final.
    def ignorable(text, i):
        return text[i].isspace() or (
            text[i] in "-‐‑" and 0 < i < len(text) - 1
            and text[i-1].isascii() and text[i-1].isalpha()
            and text[i+1].isascii() and text[i+1].isalpha())
    prefix = "".join(ch for i, ch in enumerate(sent) if not ignorable(sent, i)).lower()
    pos = 0
    for index, ch in enumerate(candidate):
        if ignorable(candidate, index):
            continue
        if pos >= len(prefix) or ch.lower() != prefix[pos]:
            return ""
        pos += 1
        if pos == len(prefix):
            return candidate[index + 1:]
    return ""


FRAME = RATE * 2 // 50  # 20 ms mono PCM16


def segment_at(pcm):
    """Find a pause followed by speech. Keep the final pause with the recording."""
    if len(pcm) < 140 * FRAME:
        return 0
    samples = memoryview(pcm)[:300 * FRAME].cast("h")
    levels = []
    quiet = 0
    for i in range(len(samples) // (FRAME // 2)):
        frame = samples[i * (FRAME // 2):(i + 1) * (FRAME // 2)]
        peak = max(max(frame), -min(frame))
        levels.append(peak)
        if peak < 160:
            quiet += 1
        else:
            if quiet >= 20 and i - quiet >= 120:
                return (i - 5) * FRAME
            quiet = 0
    if len(levels) < 300:
        return 0
    # On this GPU long continuous inputs produced repeated phrases. Bound
    # the work and place the cut at the quietest 100 ms in the last 2 s.
    best = min(range(200, 296), key=lambda j: sum(levels[j:j + 5]))
    return (best + 2) * FRAME


def join_text(head, tail):
    if head and tail and head[-1].isascii() and tail[0].isascii():
        return head + " " + tail
    return head + tail


class Backend:
    def __init__(self, port, mode="chat", warmup=None):
        self.url = f"http://127.0.0.1:{port}"
        self.mode = mode
        self.warmup = warmup
        self.calls = 0
        self.lock = asyncio.Lock()

    async def startup(self, _):
        self.client = ClientSession(timeout=ClientTimeout(total=18), trust_env=False)
        if self.warmup:
            try:
                pcm = self.warmup.read_bytes()
                for data in (pcm[:RATE], pcm):
                    if not await self.decode(data):
                        raise RuntimeError("Warm-up returned no text")
            except BaseException:
                await self.client.close()
                raise

    async def cleanup(self, _):
        await self.client.close()

    async def decode(self, pcm):
        if not pcm or not any(pcm):
            return ""
        async with self.lock:
            self.calls += 1
            if self.mode == "audio":
                data = FormData()
                data.add_field('file', wav(pcm), filename="clip.wav", content_type="audio/wav")
                data.add_field("model", MODEL)
                data.add_field("temperature", "0")
                data.add_field("response_format", "json")
                async with self.client.post(self.url + "/v1/audio/transcriptions", data=data) as r:
                    r.raise_for_status()
                    return clean((await r.json())["text"])
            audio = {"type": "input_audio", "input_audio": {
                "format": "wav", "data": base64.b64encode(wav(pcm)).decode("ascii")}}
            req = {"model": MODEL, "messages": [{"role": "system", "content": ""},
                    {"role": "user", "content": [audio]}], "temperature": 0, "max_tokens": 384,
                   "cache_prompt": False, "stream": False}
            async with self.client.post(self.url + "/v1/chat/completions", json=req) as r:
                r.raise_for_status()
                return clean((await r.json())["choices"][0]["message"]["content"])


class Turn:
    def __init__(self, send, decode, interval):
        self.send, self.decode = send, decode
        self.item = secrets.token_hex(10)
        self.buf = bytearray()
        self.interval = 2 * round(interval * RATE)
        self.signal = asyncio.Event()
        self.committed = False
        self.final = False

    def append(self, encoded):
        if not isinstance(encoded, str) or self.committed:
            raise ValueError
        raw = base64.b64decode(encoded, validate=True)
        if not raw or len(raw) % 2 or len(raw) + len(self.buf) > MAX_BYTES:
            raise ValueError
        self.buf.extend(raw)
        self.signal.set()

    def commit(self):
        self.committed = True
        self.signal.set()

    async def produce(self):
        # One inference at a time. Drop superseded partial requests, never the tail.
        sent = ""
        decoded = 0
        text = ""
        offset = 0
        prefix = ""
        while True:
            await self.signal.wait()
            self.signal.clear()
            size = len(self.buf)
            if not self.committed:
                if size < decoded + self.interval:
                    continue
                # Pure digital silence adds no new preview. Always decode the
                # complete recording on commit, including the remaining tail.
                if not any(self.buf[decoded:]):
                    continue
            if size > decoded:
                # Only re-decode the current phrase. A cut is internal to
                # this turn and must never send a second completed event.
                audio = bytes(self.buf[offset:size])
                while (cut := segment_at(audio)):
                    prefix = join_text(prefix, await self.decode(audio[:cut]))
                    offset += cut
                    audio = audio[cut:]
                # A cut can leave only a fraction of the first syllable of the
                # next phrase. Restart the preview clock at that boundary.
                if offset and not self.committed and len(audio) < self.interval:
                    decoded = offset
                    continue
                text = join_text(prefix, await self.decode(audio))
                decoded = size
            if self.committed:
                if len(self.buf) != decoded:
                    continue
                await self.send({"type": "input_audio_buffer.committed",
                                 "item_id": self.item, "previous_item_id": None})
                await self.send({"type": EVENT + "completed", "item_id": self.item,
                                 "content_index": 0, "transcript": text})
                self.final = True
                return
            # BiBi appends deltas, then replaces the whole item on completed.
            # Never append a revised prefix twice. Avoid provisional terminal punctuation.
            candidate = text.rstrip("。！？，、：；….,!?;: ")
            # A short first window often guesses the unfinished final syllable.
            if size - offset < RATE * 2 * 8 // 10 and len(candidate) > len(prefix) + 1:
                candidate = candidate[:-1].rstrip()
            delta = preview_suffix(sent, candidate)
            if delta.strip():
                await self.send({"type": EVENT + "delta", "item_id": self.item,
                                 "content_index": 0, "delta": delta})
                sent = candidate


def create_app(backend, interval):
    app = web.Application(client_max_size=256 * 1024)
    app.on_startup.append(backend.startup)
    app.on_cleanup.append(backend.cleanup)
    busy = asyncio.Lock()

    async def health(request):
        try:
            async with backend.client.get(backend.url + "/health", timeout=2) as r:
                if r.status != 200:
                    raise RuntimeError
            return web.json_response({"status": "ok", "model": MODEL, "chunk": interval,
                                      "mode": backend.mode, "busy": busy.locked()})
        except Exception:
            return web.json_response({"status": "backend unavailable"}, status=503)

    async def realtime(request):
        if request.headers.get("Origin") or request.remote != "127.0.0.1":
            raise web.HTTPForbidden()
        if request.query.get("intent") != "transcription":
            raise web.HTTPBadRequest()
        if busy.locked():
            raise web.HTTPServiceUnavailable()
        async with busy:
            ws = web.WebSocketResponse(max_msg_size=256 * 1024, heartbeat=15, compress=False)
            await ws.prepare(request)
            turn = Turn(ws.send_json, backend.decode, interval)
            async def consume():
                ready = False
                while True:
                    msg = await ws.receive(timeout=15)
                    if msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.CLOSED):
                        return
                    if msg.type != WSMsgType.TEXT:
                        raise ValueError
                    obj = json.loads(msg.data)
                    kind = obj["type"]
                    if kind == "session.update" and not ready:
                        fmt = obj["session"]["audio"]["input"]["format"]
                        if fmt["type"] != "audio/pcm" or fmt["rate"] != RATE:
                            raise ValueError
                        await ws.send_json({"type": "session.updated", "session": {"type": "transcription"}})
                        ready = True
                    elif kind in ("input_audio_buffer.clear", "response.cancel", "session.close"):
                        return
                    elif ready and kind == "input_audio_buffer.append":
                        turn.append(obj["audio"])
                    elif ready and kind == "input_audio_buffer.commit":
                        turn.commit()
                    else:
                        raise ValueError
            tasks = [asyncio.create_task(consume()), asyncio.create_task(turn.produce())]
            try:
                done, _ = await asyncio.wait(tasks, timeout=75, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
                if not done:
                    raise TimeoutError
            except Exception as exc:
                # Never log audio, transcripts, request headers or upstream error bodies.
                code = "invalid_audio_or_event" if isinstance(exc, (ValueError, KeyError, TypeError, binascii.Error)) else "engine_unavailable"
                with suppress(Exception):
                    await ws.send_json({"type": "error", "error": {"message": code}})
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                await ws.close()
            return ws

    app.router.add_get("/health", health)
    app.router.add_get("/v1/realtime", realtime)
    return app


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8781)
    p.add_argument("--backend-port", type=int, default=18782)
    p.add_argument("--chunk", type=float, choices=[0.48, 0.64, 0.8, 2.0], default=0.48)
    p.add_argument("--mode", choices=["audio", "chat"], default="chat")
    p.add_argument("--warmup", type=Path)
    args = p.parse_args()
    logging.disable(logging.CRITICAL)
    web.run_app(create_app(Backend(args.backend_port, args.mode, args.warmup), args.chunk),
                host="127.0.0.1", port=args.port, access_log=None, print=None)
