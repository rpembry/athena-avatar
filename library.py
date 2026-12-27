"""Local photo catalogue. Names and folders are labels, never filesystem paths.

Original bytes live separately from editable metadata in the same transactional
SQLite file. Renaming a photo or changing its folder cannot move or replace the
original. No catalogue endpoint sends a photo to a third party.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import sqlite3
import unicodedata
import uuid
from collections import Counter
from contextlib import closing, contextmanager, nullcontext
from datetime import UTC, datetime

import accounts
import catalog
from aiohttp import web
from PIL import Image, ImageOps

MAX_DATA = 12 * 1024 * 1024
MAX_PATCH = 64 * 1024
TYPES = {
    "photo": "Photos",
    "portrait": "Portraits",
    "scene": "Scenes",
    "outfit": "Outfits",
}
MIME = {"JPEG": "image/jpeg", "WEBP": "image/webp", "PNG": "image/png"}
EDITABLE = {"name", "folder", "type", "caption", "notes", "tags", "color", "occasion"}
LIMITS = {"caption": 512, "notes": 6000, "color": 80, "occasion": 128}
HEADERS = {
    "Cache-Control": "private, no-store",
    "Cross-Origin-Resource-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
}


class MissingPhoto(ValueError):
    """No matching photo was found."""


@contextmanager
def _db(write=False):
    if accounts.current().demo:
        raise ValueError("Demo is read-only.")
    account = accounts.current()
    directory = account.root if account.preview else account.root / "data" / "library"
    DB = directory / "photos.sqlite3"
    try:
        if DB.is_symlink() or DB.parent.is_symlink():
            raise ValueError("Invalid library directory.")
        DB.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Reserve the private catalogue before SQLite connects, independent of umask.
        try:
            os.close(os.open(DB, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
        with closing(sqlite3.connect(DB, timeout=5)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("""CREATE TABLE IF NOT EXISTS photos (
                id TEXT PRIMARY KEY, folder_key TEXT NOT NULL, name_key TEXT NOT NULL,
                meta TEXT NOT NULL, UNIQUE(folder_key,name_key))""")
            db.execute("""CREATE TABLE IF NOT EXISTS originals (
                id TEXT PRIMARY KEY REFERENCES photos(id), data BLOB NOT NULL)""")
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
    except (sqlite3.Error, OSError) as exc:
        raise ValueError(
            "The local library is unavailable. Try again shortly."
        ) from exc


def _text(value, limit, label, multiline=False):
    if not isinstance(value, str):
        raise ValueError(f"{label} must be text.")  # noqa: TRY004 -- public API raises ValueError.
    text = unicodedata.normalize("NFC", value.strip())
    if len(text) > limit:
        raise ValueError(f"{label} can contain up to {limit} characters.")
    if any(
        unicodedata.category(ch) in {"Cc", "Cs"} and not (multiline and ch in "\n\r\t")
        for ch in text
    ):
        raise ValueError(f"{label} contains unsupported characters.")
    return text


def _name(value, limit=128):
    text = _text(value, limit, "Name")
    if not text or text in {".", ".."} or any(c in text for c in "/\\"):
        raise ValueError("Use a name without slashes or relative path segments.")
    return text


def _folder(value):
    path = _text(value, 320, "Folder")
    if not path:
        return ""
    parts = path.split("/")
    if len(parts) > 12 or any(
        not p.strip() or p.strip() in {".", ".."} or "\\" in p for p in parts
    ):
        raise ValueError(
            "Use a relative folder like Travel/Coast, up to 12 levels deep."
        )
    return "/".join(_name(p, 96) for p in parts)


def _tags(values):
    if isinstance(values, str):
        values = values.split(",")
    if not isinstance(values, list) or len(values) > 64:
        raise ValueError("Use a list of up to 64 tags.")
    tags = {}
    for value in values:
        label = _text(value, 64, "Tag")
        if label:
            tags.setdefault(label.casefold(), label)
    return list(tags.values())


def _kind(value):
    if not isinstance(value, str) or value not in TYPES:
        raise ValueError("Choose photo, portrait, scene or outfit.")
    return value


def _inspect(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_DATA:
        raise ValueError("Upload an image up to 12 MiB.")
    try:
        with Image.open(io.BytesIO(raw), formats=list(MIME)) as image:
            if image.width * image.height > 50_000_000 or max(image.size) > 16_384:
                raise ValueError("Choose a smaller image.")
            if getattr(image, "is_animated", False):
                raise ValueError("Choose a single still image.")
            image.verify()
        with Image.open(io.BytesIO(raw), formats=list(MIME)) as image:
            image.load()
            return image.width, image.height, MIME[image.format], _color(image)
    except (
        OSError,
        SyntaxError,
        Image.DecompressionBombError,
        OverflowError,
        IndexError,
        KeyError,
        TypeError,
    ) as exc:
        raise ValueError("Upload a readable JPEG, PNG or WebP photo.") from exc


def _color(image):
    # Sample original pixels only. The suggestion is editable and never
    # changes the file, its embedded profile or any embedded metadata.
    if image.mode not in {"RGB", "RGBA", "L", "LA"}:
        return ""
    colors = Counter()
    for y in range(0, image.height, max(1, image.height // 40)):
        for x in range(0, image.width, max(1, image.width // 40)):
            pixel = image.getpixel((x, y))
            if isinstance(pixel, int):
                pixel = (pixel,)
            if image.mode.endswith("A") and pixel[-1] < 128:
                continue
            rgb = pixel[:3] if len(pixel) >= 3 else pixel[:1] * 3
            colors[tuple(c // 32 for c in rgb)] += 1
    if not colors:
        return ""
    main = colors.most_common(1)[0][0]
    return "#" + "".join(f"{c * 32 + 16:02x}" for c in main)


def _lookup(db, photo_id):
    if not isinstance(photo_id, str) or not re.fullmatch(r"[a-f0-9]{32}", photo_id):
        raise MissingPhoto("Photo not found.")
    found = db.execute("SELECT meta FROM photos WHERE id=?", (photo_id,)).fetchone()
    if found is None:
        raise MissingPhoto("Photo not found.")
    return json.loads(found[0])


def _taken(db, folder, name, except_id=""):
    return (
        db.execute(
            "SELECT 1 FROM photos WHERE folder_key=? AND name_key=? AND id!=?",
            (folder.casefold(), name.casefold(), except_id),
        ).fetchone()
        is not None
    )


def add(raw_bytes, name, kind="photo", *, transaction=None, garment=None, pattern=None, full_body=False):
    """Register an original, optionally within the recipient's import transaction."""
    kind = _kind(kind)
    original_name = _name(name, 255)
    title = re.sub(
        r"[.](jpeg|jpg|png|webp)$", "", original_name, flags=re.IGNORECASE
    ).strip()
    title = _name((title or original_name)[:128])
    width, height, mime, color = _inspect(raw_bytes)
    photo_id = uuid.uuid4().hex
    stamp = datetime.now(UTC).isoformat()
    folder = TYPES[kind]
    with (_db(write=True) if transaction is None else nullcontext(transaction)) as db:
        display = title
        serial = 2
        while _taken(db, folder, display):
            suffix = f" ({serial})"
            display = title[: 128 - len(suffix)].rstrip() + suffix
            serial += 1
        meta = {
            "id": photo_id,
            "name": display,
            "original_name": original_name,
            "folder": folder,
            "type": kind,
            "caption": "",
            "tags": [],
            "notes": "",
            "color": color,
            "occasion": "",
            "url": f"/library/{photo_id}/image",
            "status": "ready",
            "width": width,
            "height": height,
            "mime": mime,
            "size": len(raw_bytes),
            "created_at": stamp,
            "updated_at": stamp,
        }
        if full_body and kind == "portrait":
            # Preserve framing independently of an editable title or tag.
            meta.update(framing="full-body", tags=["full-body"])
        # Only trusted creation paths can mark a transparent garment. Uploads
        # and metadata edits never receive control over the renderer format.
        if garment == "flat" and kind == "outfit" and mime == "image/png":
            meta["garment"] = "flat"
            if pattern:
                meta["pattern"] = pattern
        db.execute(
            "INSERT INTO photos VALUES (?,?,?,?)",
            (photo_id, folder.casefold(), display.casefold(), json.dumps(meta)),
        )
        db.execute("INSERT INTO originals VALUES (?,?)", (photo_id, raw_bytes))
    return meta


