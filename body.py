"""Local face placement in a private photograph. No identity matching or fitting."""

from __future__ import annotations

import asyncio
import io
import json
import math
import re
import sys
import threading
import unicodedata
from functools import lru_cache

import accounts
import dialogue
import library
import numpy as np
import profiles
from aiohttp import web
from deployment import workdir
from PIL import Image, ImageOps

_COORDS = {"x", "y", "w", "h"}
_LOCK = threading.Lock()


def _authorized(key):
    if accounts.current().demo:
        raise ValueError("Open your own studio first.")
    photo = library.get(key)
    if (
        photo.get("shared")
        or photo["type"] not in {"portrait", "photo"}
        or photo["status"] != "ready"
    ):
        raise library.MissingPhoto("Choose an available private photograph.")
    if photo["width"] * photo["height"] > 24_000_000:
        raise ValueError("Choose a photograph up to 24 megapixels.")
    return photo


def _box(box):
    if not isinstance(box, dict) or set(box) != _COORDS:
        raise ValueError("Select a rectangular face area.")
    for value in box.values():
        if type(value) not in (int, float) or not 0 <= value <= 1:
            raise ValueError("The face must be inside the photograph.")
    x, y, w, h = (float(box[k]) for k in ("x", "y", "w", "h"))
    if min(w, h) < 0.005 or x + w > 1.000001 or y + h > 1.000001:
        raise ValueError("Select a larger face area inside the photograph.")
    return {"x": x, "y": y, "w": min(w, 1 - x), "h": min(h, 1 - y)}


def _edges(box, width=1, height=1):
    x, y, w, h = (box[k] for k in ("x", "y", "w", "h"))
    return (x * width, y * height, (x + w) * width, (y + h) * height)


