"""Edit one person's clothing in a private, previously consented photograph.

The original remains in the owner's library. Only a one-use conversational order
can start the editor. The protected pixels come from the original decoded
frame, never from the image model. There is no automatic retry.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import math
import re
import uuid

import cv2
import numpy as np
from PIL import Image, ImageOps

import accounts
import body
import couples
import library


def _tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS outfit_photos(
        photo TEXT PRIMARY KEY, base TEXT NOT NULL, layout TEXT NOT NULL,
        styles TEXT NOT NULL, prior TEXT NOT NULL, slot INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS outfit_regions(
        base TEXT, layout TEXT, slot INTEGER, outline TEXT NOT NULL,
        PRIMARY KEY(base, layout, slot))""")


def _layout(scene):
    return json.dumps(
        [[round(p[k], 5) for k in ("x", "y", "w", "h")] for p in scene["slots"]]
    )


def _private(key):
    meta = body._authorized(key)
    if meta["type"] not in ("photo", "portrait") or meta.get("shared"):
        raise ValueError("Choose a private source photo.")
    return meta


def versions(scene):
    photo = scene["photo"]
    _private(photo)
    layout = _layout(scene)
    with library._db() as db:
        _tables(db)
        row = db.execute(
            "SELECT base,styles FROM outfit_photos WHERE photo=? AND layout=?",
            (photo, layout),
        ).fetchone()
    if row:
        _private(row[0])
        return row[0], json.loads(row[1])
    return photo, [""] * len(scene["slots"])


def style_key(text):
    label = " ".join(re.findall(r"[^\W_]+", text.casefold()))
    label = re.sub(r"\b(?:t|tee|tea) ?shirt\b", "tee", label)
    if re.fullmatch(
        r"(?:plain |solid |basic |simple |regular |classic |crew neck |cotton )*black (?:crew neck |cotton |short sleeve )*(?:tee|shirt)",
        label,
    ):
        return "black tee"
    return label


def alternatives(scene, slot):
    """Keep the other garment's exact version, even across identical prompts."""
    base, current = versions(scene)
    with library._db() as db:
        rows = db.execute(
            "SELECT photo,styles,prior,slot FROM outfit_photos WHERE base=? AND layout=? ORDER BY rowid",
            (base, _layout(scene)),
        ).fetchall()
    lineage = {base: [base] * len(current)}
    available = [(base, [""] * len(current))]
    for key, raw, prior, changed in rows:
        if prior not in lineage:
            continue
        versions_at_photo = lineage[prior].copy()
        versions_at_photo[changed] = key
        lineage[key] = versions_at_photo
        available.append((key, json.loads(raw)))
    active = lineage.get(scene["photo"])
    if not active:
        return {}
    choices = {}
    for key, styles in reversed(available):
        if any(v != active[i] for i, v in enumerate(lineage[key]) if i != slot):
            continue
        try:
            _private(key)
        except ValueError:
            continue
        choices.setdefault(styles[slot], key)
    return choices


def binding(pair, scene, slot):
    if (
        not isinstance(pair, dict)
        or set(pair) != {"id", "revision"}
        or type(pair.get("revision")) is not int
    ):
        raise ValueError("Choose the saved couple first.")
    saved = couples.get(pair["id"])
    if (
        saved["revision"] != pair["revision"]
        or saved["scene"] != scene
        or type(slot) is not int
        or slot not in range(len(scene["slots"]))
    ):
        raise ValueError("The couple changed. Reopen it before ordering.")
    return {**pair, "slot": slot, "photo": scene["photo"]}


def resolve(anchor):
    if not isinstance(anchor, dict) or set(anchor) != {
        "id",
        "revision",
        "slot",
        "photo",
    }:
        raise ValueError("The photo selection changed.")
    scene = couples.get(anchor["id"])["scene"]
    if (
        binding({k: anchor[k] for k in ("id", "revision")}, scene, anchor["slot"])
        != anchor
    ):
        raise ValueError("The saved photo changed.")
    import personas

    identity = scene["slots"][anchor["slot"]].get("persona", "main")
    if not personas.get(identity)["changes"]:
        raise ValueError("Outfit changes are disabled for this speaker.")
    versions(scene)
    return scene


def register(scene, slot, description, png, *, outlines=None):
    """Save the lossless photo and its provenance in one private transaction."""
    base, styles = versions(scene)
    layout = _layout(scene)
    styles[slot] = style_key(description)
    name = scene["slots"][slot]["name"] + " · " + description
    name = re.sub(r'[/\\<>:"|?*]+', " ", name)[:110].strip(" .") + ".png"
    with library._db(write=True) as db:
        _tables(db)
        photo = library.add(png, name, "photo", transaction=db)
        db.execute(
            "INSERT INTO outfit_photos VALUES (?,?,?,?,?,?)",
            (photo["id"], base, layout, json.dumps(styles), scene["photo"], slot),
        )
        for i, points in (outlines or {}).items():
            db.execute(
                "INSERT OR REPLACE INTO outfit_regions VALUES(?,?,?,?)",
                (base, layout, i, json.dumps(points)),
            )
    return photo


