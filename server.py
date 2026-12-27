"""Private studio endpoint for a trusted authenticating gateway over a Unix socket."""

import os

for k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"
os.umask(0o077)
import argparse
import asyncio
import json
import logging
import re
import hashlib
from functools import lru_cache
import accounts, catalog, personas, couples, sharing, tailoring
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from aiohttp import WSMsgType, web
import struct
import wave
import secrets
from deployment import setting, workdir
import torch
from renderer import Renderer
from puppeteer import HOP, Speech, Performance

from voice import MODEL, ROLES, VOICE, Voice, VoiceError

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "static"
# Only the reviewed starter pack and application assets belong in the browser.
STARTER = {
    "startup.js",
    "startup.css",
    "personas.js",
    "personas.css",
    "ensemble.js",
    "ensemble.css",
    "fullframe.js",
    "back.jpg",
    "everyday.png",
    "strategist.png",
    "pilot.png",
    "cartographer.png",
    "neck.png",
    "necklace.png",
    "hats.png",
    "window.png",
    "space.png",
    "library.png",
    "mark.svg",
    "style.css",
    "avatar.css",
    "appearances.css",
    "preferences.css",
    "photos.css",
    "preferences.js",
    "photos.js",
    "appearances.js",
    "world.js",
    "studio.js",
    "input.js",
} | {f"gestures/{i}.bin" for i in range(6)}
FILES = {"/" + name: ASSETS / name for name in STARTER}
FILES["/"] = ASSETS / "index.html"
FILES["/demo/"] = FILES["/"]


def revision():
    files = [
        f
        for pattern in (
            "*.py",
            "static/*.js",
            "static/*.css",
            "static/*.html",
            "fitting/*.py",
        )
        for f in ROOT.glob(pattern)
    ]
    digest = hashlib.sha256()
    for f in sorted(files):
        digest.update(
            f.relative_to(ROOT).as_posix().encode() + b"\x00" + f.read_bytes()
        )
    return digest.hexdigest()


REVISION = revision()


def ledger():
    account = accounts.current()
    return account.root / "data" / "usage.jsonl"


SERVICE = web.AppKey("service", dict)
TIMEOUT = 12


def total():
    """Usage only. A missing receipt must never display as a zero charge."""
    cost = 0.0
    pending = set()
    seen = set()
    completed_turns = set()
    gaps = 0
    if not accounts.current().demo and ledger().exists():
        for line in ledger().read_text(encoding="utf-8").splitlines():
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


import home, library, profiles, atelier, direction, orders, ears, body, dialogue


async def changed(service, *, personal=None, exclude=None):
    # Clients re-read their own authorized lists. Never broadcast names,
    # identifiers, private selections or visibility decisions.
    peers = [
        s
        for s in tuple(service["sessions"])
        if s is not exclude
        and not s.account.demo
        and (personal is None or s.account.key == personal)
    ]
    await asyncio.gather(
        *(s.send("catalog_changed") for s in peers), return_exceptions=True
    )