def _intersect(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(
        0, min(a[3], b[3]) - max(a[1], b[1])
    )


def _name(value):
    if not isinstance(value, str):
        raise ValueError("Choose a name for each speaker.")  # noqa: TRY004 - public validation API
    name = unicodedata.normalize("NFKC", value).strip()
    if (
        not 0 < len(name) <= 48
        or not name.isprintable()
        or not all(
            c.isalnum() or unicodedata.category(c).startswith("M") or c in " '-.’"
            for c in name
        )
    ):
        raise ValueError(
            "Use a short speaker name without instructions or punctuation."
        )
    name = " ".join(name.split())
    words = re.findall(r"[^\W_]+", name.casefold())
    if not words:
        raise ValueError("Choose a name for each speaker.")
    return name, tuple(words)


def validate(scene):
    """Recheck the current account and every media reference for each turn."""
    if (
        accounts.current().demo
        or not isinstance(scene, dict)
        or set(scene) != {"photo", "confirm", "slots"}
        or scene.get("confirm") is not True
    ):
        raise ValueError("Confirm permission to use this photograph.")
    photo = _authorized(scene["photo"])
    slots = scene["slots"]
    if not isinstance(slots, list) or len(slots) not in (1, 2):
        raise ValueError("Choose one or two speakers.")
    result = []
    names = set()
    for slot in slots:
        if not isinstance(slot, dict) or not (_COORDS | {"name", "profile"}) <= set(
            slot
        ) <= (_COORDS | {"name", "profile", "wardrobe", "tint", "persona", "voice"}):
            raise ValueError("Choose a name, face and position for each speaker.")
        box = _box({k: slot[k] for k in _COORDS})
        if min(box["w"], box["h"]) * min(photo["width"], photo["height"]) < 8:
            raise ValueError("Select a larger face area.")
        for prior in result:
            if _intersect(_edges(prior), _edges(box)) > 1e-9:
                raise ValueError("Separate the face areas so they do not overlap.")
        name, label = _name(slot["name"])
        # The speaker picker recognizes first-name and full-name addresses.
        # Shared first names work if neither full name is a prefix of the other.
        for prior in names:
            if label[: len(prior)] == prior or prior[: len(label)] == label:
                raise ValueError("Use distinct names for the two speakers.")
        names.add(label)
        profile = slot["profile"]
        if "persona" in slot:
            import personas

            identity = personas.get(slot["persona"])
            if (
                identity["profile"] != profile
                or identity["name"] != name
            ):
                raise ValueError("Refresh the scene and choose a current avatar.")
        # data_dir checks the private account, withdrawn/hidden assets and fit status.
        try:
            profiles.data_dir(profile)
        except (OSError, ValueError, TypeError, KeyError):
            raise ValueError("Choose an available, prepared face.") from None
        outfit = slot.get("wardrobe", "")
        if outfit != "":
            item = library.get(outfit)
            if item["status"] != "ready" or item["type"] != "outfit":
                raise ValueError("Choose an available saved outfit.")
        tint = slot.get("tint", "")
        if not isinstance(tint, str) or (
            tint and not re.fullmatch("#[a-fA-F0-9]{6}", tint)
        ):
            raise ValueError("Choose a fabric color in #RRGGBB format.")
        result.append(
            dict(box, name=name, profile=profile, wardrobe=outfit, tint=tint.lower())
        )
        if "persona" in slot:
            if "voice" in slot:
                raise ValueError("Edit the voice in My avatars for a saved speaker.")
            result[-1]["persona"] = identity["id"]
        elif "voice" in slot:
            if slot["voice"] not in dialogue.VOICES:
                raise ValueError("Choose an available speaker voice.")
            result[-1]["voice"] = slot["voice"]
    return {"photo": photo["id"], "confirm": True, "slots": result}


@lru_cache(maxsize=1)
def _detector():
    # Reuse the locally provisioned registration detector. No provider or download.
    root = workdir()
    model = root / "models" / "ditto_onnx" / "insightface_det.onnx"
    module = root / "motion"
    if (
        not model.is_file()
        or not (module / "core/aux_models/insightface_det.py").is_file()
    ):
        raise RuntimeError("Local detector unavailable")
    if str(module) not in sys.path:
        sys.path.insert(1, str(module))
    from core.aux_models.insightface_det import InsightFaceDet

    return InsightFaceDet(str(model), device="cpu")


def _detect(image):
    width, height = image.size
    if min(width, height) < 32 or max(width, height) > 32 * min(width, height):
        raise ValueError("Choose a larger, less narrow photograph.")
    try:
        with _LOCK:
            boxes, _ = _detector()(np.asarray(image), max_num=0)
    except Exception:  # noqa: BLE001 - runtime-specific errors can contain local paths
        raise RuntimeError("Local face detection unavailable.") from None
    result = []
    for detection in boxes:
        if not np.isfinite(detection[:4]).all():
            continue
        left, top, right, bottom = map(float, detection[:4])
        x, y = max(left, 0), max(top, 0)
        w, h = min(right, width) - x, min(bottom, height) - y
        if min(w, h) < 1:
            continue
        result.append(
            {"x": x / width, "y": y / height, "w": w / width, "h": h / height}
        )
    return sorted(result, key=lambda b: (b["x"], b["y"]))


def _corresponds(a, b):
    # A crop must rediscover the same face at the selected location. Never
    # switch to a different face just because it looks clearer or larger.
    common = _intersect(a, b)
    union = _intersect(a, a) + _intersect(b, b) - common
    return union > 0 and common >= 0.60 * union


def _focus(image, selected, others, detect):
    """One bounded local crop and recheck, with a map back to source pixels.

    `selected` and `others` are native pixel rectangles. `detect` returns
    rectangles on the crop, without limiting how many it can return.
    """
    l, t, r, b = selected
    w, h = r - l, b - t
    if min(w, h) < 44:
        raise ValueError("detail")
    if min(w, h) < 112:
        # Interpolation cannot create missing features. Require contrast and
        # actual local edges in the original face before magnifying it.
        raw = np.asarray(image.crop(tuple(selected)).convert("L"), dtype=np.float32)
        if raw.std() < 9 or max(np.diff(raw, axis=i).std() for i in (0, 1)) < 3:
            raise ValueError("detail")
    for padding in (0.86, 0.68, 0.52, 0.40, 0.30, 0.20):
        dx = max(w * padding, (86 - w) / 2)
        dy = max(h * padding, (86 - h) / 2)
        rect = (
            max(0, math.floor(l - dx)),
            max(0, math.floor(t - dy * 0.95)),
            min(image.width, math.ceil(r + dx)),
            min(image.height, math.ceil(b + dy * 1.05)),
        )
        if not any(_intersect(rect, other) for other in others):
            break
    else:
        raise ValueError("faces")
    left, top, right, bottom = rect
    cw, ch = right - left, bottom - top
    if min(cw, ch) < 86:
        raise ValueError("detail")
    zoom = min(3, 1920 / max(cw, ch), max(1, 160 / min(w, h), 256 / min(cw, ch)))
    size = (round(cw * zoom), round(ch * zoom))
    if min(size) < 256:
        raise ValueError("detail")
    crop = image.crop(rect).resize(size, Image.Resampling.LANCZOS)
    found = detect(crop)
    if len(found) > 1:
        raise ValueError("faces")
    if not found:
        raise ValueError("detail")
    x0, y0, x1, y1 = found[0]
    sx, sy = cw / crop.width, ch / crop.height
    actual = (left + x0 * sx, top + y0 * sy, left + x1 * sx, top + y1 * sy)
    if min(x1 - x0, y1 - y0) < 112 or not _corresponds(selected, actual):
        raise ValueError("detail")
    # Pixel-center convention for Lanczos resampling. A tile's position must
    # still be measured in the original photograph, not the magnified crop.
    inverse = np.array(
        [[sx, 0, left + (sx - 1) / 2], [0, sy, top + (sy - 1) / 2], [0, 0, 1]],
        dtype=np.float32,
    )
    return crop, actual, inverse


def _save_crop(isolated):
    out = io.BytesIO()
    isolated.info.clear()
    isolated.save(out, "JPEG", quality=96, subsampling=0)
    return out.getvalue()


def _isolate(image, selection, faces):
    width, height = image.size
    target = _edges(selection, width, height)
    detected = [_edges(f, width, height) for f in faces]
    hits = [f for f in detected if _intersect(target, f) > 0]
    if len(hits) != 1:
        raise ValueError(
            "Select exactly one visible face without overlapping anyone else."
        )
    face = hits[0]
    l, t, r, b = face
    w, h = r - l, b - t
    overlap = _intersect(face, target)
    if overlap < 0.55 * w * h or overlap < 0.30 * _intersect(target, target):
        raise ValueError("Align the selection with the face before saving.")
    # Include hair above and shoulders below. If a neighbor is close, trim
    # margins, never the selected face. Do not pad using invented pixels.
    for scale in (1, 0.8, 0.6, 0.4, 0.25):
        if min(w, h) < 112:
            break
        dx = max(0.52 * w * scale, (256 - w) / 2)
        dy = max(0.53 * h * scale, (256 - h) / 2)
        rect = (
            max(0, math.floor(l - dx)),
            max(0, math.floor(t - 0.91 * dy)),
            min(width, math.ceil(r + dx)),
            min(height, math.ceil(b + 1.09 * dy)),
        )
        if any(_intersect(f, rect) > 0 for f in detected if f is not face):
            continue
        if min(rect[2] - rect[0], rect[3] - rect[1]) < 256:
            break
        isolated = image.crop(rect)
        if max(isolated.size) > 1920:
            isolated.thumbnail((1920, 1920), Image.Resampling.LANCZOS)
        # A smaller face might not have been visible at whole-image resolution.
        second = _detect(isolated)
        if len(second) != 1:
            raise ValueError("The crop must contain exactly one clear face.")
        found = second[0]
        if min(found["w"] * isolated.width, found["h"] * isolated.height) < 112:
            break
        return _save_crop(isolated)

    def detect(crop):
        return [_edges(f, *crop.size) for f in _detect(crop)]

    try:
        cropped, _, _ = _focus(image, face, [f for f in detected if f is not face], detect)
    except ValueError as exc:
        if str(exc) == "faces":
            raise ValueError("Select a face with more room between people.") from None
        raise ValueError(
            "This crop lacks clear facial detail. Choose a closer photo or use a prepared face."
        ) from None
    return _save_crop(cropped)


def _process(key, selection):
    _authorized(key)
    meta, raw = library._photo(key, owned=True)
    if meta["type"] not in ("photo", "portrait"):
        raise library.MissingPhoto("Photo not found.")
    with Image.open(io.BytesIO(raw)) as src:
        if src.width * src.height > 24_000_000:
            raise ValueError("Choose a photograph up to 24 megapixels.")
        # Browser coordinates follow EXIF rotation. Original bytes remain private.
        image = ImageOps.exif_transpose(src).convert("RGB")
    image.info.clear()
    faces = _detect(image)
    if selection is None:
        _authorized(key)
        return {"width": image.width, "height": image.height, "boxes": faces}
    cropped = _isolate(image, selection, faces)
    _authorized(key)
    return library.add(cropped, "Face crop.jpg", "portrait")


def _garment(key):
    meta, raw = library._photo(key)
    if meta["type"] != "outfit" or meta["status"] != "ready":
        raise library.MissingPhoto("Choose an available saved outfit.")
    with Image.open(io.BytesIO(raw)) as src:
        if src.width * src.height > 24_000_000:
            raise ValueError("Choose an outfit up to 24 megapixels.")
        faces = _detect(ImageOps.exif_transpose(src).convert("RGB"))
    if len(faces) > 1:
        raise ValueError("Choose a separate outfit image for each person.")
    library.get(key)
    return {"boxes": faces}


def install(app, host):
    limit = asyncio.Semaphore(1)

    async def handle(request):
        if (
            accounts.current().demo
            or request.host != host
            or request.headers.get("Origin") != "http://" + host
        ):
            raise web.HTTPForbidden()
        try:
            if request.content_type != "application/json":
                raise ValueError("Use a JSON request.")
            raw = await library._read(request, 4096)
            data = json.loads(raw)
            crop = request.path == "/body/crop"
            fields = {"photo", "confirm", "box"} if crop else {"photo", "confirm"}
            if not isinstance(data, dict) or data.get("confirm") is not True:
                raise web.HTTPForbidden(
                    text="Confirm permission before processing this photograph."
                )
            if set(data) != fields:
                raise ValueError("Choose one library photo and confirm permission.")
            selection = _box(data["box"]) if crop else None
            async with limit:
                if request.path == "/body/matte":
                    import home

                    key = data["photo"]
                    _authorized(key)
                    pixels = await asyncio.to_thread(
                        home._segmentation, accounts.current().key, "outfit", key
                    )
                    _authorized(key)
                    return web.Response(
                        body=pixels, content_type="image/png", headers=library.HEADERS
                    )
                if request.path == "/body/garment":
                    result = await asyncio.to_thread(_garment, data["photo"])
                else:
                    result = await asyncio.to_thread(_process, data["photo"], selection)
            return web.json_response(result, headers=library.HEADERS)
        except library.MissingPhoto:
            message, status = "Choose an available private photograph.", 404
        except (
            json.JSONDecodeError,
            UnicodeDecodeError,
            RecursionError,
            TypeError,
            KeyError,
        ):
            message, status = "Check the photograph and face area.", 400
        except ValueError as exc:
            message, status = str(exc), 400
        except (OSError, RuntimeError):
            message, status = (
                "Local face processing is unavailable. Try again later.",
                503,
            )
        return web.json_response(
            {"error": message}, status=status, headers=library.HEADERS
        )

    app.router.add_post("/body/garment", handle)
    app.router.add_post("/body/detect", handle)
    app.router.add_post("/body/crop", handle)
    app.router.add_post("/body/matte", handle)
