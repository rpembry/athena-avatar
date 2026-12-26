"""Standalone local avatar. Only the browser assets and turn socket are served."""

import os

for k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"
os.umask(0o077)
import argparse
import asyncio
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from aiohttp import WSMsgType, web
import struct
import wave
import secrets
from deployment import setting, workdir
from renderer import Renderer
from puppeteer import HOP, Speech, Performance

from voice import MODEL, ROLES, VOICE, Voice, VoiceError

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "static"
LEDGER = ROOT / "data" / "usage.jsonl"
FILES = {
    "/" + p.relative_to(ASSETS).as_posix(): p
    for p in ASSETS.rglob("*")
    if p.is_file()
    and p.suffix in (".html", ".css", ".js", ".png", ".jpg", ".svg", ".bin")
}
FILES["/"] = ASSETS / "index.html"
SERVICE = web.AppKey("service", dict)
TIMEOUT = 12


def total():
    """Usage only. A missing receipt must never display as a zero charge."""
    cost = 0.0
    pending = set()
    seen = set()
    completed_turns = set()
    gaps = 0
    if LEDGER.exists():
        for line in LEDGER.read_text(encoding="utf-8").splitlines():
            try:
                ev = json.loads(line)
                key = ev["request_id"]
                if ev["event"] == "response.requested":
                    pending.add(key)
                elif ev["event"] in ("response.done", "response.missing"):
                    pending.discard(key)
                    if key in seen:
                        continue
                    seen.add(key)
                    completed_turns.add(ev.get("turn_id") or key)
                    if ev.get("usd") is None:
                        gaps += 1
                    else:
                        cost += ev["usd"]
            except (KeyError, ValueError, TypeError):
                gaps += 1
    return dict(
        usd=round(cost, 7), turns=len(completed_turns), pending=len(pending), gaps=gaps
    )


import home, library, profiles, atelier, direction, commands, ears


