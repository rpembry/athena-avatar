"""A private couple is a named full-body scene with two validated speakers."""

from __future__ import annotations

import json
import sqlite3
import unicodedata
import uuid
from contextlib import closing
from datetime import UTC, datetime

import accounts
import body
import catalog
import library
import personas
from aiohttp import web

_INVALID = "Choose an available couple in My avatars."


def ensure(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS couples (id TEXT NOT NULL, revision INTEGER NOT NULL, "
        "snapshot TEXT NOT NULL, PRIMARY KEY(id,revision))"
    )


def latest(db):
    rows = db.execute(
        "SELECT snapshot FROM couples JOIN "
        "(SELECT id,max(revision) revision FROM couples GROUP BY id) USING(id,revision) "
        "ORDER BY couples.rowid DESC"
    )
    return [json.loads(row[0]) for row in rows]


def spoken_entries():
    if accounts.current().demo:
        return []
    with closing(personas._store()) as db:
        ensure(db)
        return [(p["id"], "couple", p["name"], False) for p in latest(db)]


def _available(row):
    try:
        scene = body.validate(row["scene"])
    except (KeyError, TypeError, ValueError, OSError):
        # Never expose a hidden dependency through a saved setup.
        scene = None
    return dict(row, scene=scene, available=scene is not None)


def _read(db, key):
    if (
        not isinstance(key, str)
        or not personas._KEY.fullmatch(key)
        or key in catalog.hidden()
    ):
        raise ValueError(_INVALID)
    found = db.execute(
        "SELECT snapshot FROM couples WHERE id=? ORDER BY revision DESC LIMIT 1", (key,)
    ).fetchone()
    if not found:
        raise ValueError(_INVALID)
    return json.loads(found[0])


def get(key):
    with closing(personas._store()) as db:
        ensure(db)
        row = _available(_read(db, key))
        if not row["available"]:
            raise ValueError(_INVALID)
        return row


def collection():
    with closing(personas._store()) as db:
        ensure(db)
        hidden = catalog.hidden()
        return {
            "items": [_available(row) for row in latest(db) if row["id"] not in hidden]
        }


def _save(db, key, revision, name, scene):
    if not isinstance(name, str):
        raise ValueError("Name this couple.")
    name = unicodedata.normalize("NFC", name.strip())
    if not name.isprintable() or len(name) > 80 or not catalog._words(name):
        raise ValueError("Use a couple name with up to 80 characters.")
    if any(
        p["id"] != key and catalog._words(p["name"]) == catalog._words(name)
        for p in latest(db)
    ):
        raise ValueError("That couple name is taken. Choose a different name.")
    row = dict(
        id=key,
        revision=revision,
        name=name,
        scene=scene,
        updated=datetime.now(UTC).isoformat(),
    )
    db.execute("INSERT INTO couples VALUES (?,?,?)", (key, revision, json.dumps(row)))
    return dict(row, available=True)


def create_in(db, name, photo, slots):
    """Only for prevalidated scenes, including private copies staged in the same transaction."""
    return _save(
        db, uuid.uuid4().hex, 1, name, dict(photo=photo, confirm=True, slots=slots)
    )


def change(payload):
    if not isinstance(payload, dict) or payload.get("action") not in ("create", "edit"):
        raise ValueError("Choose a couple to create or edit.")
    edit = payload["action"] == "edit"
    expected = {"action", "name", "scene"}
    if edit:
        expected.update(("id", "revision"))
    if set(payload) != expected:
        raise ValueError("Check the couple details.")
    with closing(personas._store()) as db, db:
        ensure(db)
        db.execute("BEGIN IMMEDIATE")
        scene = body.validate(payload["scene"])
        if len(scene["slots"]) != 2 or any(
            "persona" not in slot and "voice" not in slot for slot in scene["slots"]
        ):
            raise ValueError("Choose two speakers, each with a face and a voice.")
        if edit:
            prior = _read(db, payload["id"])
            if (
                type(payload["revision"]) is not int
                or payload["revision"] != prior["revision"]
            ):
                raise ValueError("This couple changed. Reopen it before saving.")
            return _save(db, prior["id"], prior["revision"] + 1, payload["name"], scene)
        return create_in(db, payload["name"], scene["photo"], scene["slots"])


def install(app, host):
    async def handle(req):
        if accounts.current().demo or req.host != host:
            raise web.HTTPForbidden()
        try:
            if req.method == "POST":
                if (
                    req.headers.get("Origin") != "http://" + host
                    or req.content_type != "application/json"
                ):
                    raise web.HTTPForbidden()
                item = change(json.loads(await library._read(req, 16384)))
                return web.json_response(
                    dict(collection(), item=item), headers=library.HEADERS
                )
            return web.json_response(collection(), headers=library.HEADERS)
        except (sqlite3.Error, OSError):
            message, code = "Private couple storage unavailable.", 503
        except (
            TypeError,
            KeyError,
            UnicodeError,
            json.JSONDecodeError,
            RecursionError,
        ):
            message, code = "Check the couple details.", 400
        except ValueError as exc:
            message, code = str(exc), 400
        return web.json_response(
            {"error": message}, status=code, headers=library.HEADERS
        )

    app.router.add_get("/couples", handle)
    app.router.add_post("/couples", handle)
