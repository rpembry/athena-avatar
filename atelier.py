"""A separate, explicit confirmation is required for each paid studio design."""

from __future__ import annotations

import asyncio
import base64
import binascii
from contextvars import Context
from datetime import UTC, datetime
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
from time import monotonic
import uuid

import aiohttp
from aiohttp import web
from dotenv import dotenv_values
from PIL import Image

import accounts
import garment
import library

from deployment import setting


def _openai_key():
    path = setting("credentials_file", "")
    if path:
        return dotenv_values(Path(path).expanduser(), interpolate=False).get("OPENAI_API_KEY")
    return os.environ.get("OPENAI_API_KEY")


HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "static" / "back.jpg"
TEMPLATE_SHA256 = setting("template_sha256", "")
MODEL = setting("image_model", "gpt-image-2.6-sunburst")
SIZE = "1536x864"
FULL_SIZE = "864x1536"
QUALITY = "medium"
ORIGIN = setting("openai_api_base", "https://api.openai.com/v1").rstrip("/") + "/images/"
HEADERS = {
    "Cache-Control": "no-store",
    "Cross-Origin-Resource-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}
SENSITIVE = re.compile(
    r"(?i)(?:data:|://|\b(?:api[_ -]?key|password|passphrase|secret|bearer|token)\b|\b(?:sk-|gh[porsu]_|xox[bpar]-)[\w-]{12,}|[a-z0-9+/]{128,})"
)
INSTRUCTIONS = {
    "appearance": (
        "Create one original photorealistic webcam portrait of an entirely fictional adult "
        "character, aged 25 or older. No likeness of a real or famous person or existing character. "
        "Use a single wide 16:9 frame at seated eye level. Face directly forward, level eyes "
        "looking into the lens, both eyes fully open and unobstructed. Relaxed, friendly expression, "
        "lips naturally closed. Keep hair away from the mouth and eyes. Center the full head with "
        "a little space above the hair. Include shoulders and upper chest. The face should fill "
        "about half the frame height. Fully clothed in an opaque, high-necked top. Even, soft "
        "daylight, realistic skin texture, plain muted background, crisp detail on the face. "
        "No hats, hands, obstructions, other people, text, logos, borders or collages. "
        "Use the description only for compatible visual features and styling."
    ),
    "outfit": (
        "Make one photorealistic wardrobe edit to this existing fictional adult's webcam portrait. "
        "Change only clothing and its fabric details below the neck. Keep the same 16:9 composition, "
        "exact head size, position and tilt, skin, jewelry, hair, neckline position, shoulders, "
        "body silhouette, backdrop, light direction and camera framing. The face, hair and room "
        "must match the input exactly. Fit the garment to the existing body, preserving collar "
        "placement. Fully clothed, opaque fabric. No extra people, props, hands, writing, logos, "
        "grids, labels or borders. Interpret the description only as garment design details."
    ),
    "scene": (
        "Create one full-bleed photorealistic background photograph for a wide 16:9 video call. "
        "Camera at seated eye level. Realistic light, natural depth, accurate materials and subtle "
        "background softness. Distribute interesting detail to both sides and keep the center calm "
        "for a future speaker. Only an environment. No people, figures, body parts, faces, reflections "
        "of people, captions, typography, logos, portraits, frames or screen interfaces. Interpret "
        "the description only as environment design details."
    ),
}


FULL_FIGURE = (
    "Create one original photorealistic full-length photograph of an entirely fictional "
    "adult aged 25 or older. No likeness of a real or famous person or existing character. "
    "Vertical 9:16 composition. The person is standing, centered and completely in frame "
    "from the top of their hair to the soles of both shoes. Leave a little space above "
    "the head and visible floor below both feet. Fill the remaining height with the person. "
    "Show the full outfit, both arms, hands, legs and feet with natural proportions. "
    "Fully clothed in opaque clothing. Face the camera directly, eyes open and level, "
    "mouth relaxed and closed. Keep hair and accessories clear of the eyes and lips. "
    "Crisp facial detail, realistic skin texture, soft daylight, plain muted background. "
    "No text, logos, borders, collages, extra people, or close-ups. Use the following "
    "description for compatible visual details. Keep the entire person in frame."
)
_FRAMING = re.compile(
    r"\b(?:(?P<full>(?:full|whole|entire) body|full length|head (?:to|through) "
    r"(?:the )?(?:toe|toes|feet|foot|shoes|boots)|full figure|fullbody)|"
    r"head ?shot|close ?up|(?:chest|shoulders|waist) up|(?:just|only) (?:the )?(?:head|face))\b"
)


def framing(text):
    """Use the last explicit, affirmative framing in the confirmed description."""
    words = " ".join(re.findall(r"[a-z0-9]+", text.lower()))
    result = None
    for match in _FRAMING.finditer(words):
        if re.search(r"\b(?:not|no|without|instead of|rather than) (?:a |an |the )?(?:just )?$",
                     words[:match.start()]):
            continue
        result = "full-body" if match["full"] else "close-up"
    return result


def _full(kind, description):
    return kind == "appearance" and framing(description) == "full-body"


class DesignError(Exception):
    """A short public message, never a remote exception, URL or response body."""

    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


class _Progress:
    """Transient status, separate from durable receipts and payment authority."""

    def __init__(self):
        self.started = monotonic()
        self.stage = "preparing"
        self.finished = None

    def set(self, stage):
        self.stage = stage
        if stage in ("saved", "failed"):
            self.finished = monotonic()

    def status(self):
        end = self.finished if self.finished is not None else monotonic()
        return dict(stage=self.stage, elapsed=round(end - self.started, 2))


def _request(kind, description, *, flat=False):
    full = _full(kind, description)
    instructions = FULL_FIGURE if full else INSTRUCTIONS[kind]
    payload = dict(
        model=MODEL,
        size=FULL_SIZE if full else SIZE,
        quality=QUALITY,
        complexity="medium",
        n=1,
        output_format="png",
        prompt=garment.prompt(description) if flat else instructions + "\n\n" + description,
    )
    if flat:
        # Product shots are text-only. A scene, portrait, identity or source
        # template is never required to design a reusable isolated garment.
        return "generations", payload
    if kind == "outfit":
        # No path, photo ID, input image or URL from the browser is accepted here.
        if not TEMPLATE_SHA256 or not TEMPLATE.is_file():
            raise DesignError("Configure the fictional wardrobe template and checksum first.", 503)
        raw = TEMPLATE.read_bytes()
        if hashlib.sha256(raw).hexdigest() != TEMPLATE_SHA256:
            raise DesignError(
                "The original fictional wardrobe template is unavailable.", 503
            )
        payload["images"] = [
            {
                "image_url": "data:image/jpeg;base64,"
                + base64.b64encode(raw).decode("ascii")
            }
        ]
        return "edits", payload
    return "generations", payload


def _read_usage(value):
    """Whitelist counts, including available partial data when estimation is unsafe."""
    if not isinstance(value, dict):
        return {}
    result = {}
    for name in ("input_tokens", "output_tokens", "total_tokens"):
        n = value.get(name)
        if type(n) is int and 0 <= n <= 10**9:
            result[name] = n
    for name in ("input_tokens_details", "output_tokens_details"):
        detail = value.get(name)
        if not isinstance(detail, dict):
            continue
        result[name] = {
            k: v
            for k, v in detail.items()
            if k in {"image_tokens", "text_tokens", "cached_tokens"}
            and type(v) is int
            and 0 <= v <= 10**9
        }
    return result


def estimate(usage):
    """Standard USD list estimate, developers.openai.com/api/docs/pricing, Dec 2026."""
    if MODEL != "gpt-image-2.6-sunburst":
        return None
    try:
        inputs = usage["input_tokens_details"]
        text, images = inputs["text_tokens"], inputs["image_tokens"]
        output = usage["output_tokens"]
        out = usage.get("output_tokens_details", {})
        if (
            text + images != usage["input_tokens"]
            or inputs.get("cached_tokens")
            or output == 0
        ):
            return None
        if out and (
            out.get("image_tokens") != output or out.get("text_tokens", 0) != 0
        ):
            return None
        if text + images + output != usage["total_tokens"]:
            return None
        return (5 * text + 8 * images + 30 * output) / 1_000_000
    except (TypeError, KeyError):
        return None


def _artifacts():
    return accounts.current().root / "vault" / "artifacts"


def _ledger():
    return accounts.current().root / "data" / "design-usage.jsonl"


def _record(token, kind, state, usage=None, usd=None, request_id=None, photo=None, *, size=SIZE):
    row = dict(
        id=token,
        at=datetime.now(UTC).isoformat(),
        model=MODEL,
        kind=kind,
        size=size,
        quality=QUALITY,
        state=state,
        usage=usage or {},
        usd=usd,
    )
    if isinstance(request_id, str) and re.fullmatch(
        r"req_[a-zA-Z0-9_-]{1,120}", request_id
    ):
        row["provider_request_id"] = request_id
    if photo:
        row["photo_id"] = photo
    _ledger().parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(_ledger(), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as log:
        log.write(json.dumps(row, separators=(",", ":")) + "\n")
        log.flush()
        os.fsync(log.fileno())


def generated_appearance(photo_id):
    """Only an immutable library ID backed by a completed appearance receipt qualifies."""
    if accounts.current().demo:
        return False
    if not isinstance(photo_id, str) or not re.fullmatch("[a-f0-9]{32}", photo_id):
        return False
    try:
        with _ledger().open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if (
                    isinstance(entry, dict)
                    and entry.get("kind") == "appearance"
                    and entry.get("state") == "complete"
                    and entry.get("photo_id") == photo_id
                ):
                    return True
    except (OSError, UnicodeError):
        pass
    return False


def totals():
    # Outstanding requests, interrupted transfers and responses without complete
    # pricing information must remain visible, even after an application restart.
    totals_by_id = {}
    gaps = 0
    if not accounts.current().demo and _ledger().is_file():
        with _ledger().open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    entry = json.loads(line)
                    key = entry["id"]
                    amount = entry["usd"]
                    if (
                        type(amount) not in (int, float)
                        or not math.isfinite(amount)
                        or amount < 0
                    ):
                        amount = None
                    totals_by_id[key] = amount
                except (ValueError, KeyError, TypeError):
                    gaps += 1
    return dict(
        usd=round(sum(n for n in totals_by_id.values() if n is not None), 6),
        unknown=gaps + sum(n is None for n in totals_by_id.values()),
    )


def _key():
    return _openai_key()


async def _send(endpoint, payload, key):
    try:
        timeout = aiohttp.ClientTimeout(total=240, connect=15)
        async with aiohttp.ClientSession(timeout=timeout) as client:
            async with client.post(
                ORIGIN + endpoint,
                json=payload,
                headers={"Authorization": "Bearer " + key},
                allow_redirects=False,
            ) as response:
                req = response.headers.get("x-request-id")
                if response.status != 200:
                    if response.status in (401, 403):
                        raise DesignError(
                            "This account cannot use the selected image model."
                        )
                    if response.status == 429:
                        raise DesignError(
                            "Image generation is busy or has reached its usage limit. Try again later.",
                            429,
                        )
                    if response.status == 400:
                        raise DesignError(
                            "OpenAI declined the design request. Check the description and settings.",
                            400,
                        )
                    raise DesignError(
                        "OpenAI could not complete the design. No automatic retry was made."
                    )
                body = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    body.extend(chunk)
                    if len(body) > 24 * 1024 * 1024:
                        raise DesignError(
                            "The image response exceeded the local size limit."
                        )
                value = json.loads(body)
                if not isinstance(value, dict):
                    raise DesignError("The image response was incomplete.")
                return value, req
    except asyncio.TimeoutError:
        raise DesignError(
            "Image generation timed out. The charge is unconfirmed. Check usage before retrying.",
            504,
        ) from None
    except (aiohttp.ClientError, ValueError, OSError):
        raise DesignError(
            "The image response was interrupted. The charge is unconfirmed. Check usage before retrying."
        ) from None


def _preserve(response, kind, description, token, flat=False):
    full = _full(kind, description)
    size = FULL_SIZE if full else SIZE
    try:
        png = base64.b64decode(response["data"][0]["b64_json"], validate=True)
        with Image.open(io.BytesIO(png), formats=["PNG"]) as im:
            if im.size != tuple(map(int, size.split("x"))) or getattr(im, "is_animated", False):
                raise ValueError
            im.verify()
    except (
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        OSError,
        binascii.Error,
        Image.DecompressionBombError,
    ):
        raise DesignError(
            f"OpenAI did not return a usable {size} PNG. Check the image usage estimate before retrying."
        ) from None
    dest = _artifacts() / (token + ".png")
    dest_fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(dest_fd, "wb") as f:
        f.write(png)
        f.flush()
        os.fsync(f.fileno())
    # Vault uses a server-generated UUID. Display labels are never file paths.
    label = re.sub(r'[/\\<>:"|?*]+', " ", description)
    label = " ".join(label.split())[:85].strip(" .")
    name = "Avatar " + kind + (" · " + label if label else "") + ".png"
    if flat:
        try:
            png = garment.isolate(png)
        except (ValueError, RuntimeError, OSError):
            raise DesignError(
                "The image was saved privately, but a complete garment could not be isolated. "
                "Your current outfit is unchanged. Check usage before trying again."
            ) from None
        name = (label or "Outfit") + ".png"
    try:
        photo_type = "portrait" if kind == "appearance" else kind
        if full:
            return library.add(png, name, kind=photo_type, full_body=True)
        return library.add(png, name, kind=photo_type, garment="flat" if flat else None)
    except (ValueError, OSError):
        raise DesignError(
            "The design was saved in private artifacts but could not be added to the photo library.",
            503,
        ) from None


async def create(kind, description, *, flat=False, progress=None):
    if accounts.current().demo or not accounts.current().paid:
        raise DesignError("Paid designs are unavailable for this session.", 403)
    key = _key()
    if not key:
        raise DesignError(
            "The OpenAI setup is unavailable on this computer.", 503
        )
    route, payload = _request(kind, description, flat=flat)
    token = uuid.uuid4().hex
    _artifacts().mkdir(mode=0o700, parents=True, exist_ok=True)
    _record(token, kind, "pending", size=payload["size"])
    usage = {}
    usd = req = None
    try:
        if progress is not None:
            progress.set("generating")
        response, req = await _send(route, payload, key)
        if progress is not None:
            progress.set("applying")
        usage = _read_usage(response.get("usage"))
        model = response.get("model", MODEL)
        if isinstance(model, str) and (model == MODEL or model.startswith(MODEL + "-")):
            usd = estimate(usage)
        photo = await asyncio.to_thread(_preserve, response, kind, description, token, flat)
    except Exception:
        _record(token, kind, "incomplete", usage, usd, req, size=payload["size"])
        raise
    _record(token, kind, "complete", usage, usd, req, photo["id"], size=payload["size"])
    return dict(ok=True, photo=photo, usd=usd)


def install(app, host, authorize=None):
    lock = asyncio.Lock()
    reports = {}

    def reply(body, status=200):
        return web.json_response(body, status=status, headers=HEADERS)

    def fail(reason, status):
        return reply(dict(ok=False, error=reason), status)

    def begin(intent):
        key = (accounts.current().key, intent)
        if len(reports) >= 128:
            _, timer = reports.pop(next(iter(reports)))
            timer.cancel()
        progress = _Progress()
        # Expire even in an idle studio. Keep the submitting request's context
        # (including account details) out of the timer.
        timer = asyncio.get_running_loop().call_later(
            600, reports.pop, key, None, context=Context()
        )
        reports[key] = (progress, timer)
        return progress

    async def status(req):
        if req.host != host or accounts.current().demo:
            raise web.HTTPForbidden()
        row = reports.get((accounts.current().key, req.match_info["intent"]))
        return reply(row[0].status() if row else dict(stage="waiting", elapsed=0))

    async def submit(req):
        if req.host != host or req.headers.get("Origin") != "http://" + host:
            return fail("Open the local Avatar app to create a design.", 403)
        if req.content_type != "application/json":
            return fail("Send an image design as JSON.", 400)
        try:
            body = (
                await req.content.readexactly(req.content_length)
                if req.content_length is not None and req.content_length <= 8192
                else None
            )
            if not body:
                return fail("Enter a brief design description.", 400)
            data = json.loads(body)
        except (ValueError, asyncio.IncompleteReadError, RecursionError):
            return fail("The design could not be read.", 400)
        if not isinstance(data, dict) or data.get("confirm") is not True:
            return fail("Confirm this paid image request before creating it.", 403)
        kind, description = data.get("kind"), data.get("description")
        flat = data.get("garment") == "flat"
        edit = data.get("garment") == "photo"
        if (
            set(data) - {"kind", "description", "confirm", "garment", "intent", "anchor"}
            or ("anchor" in data) != edit
            or ("garment" in data and (not (flat or edit) or kind != "outfit"))
            or not isinstance(kind, str)
            or kind not in INSTRUCTIONS
            or not isinstance(description, str)
        ):
            return fail("Choose an outfit, scene or appearance and describe it.", 400)
        description = " ".join(description.split())
        if (
            not 1 <= len(description) <= 1200
            or not description.isprintable()
            or SENSITIVE.search(description)
        ):
            return fail(
                "Enter up to 1,200 characters of design details without links, private codes or attachments.",
                400,
            )
        if (flat or edit) and "@" in description:
            return fail("Use just the clothing details.", 400)
        if lock.locked():
            return fail(
                "A design is already being created. Wait for it to finish.", 409
            )
        async with lock:
            # Only a newly confirmed intent may submit a conversation order.
            data["description"] = description
            if (
                not accounts.current().paid or accounts.current().demo
                or not isinstance(data.get("intent"), str)
                or not re.fullmatch(r"[a-f0-9]{32}", data["intent"])
                or authorize is None or not authorize(data)
            ):
                return fail("That order is no longer current. Ask for a new readback.", 403)
            progress = begin(data["intent"])
            saved = False
            try:
                if edit:
                    import tailoring

                    result = await tailoring.create(data["anchor"], description, progress=progress)
                else:
                    result = await create(kind, description, flat=flat, progress=progress)
                saved = True
                return reply(result)
            except DesignError as err:
                return fail(str(err), err.status)
            except Exception:
                return fail(
                    "The design could not be saved. Check the library and usage before retrying.",
                    503,
                )
            finally:
                progress.set("saved" if saved else "failed")

    async def local_tee(req):
        if (
            accounts.current().demo or req.host != host
            or req.headers.get("Origin") != "http://" + host
            or req.content_type != "application/json"
        ):
            raise web.HTTPForbidden()
        try:
            data = json.loads(await library._read(req, 256))
            if data != {"color": "black"}:
                return fail("Choose a plain black tee.", 400)
            photo = await asyncio.to_thread(garment.tee, data["color"])
            return reply(dict(ok=True, photo=photo, usd=0))
        except (ValueError, RecursionError, OSError):
            return fail("Could not save a local tee. Try again.", 400)

    async def summary(req):
        if req.host != host:
            return fail("Use the local Avatar app.", 403)
        try:
            return reply(await asyncio.to_thread(totals))
        except OSError:
            return fail("Image estimates are temporarily unavailable.", 503)

    app.router.add_post("/design", submit)
    app.router.add_post("/garment/tee", local_tee)
    app.router.add_get("/design/totals", summary)
    app.router.add_get(r"/design/progress/{intent:[a-f0-9]{32}}", status)