def _resolve(photo_id, owned=False):
    if accounts.current().demo:
        raise MissingPhoto("Photo not found.")
    if not isinstance(photo_id, str) or not re.fullmatch("[a-f0-9]{32}", photo_id):
        raise MissingPhoto("Photo not found.")
    if photo_id in catalog.hidden():
        raise MissingPhoto("Photo not found.")
    row = catalog.shared(photo_id)
    if row and (owned or row["kind"] == "profile"):
        raise MissingPhoto("Photo not found.")
    return row


def get(photo_id):
    row = _resolve(photo_id)
    if row:
        return catalog.shared_photo(row)
    with _db() as db:
        return _lookup(db, photo_id)


def _photo(photo_id, *, owned=False):
    row = _resolve(photo_id, owned)
    if row:
        path = accounts.SHARED / photo_id / "image"
        if not path.is_symlink():
            try:
                return catalog.shared_photo(row), path.read_bytes()
            except OSError:
                pass
        raise MissingPhoto("Photo not found.")
    with _db() as db:
        metadata = _lookup(db, photo_id)
        found = db.execute(
            "SELECT data FROM originals WHERE id=?", (photo_id,)
        ).fetchone()
        if found is None:
            raise MissingPhoto("The original is unavailable.")
        return metadata, found[0]


