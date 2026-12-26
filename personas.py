"""Per-account avatar identities. Render profiles are references, not identities."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime

import accounts
import catalog
import profiles
from aiohttp import web
from deployment import setting
from dialogue import VOICES

_KEY = re.compile("[a-f0-9]{32}")
_EDIT = {"name", "profile", "voice", "personality", "memory", "manage", "changes"}
_CURRENT = ContextVar("avatar_identity", default=None)
_HEADERS = {"Cache-Control": "private, no-store"}
_INVALID = "Choose an available avatar in your collection."


def _store():
    account = accounts.current()
    if account.demo:
        raise ValueError(_INVALID)
    path = account.root / "data" / "personas.sqlite3"
    if path.is_symlink():
        raise ValueError("Avatar storage unavailable.")
    db = sqlite3.connect(path, timeout=3)
    db.execute(
        "CREATE TABLE IF NOT EXISTS versions (id TEXT NOT NULL, revision INTEGER NOT NULL, "
        "snapshot TEXT NOT NULL, PRIMARY KEY(id, revision))"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS policy (singleton INTEGER PRIMARY KEY CHECK (singleton=1), "
        "scope TEXT NOT NULL, generation INTEGER NOT NULL)"
    )
    return db


def _policy(db):
    return db.execute("SELECT scope, generation FROM policy").fetchone() or (
        "individual",
        0,
    )


def _current_policy():
    if accounts.current().demo:
        return "individual", 0
    with closing(_store()) as db:
        return _policy(db)


def scope():
    return _current_policy()[0]


def generation():
    return _current_policy()[1]


def _main():
    import home

    _, base, _ = home._settings("avatar")
    voice = setting("realtime_voice", "marin")
    return dict(
        id="main",
        parent=None,
        name="Avatar",
        profile="avatar",
        voice=voice if voice in VOICES else "marin",
        revision=1,
        archived=False,
        available=True,
        updated=None,
        action="main",
        **{key: base[key] for key in ("memory", "manage", "changes", "personality")},
    )


def _defaults(main):
    import home

    # Never clone free text, conversations, provider settings or notes.
    return dict(
        personality=home.DEFAULT_PERSONALITY,
        **{k: main[k] for k in ("profile", "voice", "memory", "manage", "changes")},
    )


def _latest(db):
    rows = db.execute(
        "SELECT snapshot FROM versions JOIN "
        "(SELECT id, max(revision) revision FROM versions GROUP BY id) USING(id, revision) "
        "ORDER BY versions.rowid"
    )
    return [json.loads(r[0]) for r in rows]


def spoken_entries():
    """Private inventory for exact-name matching, never a listing endpoint."""
    if accounts.current().demo:
        return []
    with closing(_store()) as db:
        return [
            (p["id"], "persona", p["name"], False)
            for p in _latest(db)
            if not p["archived"]
        ]


def _require(db, key):
    if not isinstance(key, str) or not _KEY.fullmatch(key) or key in catalog.hidden():
        raise ValueError(_INVALID)
    row = db.execute(
        "SELECT snapshot FROM versions WHERE id=? ORDER BY revision DESC LIMIT 1",
        (key,),
    ).fetchone()
    if not row:
        raise ValueError(_INVALID)
    return json.loads(row[0])


def _resolve(p, cache):
    key = p["profile"]
    if key not in cache:
        try:
            profiles.data_dir(key)
        except (KeyError, OSError, TypeError, ValueError):
            cache[key] = False
        else:
            cache[key] = True
    # A withdrawn or hidden face cannot be reselected from an older revision.
    return dict(
        p, available=cache[key] and not p["archived"], profile=key if cache[key] else ""
    )


def get(key):
    if key == "main":
        return _main()
    with closing(_store()) as db:
        p = _resolve(_require(db, key), {})
    if not p["available"]:
        raise ValueError(_INVALID)
    return p


def _snapshot(db):
    scope_name, serial = _policy(db)
    main = _main()
    cache = {}
    hidden = catalog.hidden()
    return dict(
        items=[main]
        + [_resolve(p, cache) for p in _latest(db) if p["id"] not in hidden],
        defaults=_defaults(main),
        scope=scope_name,
        generation=serial,
    )


def collection():
    with closing(_store()) as db:
        return _snapshot(db)


def history(key):
    with closing(_store()) as db:
        _require(db, key)
        cache = {}
        return [
            _resolve(json.loads(raw), cache)
            for (raw,) in db.execute(
                "SELECT snapshot FROM versions WHERE id=? ORDER BY revision DESC",
                (key,),
            )
        ]


@contextmanager
def use(key):
    """Pin identity and memory policy for the lifetime of a request or turn."""
    row = get(key)
    mode, serial = _current_policy()
    token = _CURRENT.set((accounts.current(), row, mode, serial))
    try:
        yield dict(row)
    finally:
        _CURRENT.reset(token)


def active():
    pinned = _CURRENT.get()
    if pinned is None:
        return None
    account, row, mode, serial = pinned
    if account != accounts.current() or _current_policy() != (mode, serial):
        raise ValueError("The memory setting changed. Start a new turn.")
    if row["id"] != "main" and get(row["id"])["revision"] != row["revision"]:
        raise ValueError("The avatar changed. Start a new turn.")
    return dict(row)


def memory_location():
    """Each scope has a separate file. Nothing is moved or merged on switch."""
    account = accounts.current()
    if account.demo:
        raise ValueError(_INVALID)
    row = active()
    key = row["id"] if row else "main"
    mode, serial = _current_policy()
    leaf = "shared" if mode == "shared" else key
    vault = account.root / "vault"
    if leaf != "main":
        for part in ("avatars", leaf):
            vault = vault / part
            if vault.is_symlink():
                raise ValueError("Memory storage unavailable.")
            vault.mkdir(mode=0o700, exist_ok=True)
    path = vault / "memories.md"
    if path.is_symlink():
        raise ValueError("Memory storage unavailable.")
    if not path.exists():
        with path.open("x") as stream:
            stream.write("# Memories\n\n")
    return path, key, mode, serial


def _check(p, db):
    import body

    p["name"] = body._name(p.get("name"))[0]
    title = catalog._words(p["name"])
    if title in {"avatar", "all", "everything", "this", "that", "it"} or any(
        other["id"] != p["id"] and catalog._words(other["name"]) == title
        for other in _latest(db)
    ):
        raise ValueError("Use a distinct avatar name.")
    if p["voice"] not in VOICES:
        raise ValueError("Choose a supported voice.")
    if any(type(p[k]) is not bool for k in ("memory", "manage", "changes")):
        raise ValueError("Check avatar preferences.")
    text = p["personality"]
    if not isinstance(text, str) or len(text) > 1200 or "\x00" in text:
        raise ValueError("Use up to 1,200 characters for personality.")
    profiles.data_dir(p["profile"])


def change(payload):
    if not isinstance(payload, dict):
        raise ValueError("Invalid avatar request.")
    data = dict(payload)
    action = data.pop("action", None)
    with closing(_store()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if action == "memory":
            current, serial = _policy(db)
            choice = data.pop("scope", None)
            check = data.pop("generation", serial)
            if data or choice not in ("individual", "shared"):
                raise ValueError("Choose individual or shared memory.")
            if type(check) is not int or check != serial:
                raise ValueError("Memory settings changed. Refresh before editing.")
            if current != choice:
                db.execute(
                    "INSERT OR REPLACE INTO policy VALUES (1, ?, ?)",
                    (choice, serial + 1),
                )
            return _snapshot(db)
        if action == "create":
            p = dict(
                id=uuid.uuid4().hex,
                parent="main",
                revision=0,
                archived=False,
                **_defaults(_main()),
            )
        elif action in ("edit", "archive", "restore"):
            p = _require(db, data.pop("id", None))
            revision = data.pop("revision", None)
            if type(revision) is not int or revision != p["revision"]:
                raise ValueError("Avatar changed. Refresh before editing.")
            if p["archived"] != (action == "restore"):
                raise ValueError(_INVALID)
        else:
            raise ValueError("Choose an avatar action.")
        if action in ("archive", "restore"):
            if data:
                raise ValueError("Change one avatar at a time.")
            p["archived"] = action == "archive"
        else:
            if not data or set(data) - _EDIT:
                raise ValueError("Check the avatar details.")
            p.update(data)
            _check(p, db)
        p.update(
            action=action,
            updated=datetime.now(UTC).isoformat(),
            revision=p["revision"] + 1,
        )
        db.execute(
            "INSERT INTO versions VALUES (?,?,?)",
            (p["id"], p["revision"], json.dumps(p)),
        )
        mode, serial = _policy(db)
        db.execute("INSERT OR REPLACE INTO policy VALUES (1, ?, ?)", (mode, serial + 1))
        return dict(_snapshot(db), item=_resolve(p, {}))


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
                import library

                data = json.loads(await library._read(req, 16_384))
                result = change(data)
            elif "key" in req.match_info:
                result = {"items": history(req.match_info["key"])}
            else:
                result = collection()
            return web.json_response(result, headers=_HEADERS)
        except (OSError, sqlite3.Error):
            return web.json_response(
                {"error": "Private avatar storage is unavailable."},
                status=503,
                headers=_HEADERS,
            )
        except (
            TypeError,
            KeyError,
            UnicodeError,
            json.JSONDecodeError,
            RecursionError,
        ):
            return web.json_response(
                {"error": "Check the avatar request."}, status=400, headers=_HEADERS
            )
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400, headers=_HEADERS)

    app.router.add_get("/personas", handle)
    app.router.add_post("/personas", handle)
    app.router.add_get("/personas/{key}/history", handle)