class Session(direction.Director):
    def __init__(self, ws, service):
        self.setup()
        self.ws = ws
        self.service = service
        self.voice = Voice(self.emit, LEDGER)
        self.task = None
        self.turn = 0
        self.aborted = False
        self.closing = False

    async def send(self, event_type, **fields):
        if not self.closing and not self.ws.closed:
            try:
                await self.ws.send_json(dict(type=event_type, turn=self.turn, **fields))
            except ConnectionError:
                self.closing = True

    async def emit(self, kind, value):
        if kind == "usage":
            await self.send(
                "usage",
                usd=value["usd"],
                status=value["status"],
                duration=self.samples / 24000,
                totals=total(),
            )
        elif kind == "notice":
            await self.send(kind, text=value)
        elif not self.aborted:
            if kind == "audio":
                self.samples += len(value) // 2
                self.pending.put_nowait(value)
            elif kind == "transcript":
                self.script = value
                await self.send(kind, text=value)

    async def direct(self, role, seed):
        """Keep acoustic inference independent of GPU frame delivery."""
        actor = Performance(
            profiles.speech_for(self.service["speech"], self.profile), role, seed
        )
        loop = asyncio.get_running_loop()
        buf = bytearray()
        done = False
        while not self.aborted:
            # Accurate lead and trailing speech context. Use a shorter first
            # phrase so the first response starts promptly.
            n = 15 if not actor.count else 30
            required = (actor.count + n + 7) * HOP * 2
            while len(buf) < required and not done:
                part = await self.pending.get()
                if part is None:
                    done = True
                else:
                    buf.extend(part)
            total = (len(buf) + 2 * HOP - 1) // (2 * HOP)
            n = min(n, total - actor.count)
            if n <= 0:
                break
            first = actor.count
            final = done and first + n == total
            rows = await loop.run_in_executor(
                self.service["acoustic"],
                actor.controls,
                bytes(buf),
                n,
                final,
                self.script,
            )
            if self.aborted:
                return
            for k, row in enumerate(rows):
                off = (first + k) * 2 * HOP
                await self.directed.put((row, bytes(buf[off : off + 2 * HOP])))
            if final:
                break
        await self.directed.put(None)

    async def animate(self):
        import numpy as np

        loop = asyncio.get_running_loop()
        prior = None
        count = 0
        done = False
        while not self.aborted and not done:
            frames = []
            while len(frames) < 4:
                item = await self.directed.get()
                if item is None:
                    done = True
                    break
                frames.append(item)
            if not frames:
                return
            rows = np.stack([f[0] for f in frames])
            images, prior = await loop.run_in_executor(
                self.service["pool"], self.renderer.group, rows, prior
            )
            for (_, pcm), image in zip(frames, images, strict=True):
                if self.aborted or self.ws.closed or self.closing:
                    return
                await self.ws.send_bytes(
                    struct.pack("<IIHH", self.turn, count, 0, len(pcm) // 2)
                    + pcm
                    + image
                )
                count += 1

    async def produce(self, mode, value, role):
        if mode == "sample":
            audio = self.service["sample"]
            self.samples = len(audio) // 2
            await self.send(
                "transcript",
                text="Hello. Choose a role to get started.",
            )
            self.pending.put_nowait(audio)
        elif self.spoken_control:
            await self.voice.turn(
                "text",
                self.spoken_control,
                role,
                context={"director": {"reply": self.spoken_control, "handled": True}},
            )
        else:
            await self.conversation(mode, value, role)
        self.pending.put_nowait(None)

    async def studio_input(self, mode, value):
        # Only the submitted user turn reaches the local approval parser. Model
        # tool calls, history, filenames and assistant speech have no such route.
        self.local_transcript = None
        self.spoken_control = None
        if mode not in ("text", "audio"):
            return False
        text = value
        if mode == "audio":
            try:
                self.local_transcript = text = await asyncio.to_thread(
                    ears.transcribe, value
                )
            except Exception:
                await self.send(
                    "control",
                    action="info",
                    note="Local recognition is unavailable. Please type the request.",
                )
                return True
        if self.aborted:
            return True
        if mode == "audio" and not text:
            await self.send(
                "control",
                action="info",
                note="I couldn't hear that clearly. Please try again.",
            )
            return True
        settings = home.settings(profiles.character_for(self.profile))
        command = commands.control(text, self.proposal, settings["changes"])
        if not command:
            return False
        await self.send("control", **command)
        # Only the generic confirmation script enters the normal voice channel.
        # Local-only corrections and all authorizations remain in the studio.
        if mode == "audio" and command["action"] == "draft":
            self.spoken_control = (
                "I have your "
                + command["kind"]
                + " draft ready. Review it before approving a paid image, or tell me what to change."
            )
            return False
        return True

    async def run(self, mode, value, role):
        self.samples = 0
        self.script = ""
        self.pending = asyncio.Queue()
        self.directed = asyncio.Queue(maxsize=35)
        try:
            if self.aborted:
                return
            if await self.studio_input(mode, value):
                return
            self.renderer = self.service["animator"]
            if self.profile != "avatar":
                if self.service.get("alt_id") != self.profile:
                    fitted = await asyncio.get_running_loop().run_in_executor(
                        self.service["pool"],
                        Renderer,
                        profiles.data_dir(self.profile),
                        self.service["models"],
                    )
                    self.service["alt_id"] = self.profile
                    self.service["alternate"] = fitted
                self.renderer = self.service["alternate"]
            async with asyncio.TaskGroup() as g:
                self.workers = [
                    g.create_task(self.produce(mode, value, role)),
                    g.create_task(
                        self.direct(
                            role, 103 if mode == "sample" else secrets.randbits(32)
                        )
                    ),
                    g.create_task(self.animate()),
                ]
        except ExceptionGroup as eg:
            exc = eg.exceptions[0]
            message = (
                str(exc)
                if isinstance(exc, VoiceError)
                else "Facial animation stopped. Try a new chat."
            )
            logging.warning("Turn failed (%s)", type(exc).__name__)
            await self.send("error", text=message)
        except Exception:
            await self.send(
                "error", text="Unable to load this portrait. Choose Avatar or retry."
            )
        finally:
            self.renderer = None
            self.service["active"] = None
            self.workers = []
            await self.send("end", cancelled=self.aborted)

    async def stop(self, played):
        self.aborted = True
        for ack in list(self.acks.values()):
            if not ack.done():
                ack.set_result(False)
        if self.task and not self.task.done() and not self.voice.busy:
            self.task.cancel()
        try:
            if not getattr(self, "demo", False):
                await self.voice.cancel(played)
        except RuntimeError:
            await self.send(
                "notice",
                text="Voice connection closed. The next reply starts a new conversation.",
            )
        for job in getattr(self, "workers", [])[1:]:
            job.cancel()
        if self.task and not self.task.done():
            try:
                await asyncio.wait_for(self.task, TIMEOUT)
            except asyncio.TimeoutError:
                await self.voice.close()
            except asyncio.CancelledError:
                if self.service["active"] is self:
                    self.service["active"] = None
        if not getattr(self, "demo", False):
            self.record_interruption(played)
        self.task = None

    async def message(self, msg):
        kind = msg.get("type")
        if kind == "look_ack":
            f = self.acks.get(str(msg.get("request")))
            if f is not None and not f.done():
                f.set_result(msg.get("ok") is True)
            return
        if kind == "selection":
            self.selected = str(msg.get("id", ""))[:36]
            return
        if kind in ("stop", "reset"):
            if kind == "stop" and msg.get("turn") != self.turn:
                return
            await self.stop(int(msg.get("ms", 0)))
            if kind == "reset":
                await self.voice.close()
                self.voice = Voice(self.emit, LEDGER)
                self.history = []
            await self.send("reset" if kind == "reset" else "stopped", totals=total())
            return
        if self.task and not self.task.done():
            incoming = msg.get("turn")
            if type(incoming) is int and incoming > self.turn:
                await self.ws.send_json(
                    dict(
                        type="error",
                        turn=incoming,
                        text="The last turn is still finishing. Please try again.",
                    )
                )
                await self.ws.send_json(dict(type="end", turn=incoming, cancelled=True))
            return
        role = msg.get("role")
        turn = msg.get("turn")
        if role not in ROLES or type(turn) != int or not self.turn < turn < 2**32:
            raise ValueError("Invalid turn")
        self.turn = turn
        if self.service["active"] is not None:
            await self.send(
                "error", text="Another reply is playing. Please try again in a moment."
            )
            await self.send("end", cancelled=True)
            return
        self.profile = str(msg.get("profile", "avatar"))
        profiles.data_dir(self.profile)
        self.selected = str(msg.get("photo", ""))[:36]
        if self.selected:
            library.get(self.selected)
        self.proposal = msg.get("proposal")
        self.appearance = msg.get("appearance", {})
        if not isinstance(self.appearance, dict):
            raise ValueError()
        self.fresh = msg.get("new") is True
        self.autofile = msg.get("autofile") is True
        self.displayed = msg.get("displayed") is True
        self.fit_state = (
            msg.get("fit")
            if msg.get("fit") in ("preparing", "fitting", "waiting", "ready", "error")
            else None
        )
        if kind == "event" and self.fresh and self.selected:
            value = None
        elif kind == "sample":
            value = None
        elif kind == "audio":
            import base64

            value = base64.b64decode(msg["pcm"], validate=True)
            if len(value) < 4800 or len(value) % 2:
                await self.send(
                    "error", text="That recording was too short. Please try again."
                )
                await self.send("end", cancelled=True)
                return
        elif kind == "text":
            value = msg["text"]
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Empty text")
        else:
            raise ValueError("Unknown event")
        self.aborted = False
        self.voice.prepare_turn()
        self.demo = kind == "sample"
        self.service["active"] = self
        self.task = asyncio.create_task(self.run(kind, value, role))

    async def finish(self):
        self.closing = True
        if self.task and not self.task.done():
            await self.stop(0)
        await self.voice.close()


async def serve(request):
    service = request.app[SERVICE]
    if request.headers.get("Host") != service["host"]:
        raise web.HTTPForbidden()
    route = request.path
    if route == "/live":
        if request.headers.get("Origin") != "http://" + service["host"]:
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(
            heartbeat=24, compress=False, max_msg_size=16 * 1024 * 1024
        )
        await ws.prepare(request)
        session = Session(ws, service)
        service["sessions"].add(session)
        try:
            await session.send("ready", model=MODEL, voice=VOICE, totals=total())
            async for incoming in ws:
                if incoming.type == WSMsgType.TEXT:
                    try:
                        data = incoming.json()
                        if not isinstance(data, dict):
                            raise ValueError()
                        await session.message(data)
                    except (TypeError, KeyError, ValueError, OverflowError):
                        await session.send(
                            "error",
                            text="Could not read the message. Please try again.",
                        )
                        await session.send("end", cancelled=True)
        finally:
            await session.finish()
            service["sessions"].discard(session)
        return ws
    if route.startswith("/portrait-origin/"):
        return web.json_response(
            {
                "generated": await asyncio.to_thread(
                    atelier.generated_appearance, route.split("/")[-1]
                )
            }
        )
    if route == "/health":
        return web.json_response(
            dict(
                app="avatar",
                model=MODEL,
                ready=True,
                rendering=service["active"] is not None,
            )
        )
    if route not in FILES:
        raise web.HTTPNotFound()
    return web.FileResponse(
        FILES[route],
        headers={
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            + "connect-src 'self' ws://"
            + service["host"]
            + "; worker-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
            "Cache-Control": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
            "Referrer-Policy": "no-referrer",
        },
    )


async def shutdown(app):
    service = app[SERVICE]
    await asyncio.gather(
        *(s.ws.close(code=1001) for s in list(service["sessions"])),
        return_exceptions=True,
    )
    service["acoustic"].shutdown(wait=True, cancel_futures=True)
    service["speech"].phone_worker.shutdown(wait=True, cancel_futures=True)
    service["pool"].shutdown(wait=True, cancel_futures=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=setting("port", 8766))
    port = parser.parse_args().port
    data = ROOT / "data"
    models = workdir() / "models" / "ditto_onnx"
    required = [data / name for name in (
        "sample.wav", "bind.npz", "phone.onnx", "identity.npz", "field.npy",
        "normalization.npy", "matte.onnx", "vocab.json")]
    required.extend(models / (name + ".onnx") for name in (
        "decoder", "warp_network", "hubert", "lmdm_v0.4_hubert"))
    required.extend(ASSETS / name for name in (
        "back.jpg", "everyday.png", "strategist.png", "pilot.png", "cartographer.png",
        "neck.png", "necklace.png", "hats.png", "window.png", "space.png", "library.png"))
    required.extend(ASSETS / "gestures" / f"{i}.bin" for i in range(6))
    if not all(path.is_file() for path in required):
        raise SystemExit("Neural assets are missing. Read ASSETS.md or run preview.py.")
    speech = Speech(data, models)
    pool = ThreadPoolExecutor(max_workers=1)
    model = pool.submit(Renderer, data, models).result()
    with wave.open(str(data / "sample.wav"), "rb") as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (24000, 1, 2)
        sample = w.readframes(w.getnframes())
    host = f"127.0.0.1:{port}"

    @web.middleware
    async def private(request, handler):
        if request.host != host or (
            request.method not in ("GET", "HEAD")
            and request.headers.get("Origin") != "http://" + host
        ):
            raise web.HTTPForbidden()
        if (
            request.headers.get("Sec-Fetch-Site") == "cross-site"
            and request.path != "/"
        ):
            raise web.HTTPForbidden()
        try:
            result = await handler(request)
            if request.path == "/api/weather" and result.status == 200:
                app[SERVICE]["weather"] = json.loads(result.text)
            if not result.prepared:
                result.headers["X-Content-Type-Options"] = "nosniff"
                result.headers["Cross-Origin-Resource-Policy"] = "same-origin"
                if request.path not in FILES:
                    result.headers["Cache-Control"] = "private, no-store"
            return result
        except (ValueError, KeyError, TypeError) as exc:
            return web.json_response(
                dict(
                    ok=False,
                    error=str(exc)[:160]
                    if isinstance(exc, ValueError)
                    else "Please check your selection.",
                ),
                status=400,
            )

    app = web.Application(client_max_size=13 * 1024**2, middlewares=[private])
    profiles.install(app, host)
    library.install(app, host)
    home.install(app, host)
    atelier.install(app, host)
    app[SERVICE] = dict(
        host=f"127.0.0.1:{port}",
        pool=pool,
        acoustic=ThreadPoolExecutor(max_workers=1),
        animator=model,
        models=models,
        speech=speech,
        active=None,
        sample=sample,
        sessions=set(),
    )
    app.router.add_get("/{name:.*}", serve)
    app.on_shutdown.append(shutdown)
    web.run_app(app, host="127.0.0.1", port=port, access_log=None, print=None)


if __name__ == "__main__":
    main()