def thumbnail(raw):
    """Build a small metadata-free card image. Never persist a second copy."""
    try:
        with Image.open(io.BytesIO(raw), formats=list(MIME)) as source:
            if source.width * source.height > 50_000_000:
                raise MissingPhoto("The thumbnail is unavailable.")
            source.thumbnail((160, 160), Image.Resampling.LANCZOS)
            pixels = ImageOps.exif_transpose(source).convert("RGBA")
            card = Image.new("RGB", pixels.size, "#bec9c5")
            card.paste(pixels, mask=pixels.getchannel("A"))
            buf = io.BytesIO()
            card.save(buf, format="JPEG", quality=82)
            return buf.getvalue()
    except (Image.DecompressionBombError, OSError, SyntaxError, ValueError) as exc:
        raise MissingPhoto("The thumbnail is unavailable.") from exc


def _photo_thumbnail(photo_id):
    # Use the full image's live account, visibility and delivery checks.
    return thumbnail(original(photo_id))


def original(photo_id):
    """Return the exact bytes supplied on upload."""
    return _photo(photo_id)[1]


def photos(*, include_hidden=False):
    if accounts.current().demo:
        return []
    blocked = set() if include_hidden else catalog.hidden()
    with _db() as db:
        rows = [
            json.loads(row[0])
            for row in db.execute("SELECT meta FROM photos ORDER BY rowid DESC")
        ]
    rows.extend(
        catalog.shared_photo(r) for r in catalog.inventory() if r["kind"] != "profile"
    )
    return [row for row in rows if row["id"] not in blocked]