class Session(direction.Director):
    def __init__(self, ws, service):
        self.account = accounts.current()
        self.orders = orders.Orders()
        self.request_text = ''
        self.setup()
        self.ws = ws
        self.service = service
        self.voice = Voice(self.emit, ledger())
        self.cast = self.ensemble = self.pair = self._scene_key = None
        self.voices = {}
        self.persona = "main"
        self.persona_name = None
        self.previous, self.streak = None, 0
        self.task = None
        self.turn = 0
        self.aborted = False
        self.closing = False

    async def close_speakers(self):
        for session in set([self.voice, *self.voices.values()]):
            await session.close()
        self.voices.clear()
        self.cast = self._scene_key = self.previous = None
        self.streak = 0
        self.history = []
        self._history_turn = None

    async def select_speaker(self, mode, value):
        scene = self.ensemble
        # Recheck the authorized assets after transcription and before any
        # inference. A removed look cannot use an already-warm renderer.
        if scene:
            scene = body.validate(scene)
        # A socket retains remote conversation state. Even when two avatars
        # use one face and voice, give them independent sessions. A new memory
        # scope or identity revision invalidates the prior conversation.
        version = 0 if self.account.demo else personas.generation()
        if scene:
            tag = (
                version, (self.pair["id"], tailoring.versions(scene)[0]) if self.pair else scene["photo"],
                tuple((s.get("persona"), s["name"], s["profile"], s.get("voice")) for s in scene["slots"]),
            )
        else:
            tag = (version, self.persona, profiles.character_for(self.profile))
        switched = tag != self._scene_key
        if switched:
            await self.close_speakers()
            self._scene_key = tag
        self.persona_name = None
        if not scene:
            choice = VOICE
            if self.persona != "main":
                person = personas.get(self.persona)
                if person["profile"] != self.profile:
                    raise ValueError("Choose the updated avatar.")
                self.persona_name, choice = person["name"], person["voice"]
            if switched or self.voice.voice != choice:
                if not switched:
                    await self.voice.close()
                self.voice = Voice(self.emit, ledger(), voice=choice)
            self.voice.prepare_turn()
            return
        seats = scene["slots"]
        names = [s["name"] for s in seats]
        text = self.local_transcript if mode == "audio" else value
        # The free test recording consistently alternates. Live conversation
        # also uses direct address, context and bounded variation.
        if mode == "sample":
            slot = (
                (1 - self.previous)
                if len(seats) == 2 and self.previous is not None
                else 0
            )
        else:
            slot = dialogue.pick(names, text, self.previous, self.streak)
        self.profile = seats[slot]["profile"]
        self.persona = seats[slot].get("persona", "main")
        if "persona" in seats[slot]:
            person = personas.get(self.persona)
            self.persona_name, choice = person["name"], person["voice"]
        else:
            choice = seats[slot].get("voice") or home.settings(profiles.character_for(self.profile))[
                "voice" + str(slot + 1)
            ]
        session = self.voices.get(slot)
        if not session or session.voice != choice:
            if session:
                await session.close()
            session = self.voices[slot] = Voice(self.emit, ledger(), voice=choice)
        self.voice = session
        self.voice.prepare_turn()
        self.cast = dict(names=names, slot=slot)
        self.streak = self.streak + 1 if slot == self.previous else 1
        self.previous = slot
        self.selected = ""
        self.appearance = {"role": "everyday"}
        if seats[slot].get("wardrobe"):
            self.appearance["outfit_id"] = seats[slot]["wardrobe"]
        await self.send(
            "speaker",
            slot=slot,
            name=names[slot],
            voice="Recorded sample" if mode == "sample" else choice,
        )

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
        self.request_text = ''
        self.local_transcript = None
        self.spoken_control = None
        if mode not in ("text", "audio"):
            return False
        text = value
        if mode == "audio":
            try:
                self.local_transcript = text = await asyncio.to_thread(
                    ears.transcribe, value,
                    [row["name"] for row in self.ensemble["slots"]] if self.ensemble else [],
                )
            except Exception:
                await self.send(
                    "mic_notice",
                    reason="unavailable",
                )
                return True
        if self.aborted:
            return True
        if mode == "audio" and not text:
            await self.send(
                "mic_notice",
                reason="no_speech",
            )
            return True
        account = accounts.current()
        if account.demo:
            await self.demo_input(text)
            return True
        # Camera instructions are local and never create a new image. A reply
        # to a pending design instead goes through its usual correction parser.
        if not self.manual and not self.proposal:
            frame = camera_request(text)
            if frame:
                if self.ensemble:
                    await self.send("control", action="info",
                                    note="This scene already uses its photo framing.")
                elif self.profile == "avatar":
                    await self.send("control", action="info",
                                    note="Choose a full-length look or open a head-to-toe photo in Photos first.")
                else:
                    await self.send("control", action="camera", framing=frame,
                                    note="Showing the full photo." if frame == "full" else "Showing a close-up.")
                return True
        # No tool call, typed message, selected file or replayed transcript
        # can apply a visibility change. The user is determined by the gateway.
        if mode == "audio":
            result = catalog.spoken(text)
            if result:
                await self.send("control", **result)
                if result.get("changed"):
                    await changed(self.service, personal=account.key, exclude=self)
                return True
        elif re.search(r"\b(?:hide|unhide|un hide|reveal|show again)\b", text, re.I):
            await self.send(
                "control",
                action="info",
                note="Please ask aloud to change item visibility.",
            )
            return True
        return False

    async def local_action(self, mode, value):
        if mode not in ("text", "audio"):
            return False
        text = self.local_transcript if mode == "audio" else value
        account = self.account
        settings = home.settings(profiles.character_for(self.profile))
        self.request_text = text
        command = self.orders.handle(self, text, settings["changes"], self.manual)
        if not command:
            if getattr(self,"style_idea",None):
                await self.send("control",action="info",note="Let’s try another idea.")
            return False
        speak = bool(account.paid and mode == "audio" and not command.get("local")
                     and command["action"] in ("review", "which", "dismiss"))
        await self.send("control", spoken=speak, **command)
        # A spoken review names the wearer and the cost unit. Only the next
        # user turn can authorize it. Local-only instructions stay on device.
        if speak:
            self.spoken_control = command["note"]
            return False
        return True

    async def demo_input(self, text):
        # Local-only catalogue. No history, model instructions or remote calls.
        options = {
            "role": {
                "everyday": "everyday",
                "astronaut": "astronaut",
                "pilot": "astronaut",
                "strategist": "strategist",
                "cartographer": "cartographer",
            },
            "scene": {
                "library": "library",
                "space": "space",
                "observatory": "space",
                "window": "window",
            },
            "weather": {
                "sunny": "clear",
                "clear": "clear",
                "snow": "snow",
                "rain": "rain",
                "storm": "storm",
                "fog": "fog",
            },
            "time_of_day": {"sunset": "sunset", "day": "day", "night": "night"},
            "hat": {
                "beret": "beret",
                "tiara": "crown",
                "fedora": "fedora",
                "cowboy": "cowboy",
                "no hat": "none",
            },
            "necklace": {"pearls": "pearls", "pendant": "pendant", "no necklace": "none"},
        }
        patch = {}
        for field, choices in options.items():
            for word, value in choices.items():
                if re.search(r"\b" + word + r"\b", text, re.I):
                    patch[field] = value
                    break
        note = "Try a role, a hat or a weather effect. Preview plays the sample voice."
        if patch:
            changed = await self.change_look(patch)
            note = (
                "Demo look updated."
                if changed.get("ok")
                else "I couldn't apply that demo look."
            )
        await self.send("control", action="info", note=note)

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
            account = accounts.current()
            await self.select_speaker(mode, value)
            with personas.use(self.persona):
                if await self.local_action(mode, value):
                    return
                if mode != "sample" and not account.paid:
                    await self.send(
                        "control",
                        action="info",
                        note="Live provider calls are off for this account.",
                    )
                    return
                if self.aborted:
                    return
                # Validate before and after the potentially slow cold start.
                folder = profiles.data_dir(self.profile)
                selected = {self.profile}
                if self.ensemble:
                    selected.update(slot["profile"] for slot in self.ensemble["slots"])
                self.renderer = await asyncio.get_running_loop().run_in_executor(
                    self.service["pool"], selected_renderer, self.service,
                    account.key, selected, self.profile, folder,
                )
                profiles.data_dir(self.profile)
                if self.aborted:
                    return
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
        except torch.OutOfMemoryError:
            await self.send("error", text="The graphics processor is busy. Try speaking again in a moment.")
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
            if self.service.get("release"):
                self.service["release"].cancel()
            self.service["release"] = asyncio.get_running_loop().call_later(
                120, release_idle, self.service
            )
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
                self.orders.reset()
                await self.close_speakers()
                self.voice = Voice(self.emit, ledger())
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
        self.persona = msg.get("persona", "main")
        if self.persona != "main":
            if self.account.demo or msg.get("ensemble") is not None:
                raise ValueError("Choose one authorized avatar or scene.")
            person = personas.get(self.persona)
            if person["profile"] != msg.get("profile", "avatar"):
                raise ValueError("Refresh the saved appearance.")
        self.ensemble = self.pair = None
        if msg.get("ensemble") is not None:
            if kind not in ("sample", "text", "audio") or self.account.demo:
                raise ValueError("This scene cannot run here.")
            self.ensemble = body.validate(msg["ensemble"])
            if msg.get("pair") is not None:
                tailoring.binding(msg["pair"], self.ensemble, 0)
                self.pair = msg["pair"]
        self.profile = (
            str(msg.get("profile", "avatar"))
            if not self.ensemble
            else self.ensemble["slots"][0]["profile"]
        )
        if accounts.current().demo and (
            self.profile != "avatar" or msg.get("photo") or kind == "event"
        ):
            raise ValueError("Unavailable during a demo.")
        profiles.data_dir(self.profile)
        self.selected = "" if self.ensemble else str(msg.get("photo", ""))[:36]
        if self.selected:
            library.get(self.selected)
        self.proposal = msg.get("proposal")
        self.manual = msg.get("designKind") if kind == "text" else None
        if self.manual not in (None, "scene", "appearance", "outfit"):
            raise ValueError("Choose a valid design type.")
        self.appearance = msg.get("appearance", {})
        if not isinstance(self.appearance, dict):
            raise ValueError()
        for field, expected in (("scene_id", "scene"), ("outfit_id", "outfit")):
            if self.appearance.get(field) and (
                accounts.current().demo
                or library.get(self.appearance[field])["type"] != expected
            ):
                raise ValueError("Unknown item.")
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
        await self.close_speakers()