def _outline(scene, slot):
    base, _ = versions(scene)
    with library._db() as db:
        row = db.execute(
            "SELECT outline FROM outfit_regions WHERE base=? AND layout=? AND slot=?",
            (base, _layout(scene), slot),
        ).fetchone()
    return json.loads(row[0]) if row else None


def _image(scene):
    _private(scene["photo"])
    _, raw = library._photo(scene["photo"], owned=True)
    with Image.open(io.BytesIO(raw)) as im:
        if im.width * im.height > 12_000_000:
            raise ValueError("Use a photo up to 12 megapixels for clothing edits.")
        pic = ImageOps.exif_transpose(im).convert("RGB")
        pic.info.clear()
    return pic


def mask_for(pic, scene, slot, details):
    """Prefer an existing garment outline. Bound each new region to one torso."""
    width, height = pic.size
    people = scene["slots"]
    x, y, w, h = [
        slot_value * scale
        for slot_value, scale in zip(
            (people[slot][k] for k in ("x", "y", "w", "h")),
            (width, height, width, height),
            strict=True,
        )
    ]
    cx = x + w * 0.5
    neckline = y + h
    field = np.zeros((height, width), dtype="uint8")
    points = _outline(scene, slot)
    if points:
        cv2.fillPoly(field, [np.array(points, dtype="int32")], 255)
    else:
        import home

        # The local person matte keeps the space around the subject intact.
        ratio = min(672 / min(width, height), 1152 / max(width, height))
        dims = tuple(max(32, round(n * ratio / 32) * 32) for n in pic.size)
        values = (np.asarray(pic.resize(dims), dtype="f") / 127.5 - 1).transpose(
            2, 0, 1
        )[None]
        subject = home.matte_net().run(None, {"input": values})[0][0, 0]
        foreground = cv2.resize(subject, (width, height)) > 0.44
        # Protect faces, the listener's side, and the space above the collar.
        top = int(neckline + 0.04 * h)
        bottom = int(min(height, neckline + 3.25 * h))
        if re.search(
            r"\b(dress|gown|coat|suit|jumpsuit|skirt|pants|trousers|jeans)\b",
            details,
            re.I,
        ):
            bottom = min(height, int(neckline + 6.8 * h))
        half = max(w * 1.75, h * 1.28)
        polygon = [
            (cx - w * 0.45, top),
            (cx - half, top + h * 0.4),
            (cx - half * 1.18, bottom),
            (cx + half * 1.18, bottom),
            (cx + half, top + h * 0.4),
            (cx + w * 0.45, top),
        ]
        cv2.fillPoly(field, [np.array(polygon, dtype="int32")], 255)
        field[~foreground] = 0
        for i, q in enumerate(people):
            if i == slot:
                continue
            other = (q["x"] + q["w"] / 2) * width
            mid = round((cx + other) * 0.5)
            if abs(cx - other) < 0.9 * max(w, q["w"] * width):
                raise ValueError(
                    "The people overlap too closely for an automatic edit."
                )
            if other < cx:
                field[:, : mid + 2] = 0
            else:
                field[:, mid - 2 :] = 0
    for q in people:
        x1, y1, x2, y2 = body._edges(q, width, height)
        cv2.rectangle(
            field,
            (int(x1) - 2, int(y1) - 2),
            (math.ceil(x2) + 2, math.ceil(y2) + 2),
            0,
            -1,
        )
    if np.count_nonzero(field) < max(1024, w * h * 0.36):
        raise ValueError("There is too little visible clothing around that face.")
    return field


def _png(pic):
    dest = io.BytesIO()
    pic.save(dest, "PNG")
    return dest.getvalue()


def _encoded(raw):
    return {
        "image_url": "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
    }