def update(photo_id, patch):
    """Change metadata atomically and preserve stable identity and original bytes."""
    _resolve(photo_id, owned=True)
    if not isinstance(patch, dict) or not patch or set(patch) - EDITABLE:
        raise ValueError("Choose one or more editable fields.")
    with _db(write=True) as db:
        meta = _lookup(db, photo_id)
        for key, value in patch.items():
            if key == "name":
                meta[key] = _name(value)
            elif key == "folder":
                meta[key] = _folder(value)
            elif key == "tags":
                meta[key] = _tags(value)
            elif key == "type":
                meta[key] = _kind(value)
            else:
                meta[key] = _text(
                    value, LIMITS[key], key.capitalize(), key in {"notes", "caption"}
                )
        folder, name = meta["folder"], meta["name"]
        if _taken(db, folder, name, photo_id):
            raise ValueError("That folder already has a photo with this name.")
        meta["updated_at"] = datetime.now(UTC).isoformat()
        db.execute(
            "UPDATE photos SET folder_key=?,name_key=?,meta=? WHERE id=?",
            (folder.casefold(), name.casefold(), json.dumps(meta), photo_id),
        )
    return meta


async def _read(request, limit):
    if request.content_length and request.content_length > limit:
        raise web.HTTPRequestEntityTooLarge(
            max_size=limit, actual_size=request.content_length
        )
    data = bytearray()
    async for chunk in request.content.iter_chunked(65536):
        if len(data) + len(chunk) > limit:
            raise web.HTTPRequestEntityTooLarge(
                max_size=limit, actual_size=len(data) + len(chunk)
            )
        data.extend(chunk)
    return bytes(data)


def install(app, host):
    """Register before any catch-all static route. Host includes the port."""
    origin = "http://" + host
    slots = asyncio.Semaphore(2)
    thumbnail_slots = asyncio.Semaphore(2)

    async def handle(request):
        site = request.headers.get("Sec-Fetch-Site")
        if (
            request.headers.get("Host") != host
            or request.headers.get("Origin", origin) != origin
            or (request.method in ("POST", "PATCH") and "Origin" not in request.headers)
            or (site is not None and site not in {"same-origin", "none"})
        ):
            raise web.HTTPForbidden()
        if accounts.current().demo and request.method not in ("GET", "HEAD"):
            raise web.HTTPForbidden()
        photo_id = request.match_info.get("id")
        try:
            if request.method == "POST":
                async with slots:
                    raw = await _read(request, MAX_DATA)
                    data = await asyncio.to_thread(
                        add,
                        raw,
                        request.query.get("name", "Photo"),
                        request.query.get("type", "photo"),
                    )
                return web.json_response(data, status=201, headers=HEADERS)
            if request.method == "PATCH":
                raw = await _read(request, MAX_PATCH)
                try:
                    patch = json.loads(raw)
                except (ValueError, RecursionError) as exc:
                    raise ValueError("Use a JSON object for photo details.") from exc
                data = await asyncio.to_thread(update, photo_id, patch)
                return web.json_response(data, headers=HEADERS)
            if photo_id:
                if request.path.endswith("/thumb.jpg"):
                    async with thumbnail_slots:
                        raw = await asyncio.to_thread(_photo_thumbnail, photo_id)
                    return web.Response(
                        body=raw, content_type="image/jpeg", headers=HEADERS
                    )
                metadata, raw = await asyncio.to_thread(_photo, photo_id)
                return web.Response(
                    body=raw, content_type=metadata["mime"], headers=HEADERS
                )
            return web.json_response(
                {"photos": await asyncio.to_thread(photos)}, headers=HEADERS
            )
        except web.HTTPRequestEntityTooLarge:
            message = (
                "Upload an image up to 12 MiB."
                if request.method == "POST"
                else "Photo details are too large."
            )
            return web.json_response(
                {"ok": False, "error": message}, status=413, headers=HEADERS
            )
        except ValueError as exc:
            status = 404 if isinstance(exc, MissingPhoto) else 400
            return web.json_response(
                {"ok": False, "error": str(exc)}, status=status, headers=HEADERS
            )

    app.router.add_get("/library", handle)
    app.router.add_post("/library", handle)
    app.router.add_get("/library/{id}/thumb.jpg", handle)
    app.router.add_get("/library/{id}/image", handle)
    app.router.add_patch("/library/{id}", handle)