async def serve(request):
    service = request.app[SERVICE]
    if request.headers.get("Host") != service["host"]:
        raise web.HTTPForbidden()
    route = request.path
    if route == "/who":
        return web.json_response({"ok": True, "revision": REVISION})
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
                    except (TypeError, KeyError, ValueError, OSError, OverflowError):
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
                revision=REVISION,
            )
        )
    if route not in FILES:
        raise web.HTTPNotFound()
    headers = {
        "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "connect-src 'self'; worker-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
        "Referrer-Policy": "no-referrer",
    }
    if route in ("/", "/demo/"):
        user = accounts.current()
        mode = "demo" if user.demo else ("owner" if user.legacy else "user")
        tags = (
            f'<base href="/s/{user.token}/">'
            f'<meta name="studio-scope" content="{user.token}">'
            f'<meta name="studio-mode" content="{mode}">'
            f'<meta name="studio-revision" content="{REVISION}">'
            f'<meta name="studio-paid" content="{"yes" if user.paid else "no"}">'
            f'<meta name="studio-admin" content="{"yes" if user.admin else "no"}">'
        )
        html = FILES[route].read_text().replace("<head>", "<head>" + tags, 1)
        return web.Response(text=html, content_type="text/html", headers=headers)
    return web.FileResponse(FILES[route], headers=headers)


