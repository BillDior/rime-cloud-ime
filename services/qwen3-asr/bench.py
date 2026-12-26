"""Replay only the packaged synthetic clips using the same 20 ms frames as Trime."""
import argparse
import asyncio
import base64
import json
from pathlib import Path
import statistics
import time
import wave

from aiohttp import ClientSession, ClientWSTimeout, WSMsgType
from bridge import Backend, EVENT, MODEL, RATE, create_app
from aiohttp import web

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "clients/trime-bibi/samples"
TERMS = (("android", "wifi"), ("teams",), ("github",))
TECH = (("chromium",), ("pdfium",), ("adb",), ("github",))
UPDATE = {"type": "session.update", "session": {"type": "transcription", "audio": {"input": {
    "format": {"type": "audio/pcm", "rate": RATE}, "transcription": {"model": MODEL},
    "turn_detection": {"type": "server_vad", "threshold": 0.5, "silence_duration_ms": 500}}}}}
CLOCK = time.perf_counter


async def replay(client, url, index, pcm=None, terms=TERMS, headers=None):
    if pcm is None:
        pcm = (SAMPLES / f"sample-{index}.pcm").read_bytes()
    start = CLOCK()
    async with client.ws_connect(url, headers=headers, timeout=ClientWSTimeout(ws_close=10)) as ws:
        await ws.send_json(UPDATE)
        assert (await asyncio.wait_for(ws.receive_json(), 6))["type"] == "session.updated"
        ready = CLOCK()
        partials = []
        finals = []
        async def receive():
            async for msg in ws:
                when = CLOCK()
                if msg.type != WSMsgType.TEXT:
                    raise ValueError("connection interrupted")
                evt = msg.json()
                if evt["type"] == "error":
                    raise ValueError(evt['error']['message'])
                if evt["type"] == EVENT + "delta":
                    partials.append((when, evt["delta"]))
                if evt["type"] == EVENT + "completed":
                    finals.append((when, evt["transcript"]))
        reader = asyncio.create_task(receive())
        for i in range(0, len(pcm), 640):
            data = pcm[i:i+640]
            due = ready + (i+len(data))/(2*RATE)
            await asyncio.sleep(max(0, due-CLOCK()))
            await ws.send_json({"type":"input_audio_buffer.append", "audio":base64.b64encode(data).decode()})
        end = CLOCK()
        await ws.send_json({"type":"input_audio_buffer.commit"})
        await asyncio.wait_for(reader, timeout=12)
        if len(finals) != 1:
            raise RuntimeError(f"Expected one final, got {len(finals)}")
        finished, text = finals[0]
        preview = "".join(d for _, d in partials)
        norm = "".join(c.lower() for c in text if c.isalnum())
        return dict(sample=index, setup_ms=round((ready-start)*1000), first_ms=round((partials[0][0]-ready)*1000)
                    if partials else None, final_ms=round((finished-end)*1000), deltas=len(partials),
                    partial=preview, text=text, terms=all(t in norm for t in terms[index]),
                    corrected=not text.startswith(preview))


def summary(rows):
    def median(key):
        data=[r[key] for r in rows if r[key] is not None]
        return statistics.median(data) if data else None
    return dict(n=len(rows), first_ms=median("first_ms"), final_ms=median("final_ms"),
                max_final_ms=max(r["final_ms"] for r in rows), terms=sum(r["terms"] for r in rows),
                no_preview=sum(r["first_ms"] is None for r in rows))


async def main(args):
    results = []
    for size in args.chunks if not args.live else [None]:
        runner = None
        if size is None:
            port = 8781
        else:
            app = create_app(Backend(18782, args.mode),size)
            runner = web.AppRunner(app, access_log=None)
            await runner.setup()
            site = web.TCPSite(runner,"127.0.0.1",0)
            await site.start()
            port = runner.addresses[0][1]
        url = f"http://127.0.0.1:{port}/v1/realtime?intent=transcription"
        try:
            async with ClientSession(trust_env=False) as client:
                for repeat in range(args.rounds):
                    group = []
                    for i in (range(4) if args.tech else (0,0,1,2)):
                        if group: await asyncio.sleep(0.5)
                        if args.tech:
                            with wave.open(str(args.tech / f"tech-{i}.wav"), "rb") as clip:
                                if clip.getparams()[:3] != (1, 2, RATE):
                                    raise ValueError("Expected mono 16 kHz PCM16")
                                pcm = clip.readframes(clip.getnframes())
                            data = await replay(client, url, i, pcm, TECH)
                        else:
                            data = await replay(client, url, i)
                        group.append(data)
                        results.append(dict(chunk=size, round=repeat+1, position=len(group), **data))
                        print(size,repeat+1,i,data["first_ms"],data["final_ms"],data["text"],flush=True)
                        if args.out:
                            args.out.write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf-8")
                    print("warm",size,summary(group[1:]),flush=True)
        finally:
            if runner is not None: await runner.cleanup()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--rounds",type=int,default=1)
    p.add_argument("--mode",choices=["chat","audio"],default="chat")
    p.add_argument("--out",type=Path)
    p.add_argument("--tech",type=Path,help="Directory of the four synthetic tech-*.wav files")
    p.add_argument("--live",action="store_true")
    p.add_argument("--chunks",type=float,nargs="+",default=[2,0.8,0.64,0.48])
    asyncio.run(main(p.parse_args()))