def prepare(scene, slot, details):
    import atelier

    pic = _image(scene)
    # Allow headroom for changing fabric texture in the final lossless PNG.
    if len(_png(pic)) > library.MAX_DATA - 512 * 1024:
        raise ValueError("Use a smaller original for a lossless clothing edit.")
    field = mask_for(pic, scene, slot, details)
    w, h = pic.size
    if max(w, h) > min(w, h) * 2.9:
        raise ValueError("Use a less extreme photo aspect ratio.")
    # Retain the whole frame for pose and lighting. Strip EXIF and GPS data.
    ratio = min(2048 / max(w, h), max(1, math.sqrt(710000 / (w * h))))
    dims = tuple(round(n * ratio / 16) * 16 for n in (w, h))
    image = pic.resize(dims, Image.Resampling.LANCZOS)
    mask = Image.new("RGBA", pic.size, "white")
    mask.putalpha(Image.fromarray(255 - field))
    mask = mask.resize(dims, Image.Resampling.NEAREST)
    who = scene["slots"][slot]
    side = "left" if who["x"] == min(p["x"] for p in scene["slots"]) else "right"
    place = f"{(who['x'] + who['w'] * 0.5) * 100:.1f}% from the left, {(who['y'] + who['h'] * 0.5) * 100:.1f}% down"
    prompt = (
        f"Photorealistic wardrobe edit of the adult on the viewer’s {side}, with face centered {place}. "
        f"Change only this person’s garment to the following design: {details}. "
        "Include every requested detail in the specified place. Respect the mask and exact silhouette. "
        "Real fabric, plausible seams, shadows, drape, folds and photographic grain matching the scene. "
        "Keep all people fully clothed. Keep hair, hands, skin, face, pose, jewelry, other people and setting identical. "
        "No new graphics, text or accessories unless requested. Same camera, framing, positions and light."
    )
    payload = dict(
        model=atelier.MODEL,
        quality=atelier.QUALITY,
        complexity="medium",
        output_format="png",
        size="%dx%d" % dims,
        n=1,
        prompt=prompt,
        images=[_encoded(_png(image))],
        mask=_encoded(_png(mask)),
    )
    return pic, field, dims, payload


def preserve(response, scene, slot, details, pic, field, dims):
    """Only the selected pixels can be replaced, even if the model changes the whole frame."""
    try:
        raw = base64.b64decode(response["data"][0]["b64_json"], validate=True)
        with Image.open(io.BytesIO(raw), formats=["PNG"]) as out:
            if out.size != dims or getattr(out, "is_animated", False):
                raise ValueError
            changed = out.convert("RGB").resize(pic.size, Image.Resampling.LANCZOS)
        outmask = Image.fromarray(cv2.min(field, cv2.GaussianBlur(field, (0, 0), 1.4)))
        final = Image.composite(changed, pic, outmask)
        a, b = np.asarray(pic), np.asarray(final)
        if np.any(a[field == 0] != b[field == 0]):
            raise ValueError
        pixels = b[field != 0]
        if (
            np.std(pixels, axis=0).max() < 3
            or np.mean(cv2.absdiff(a, b)[field != 0]) < 1
        ):
            raise ValueError
        png = _png(final)
    except (ValueError, TypeError, IndexError, KeyError, OSError) as exc:
        raise ValueError(
            "The editor did not return a usable change. Your photo is intact."
        ) from exc
    return register(scene, slot, details, png)


async def create(anchor, details, *, progress=None):
    import atelier

    if not accounts.current().paid or accounts.current().demo:
        raise atelier.DesignError("This account cannot use the image editor.", 403)
    try:
        scene = resolve(anchor)
        slot = anchor["slot"]
        source, field, dims, payload = await asyncio.to_thread(
            prepare, scene, slot, details
        )
        if resolve(anchor) != scene:
            raise ValueError("The saved couple changed.")
    except ValueError as exc:
        raise atelier.DesignError(str(exc), 409) from None
    key = atelier._key()
    if not key:
        raise atelier.DesignError("The image editor is unavailable.", 503)
    token = uuid.uuid4().hex
    usage, usd, req = {}, None, None

    def record(state, photo=None):
        atelier._record(
            token, "outfit", state, usage, usd, req, photo, size=payload["size"]
        )

    record("pending")
    try:
        if progress is not None:
            progress.set("generating")
        response, req = await atelier._send("edits", payload, key)
        if progress is not None:
            progress.set("applying")
        usage = atelier._read_usage(response.get("usage"))
        if response.get("model", atelier.MODEL) == atelier.MODEL:
            usd = atelier.estimate(usage)
        if resolve(anchor) != scene:
            raise ValueError("The couple changed during the edit.")
        photo = await asyncio.to_thread(
            preserve, response, scene, slot, details, source, field, dims
        )
    except (ValueError, OSError) as exc:
        record("incomplete")
        raise atelier.DesignError(
            "Could not apply the edit. The original is unchanged. Check usage before retrying."
        ) from exc
    except Exception:
        record("incomplete")
        raise
    record("complete", photo["id"])
    return dict(ok=True, photo=photo, usd=usd)


def install(app, host):
    from aiohttp import web

    async def wardrobe(req):
        if req.host != host or accounts.current().demo:
            raise web.HTTPForbidden()
        try:
            pair = couples.get(req.match_info["key"])
            scene = pair["scene"]
            choices = []
            for slot in range(len(scene["slots"])):
                for label, photo in alternatives(scene, slot).items():
                    if photo != scene["photo"]:
                        choices.append(
                            dict(
                                slot=slot,
                                photo=photo,
                                label=label or "Original clothes",
                            )
                        )
            return web.json_response(
                dict(revision=pair["revision"], choices=choices),
                headers=library.HEADERS,
            )
        except ValueError:
            raise web.HTTPNotFound() from None

    app.router.add_get("/tailoring/{key}", wardrobe)