def selected_renderer(service, owner=None, selected=(), profile=None, folder=None):
    # Only the single render worker touches this cache, even on cancellation.
    cache = service["alternates"]
    for key in list(cache):
        if key[0] != owner or key[1] not in selected:
            del cache[key]
    if profile is None:
        if torch.cuda.is_initialized():
            torch.cuda.empty_cache()
        return
    key = (owner, profile)
    if key not in cache:
        cache[key] = Renderer(folder, service["models"])
    return cache[key]


def release_idle(service):
    service["release"] = None
    if service["active"] is None:
        service["pool"].submit(selected_renderer, service)


async def shutdown(app):
    service = app[SERVICE]
    await asyncio.gather(
        *(s.ws.close(code=1001) for s in list(service["sessions"])),
        return_exceptions=True,
    )
    if service.get("release"):
        service["release"].cancel()
    service["acoustic"].shutdown(wait=True, cancel_futures=True)
    service["speech"].phone_worker.shutdown(wait=True, cancel_futures=True)
    service["pool"].shutdown(wait=True, cancel_futures=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=setting("port", 8766), help="Logical gateway Host port. The application listens only on the private Unix socket.")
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
    accounts.configure()
    speech = Speech(data, models)
    pool = ThreadPoolExecutor(max_workers=1)
    with wave.open(str(data / "sample.wav"), "rb") as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (24000, 1, 2)
        sample = w.readframes(w.getnframes())
    host = f"127.0.0.1:{port}"

    app = studio(host, models, pool, speech, sample)
    web.run_app(app, path=str(accounts.SOCKET), access_log=None, print=None)


async def scoped(request, handler):
    site = request.path
    if len(request.headers.getall("X-Studio-Principal", [])) != 1:
        raise web.HTTPForbidden()
    if len(request.headers.getall("X-Studio-Scope", [])) > 1:
        raise web.HTTPForbidden()
    token = request.headers.get("X-Studio-Scope")
    if (token is None) != (site in ("/", "/demo/", "/health")):
        raise web.HTTPForbidden()
    user = accounts.resolve(
        request.headers.get("X-Studio-Principal"), token, demo=site == "/demo/"
    )
    if user is None:
        raise web.HTTPForbidden()
    with accounts.scope(user):
        if user.demo:
            if request.method not in ("GET", "HEAD"):
                raise web.HTTPForbidden()
            if site == "/library":
                return web.json_response({"photos": []})
            if site == "/profiles":
                return web.json_response(
                    {"profiles": [], "backends": [], "worker": False}
                )
            if (
                site not in FILES
                and site
                not in {
                    "/live",
                    "/who",
                    "/api/weather",
                    "/api/settings",
                    "/api/models",
                    "/api/vault",
                    "/api/cost",
                    "/design/totals",
                }
                and not site.startswith(("/matte/base/", "/swatch/"))
            ):
                raise web.HTTPNotFound()
            if request.query.get("profile", "avatar") != "avatar":
                raise web.HTTPNotFound()
        if not user.paid and site in ("/design", "/api/analyze"):
            raise web.HTTPForbidden()
        if (
            not user.paid
            and site.startswith("/profiles")
            and request.method == "POST"
            and (
                request.query.get("backend") == "modal"
                or "X-Modal-Consent" in request.headers
            )
        ):
            raise web.HTTPForbidden()
        update = site == "/personas" and request.method == "POST"
        service = request.app[SERVICE]
        if update:
            active = service["active"]
            if active is not None and active.account.key == user.key:
                return web.json_response(
                    {"error": "Finish your reply before changing avatars."}, status=409
                )
        result = await handler(request)
        if update and result.status in (200, 201):
            await changed(service, personal=user.key)
        if site in ("/catalog/promote", "/catalog/withdraw") and result.status == 200:
            await changed(request.app[SERVICE])
        if site == "/api/weather" and result.status == 200 and not user.demo:
            request.app[SERVICE]["weather_by_scope"][user.key] = json.loads(result.text)
        return result



