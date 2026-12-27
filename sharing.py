"""Explicit, private, one-recipient copies with no access to the sender's studio."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import shutil
import sqlite3
import struct
import tempfile
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from aiohttp import web

import accounts
import catalog
import couples
import library
import personas
import profiles

_FIELDS = {"kind", "id", "revision", "email", "confirm"}
_FAILED = "Choose a saved avatar with your own media and another registered account."


class AlreadySent(ValueError):
    pass


def require_delivery(receipt):
    """A receipt becomes visible together with all imported photos and avatars."""
    try:
        with closing(personas._store()) as db:
            if db.execute("SELECT 1 FROM deliveries WHERE id=?", (receipt,)).fetchone():
                return
    except sqlite3.Error:
        pass
    raise ValueError("Unknown portrait")


def _recipient(request):
    if (
        accounts.current().demo
        or not isinstance(request, dict)
        or set(request) != _FIELDS
        or request["confirm"] is not True
        or request["kind"] not in ("persona", "couple")
        or type(request["revision"]) is not int
        or not isinstance(request["email"], str)
    ):
        raise ValueError(_FAILED)
    email = request["email"].strip().casefold()
    if not email or not email.isascii():
        raise ValueError(_FAILED)
    matches = [
        user
        for user in accounts.all_users()
        if (accounts.email_for(user.key) or "").casefold() == email
    ]
    if len(matches) != 1 or matches[0] == accounts.current():
        raise ValueError(_FAILED)
    return matches[0]


def _selection(request):
    """Resolve only saved, visible records. No client-provided asset references."""
    if request["kind"] == "persona":
        item = personas.get(request["id"])
        people = [{k: item[k] for k in ("name", "profile", "voice")}]
        photo = None
    else:
        item = couples.get(request["id"])
        photo = item["scene"]["photo"]
        people = []
        for slot in item["scene"]["slots"]:
            person = {
                k: slot[k]
                for k in ("name", "profile", "x", "y", "w", "h", "tint", "wardrobe")
            }
            person["voice"] = (
                personas.get(slot["persona"])["voice"]
                if "persona" in slot
                else slot["voice"]
            )
            people.append(person)
    if request["revision"] != item["revision"] or not item["available"]:
        raise ValueError(_FAILED)
    return item["name"], photo, people


def _image(key, kind):
    meta, raw = library._photo(key, owned=True)
    allowed = ("portrait", "photo") if kind == "photo" else ("outfit",)
    if meta["type"] not in allowed or meta["status"] != "ready":
        raise ValueError(_FAILED)
    clean = catalog._clean_image(
        io.BytesIO(raw), "JPEG" if meta["mime"] == "image/jpeg" else "PNG"
    )
    return clean, meta.get("garment") if kind == "outfit" else None


def _stage(selection, folder, receipt):
    _, photo, people = selection
    images, faces = {}, {"avatar": "avatar"}
    if photo:
        images[photo] = (*_image(photo, "photo"), "Couple photo", "photo")
    for person in people:
        outfit = person.get("wardrobe")
        if outfit and outfit not in images:
            images[outfit] = (*_image(outfit, "outfit"), "Couple outfit", "outfit")
        key = person["profile"]
        if key in faces:
            continue
        source = profiles.local(key, owned=True)
        new = faces[key] = uuid.uuid4().hex
        target = folder / new
        target.mkdir(mode=0o700)
        catalog._portrait(target, source, new, person["name"])
        manifest = target / "manifest.json"
        state = profiles.read(manifest)
        state.pop("shared", None)
        state.update(character=new, delivery=receipt)
        manifest.write_text(json.dumps(state))
    return images, faces


def _distinct(name, rows, limit):
    taken = {catalog._words(row["name"]) for row in rows}
    taken.add("avatar")
    value = name
    n = 1
    while catalog._words(value) in taken:
        suffix = " copy" if n == 1 else f" copy {n}"
        value = name[: limit - len(suffix)].rstrip() + suffix
        n += 1
    return value


def _persona(db, name, person):
    import home

    # Brand new identity. Even the source's permissions and free text stay behind.
    item = {
        "name": _distinct(name, personas._latest(db), 48),
        "id": uuid.uuid4().hex,
        "parent": "main",
        "revision": 1,
        "archived": False,
        "profile": person["profile"],
        "voice": person["voice"],
        "personality": home.DEFAULT_PERSONALITY,
        "memory": False,
        "manage": False,
        "changes": False,
        "action": "create",
        "updated": datetime.now(UTC).isoformat(),
    }
    db.execute("INSERT INTO versions VALUES (?,1,?)", (item["id"], json.dumps(item)))


def _publish(db, selection, images, faces):
    name, photo, people = selection
    ids = {
        old: library.add(raw, title, kind, transaction=db, garment=mode)["id"]
        for old, (raw, mode, title, kind) in images.items()
    }
    for person in people:
        person["profile"] = faces[person["profile"]]
        if person.get("wardrobe"):
            person["wardrobe"] = ids[person["wardrobe"]]
    if photo:
        couples.create_in(
            db, _distinct(name, couples.latest(db), 80), ids[photo], people
        )
    else:
        _persona(db, name, people[0])


def send(request):
    target = _recipient(request)
    sender = accounts.current()
    selection = _selection(request)
    # A retry cannot create a second copy, even after restart or a lost response.
    key = hashlib.sha256(
        json.dumps(
            [sender.key, request["kind"], request["id"], request["revision"]]
        ).encode()
    ).hexdigest()
    receipt = uuid.uuid4().hex
    with accounts.scope(target), closing(personas._store()) as db:
        couples.ensure(db)
        db.execute(
            "CREATE TABLE IF NOT EXISTS deliveries (id TEXT PRIMARY KEY, source TEXT UNIQUE NOT NULL)"
        )
        if db.execute("SELECT 1 FROM deliveries WHERE source=?", (key,)).fetchone():
            raise AlreadySent
        with library._db() as photos:
            path = photos.execute("PRAGMA database_list").fetchone()[2]
        db.execute("ATTACH DATABASE ? AS media", (path,))
        # SQLite's multi-file commit uses rollback journals on these two files.
        for schema in ("main", "media"):
            if db.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0] != "delete":
                raise ValueError("Private copy storage unavailable.")
        with tempfile.TemporaryDirectory(dir=target.root / "data") as tmp:
            folder = Path(tmp)
            with accounts.scope(sender):
                images, faces = _stage(selection, folder, receipt)
                if _selection(request) != selection:
                    raise ValueError(_FAILED)
            moved = []
            try:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    if not db.execute(
                        "INSERT OR IGNORE INTO deliveries VALUES (?,?)", (receipt, key)
                    ).rowcount:
                        raise AlreadySent
                    _publish(db, selection, images, faces)
                    for child in folder.iterdir():
                        moved.append(child.rename(profiles.root() / child.name))
            except Exception:
                # Even on abrupt process exit, uncommitted folders are inaccessible.
                for child in moved:
                    shutil.rmtree(child, ignore_errors=True)
                raise
    return {"ok": True}


def install(app, host, notify=None):
    pending = asyncio.Lock()

    async def handle(req):
        if (
            accounts.current().demo
            or req.host != host
            or req.headers.get("Origin") != "http://" + host
            or req.content_type != "application/json"
        ):
            raise web.HTTPForbidden()
        try:
            request = json.loads(await library._read(req, 4096))
            async with pending:
                target = _recipient(request)
                result = await asyncio.to_thread(send, request)
            if notify:
                await notify(target.key)
            return web.json_response(result, headers=library.HEADERS)
        except AlreadySent:
            message = "You already sent this version to that account."
        except (ValueError, TypeError, KeyError, RecursionError, struct.error):
            message = _FAILED
        except (OSError, sqlite3.Error):
            message = "Could not save the private copy. Try again later."
        return web.json_response(
            {"error": message}, status=400, headers=library.HEADERS
        )

    app.router.add_post("/share", handle)