def camera_request(text):
    words = " ".join(re.findall(r"[a-z]+", text.casefold()))
    words = re.sub(r"^(?:(?:can|could|would) you |please )+", "", words)
    words = re.sub(r" (?:please|thanks)$", "", words)
    prefix = r"(?:(?:show(?: me)?|go(?: back)? to|switch to|give me|let me see|use) )?(?:(?:my|your|the|a|our) )?"
    if re.fullmatch(prefix + r"(?:zoom out|(?:full|whole|entire) (?:body|length|photo|frame|picture)|head to toe)(?: view| shot)?", words):
        return "full"
    if re.fullmatch(prefix + r"(?:zoom in|close ?up|face only|headshot)(?: view| shot)?", words):
        return "close"
    return None


def _chooser_rows():
    # Returning labels only keeps journals, photos and scene geometry out of
    # the picker. Recheck availability when opening the actual selection.
    rows = []
    faces = [p for p in profiles.profiles() if p["status"] == "ready"]
    wide = {p["id"] for p in faces if p.get("full_body")}
    for p in personas.collection()["items"]:
        if p["available"] and not p["archived"]:
            rows.append(dict(key=p["id"], name=p["name"], group="Avatars",
                             detail=p["voice"].capitalize() + (" · Full body" if p["profile"] in wide else "")))
    for p in couples.collection()["items"]:
        if p["available"]:
            rows.append(dict(key="couple:" + p["id"], name=p["name"],
                             group="Couples", detail="Two speakers"))
    for face in sorted(faces, key=lambda p: p["id"] not in wide):
        full = face["id"] in wide
        detail = "Full body" if full else "Face"
        rows.append(dict(key="face:" + face["id"], name=face["name"],
                         group="Full body" if full else "Prepared faces",
                         detail=detail + (" · Shared" if face.get("shared") else "")))
    return rows


async def chooser(request):
    if accounts.current().demo:
        raise web.HTTPForbidden()
    return web.json_response({"items": await asyncio.to_thread(_chooser_rows)}, headers=library.HEADERS)


@lru_cache(maxsize=4)
def _swatch(name):
    from PIL import Image
    import io

    with Image.open(ASSETS / (name + ".png")) as picture:
        picture.thumbnail((400, 225))
        output = io.BytesIO()
        picture.save(output, format="WEBP", quality=78)
    return output.getvalue()


async def swatch(request):
    name = request.match_info["name"]
    if name not in {"everyday", "strategist", "pilot", "cartographer"}:
        raise web.HTTPNotFound()
    return web.Response(body=await asyncio.to_thread(_swatch, name), content_type="image/webp")


def studio(host, models, pool, speech, sample):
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
            result = await scoped(request, handler)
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
    app.router.add_get("/chooser", chooser)
    app.router.add_get("/swatch/{name}", swatch)
    personas.install(app, host)
    couples.install(app, host)
    tailoring.install(app, host)
    sharing.install(app, host, lambda key: changed(app[SERVICE], personal=key))
    body.install(app, host)
    catalog.install(app, host)
    profiles.install(app, host)
    library.install(app, host)
    home.install(app, host)
    def authorize_order(data):
        return any(
            s.account == accounts.current() and not s.closing and s.orders.consume(data)
            for s in app[SERVICE]["sessions"]
        )

    atelier.install(app, host, authorize=authorize_order)
    app[SERVICE] = dict(
        host=host,
        weather_by_scope={},
        alternates={},
        pool=pool,
        acoustic=ThreadPoolExecutor(max_workers=1),
        release=None,
        models=models,
        speech=speech,
        active=None,
        sample=sample,
        sessions=set(),
    )
    app.router.add_get("/{name:.*}", serve)
    app.on_shutdown.append(shutdown)
    return app


if __name__ == "__main__":
    main()
