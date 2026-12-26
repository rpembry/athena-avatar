"""Local account routing. Only the authenticated gateway reaches the private socket."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
import json
import os
import re
import secrets

HERE = Path(__file__).resolve().parent
SHARED = HERE / "data" / "shared-catalog"
SOCKET = HERE / "data" / "access" / "studio.sock"
DIRECTORY = HERE / "data" / "access" / "accounts.json"
_USER = ContextVar("studio_account")
_users = {}
_demos = {}
_emails = {}


def email_for(key):
    """Resolve an exact recipient internally. No account directory is sent to browsers."""
    return _emails.get(key)


@dataclass(frozen=True)
class Account:
    key: str
    root: Path
    admin: bool = False
    legacy: bool = False
    demo: bool = False
    paid: bool = False
    token: str = ""
    preview: bool = False


def current():
    # No owner fallback on missing middleware or detached tasks.
    return _USER.get()


@contextmanager
def scope(account):
    token = _USER.set(account)
    try:
        yield account
    finally:
        _USER.reset(token)


def all_users():
    return tuple(_users.values())


def _private(path):
    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_uid != os.getuid()
        or path.stat().st_mode & 0o077
    ):
        raise ValueError("Use an owner-only regular file.")


def directory(path=DIRECTORY):
    """Explicit grants only. The reserved owner key requires its own explicit grant."""
    if not path.exists():
        return []
    _private(path)
    rows = json.loads(path.read_text())["users"]
    if not isinstance(rows, list):
        raise ValueError("Invalid account registry.")
    unique = {k: set() for k in ("email", "key", "subject")}
    for r in rows:
        if (
            not isinstance(r, dict)
            or set(r) - {"email", "key", "subject", "admin", "paid"}
            or not re.fullmatch("owner|[0-9a-f]{32}", r["key"])
            or not re.fullmatch(r"[^@\s,<>]+@[^@\s,<>]+", r["email"])
            or not isinstance(r["subject"], str)
            or not r["subject"].strip()
            or any(type(r.get(k, False)) is not bool for k in ("paid", "admin"))
        ):
            raise ValueError("Invalid account grant.")
        r["email"] = r["email"].casefold()
        for k, seen in unique.items():
            if r[k] in seen:
                raise ValueError("Duplicate account grant.")
            seen.add(r[k])
    return rows


def _dir(folder, *, inside=False):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (
        folder.is_symlink()
        or folder.stat().st_uid != os.getuid()
        or (not inside and folder.stat().st_mode & 0o077)
    ):
        raise ValueError("Use an owner-only studio directory.")


def _new(root, key, **flags):
    for folder in (
        "data",
        "vault",
        "vault/artifacts",
        "data/portraits",
        "data/library",
    ):
        _dir(root / folder, inside="/" in folder)
    note = root / "vault/memories.md"
    if not note.exists():
        with note.open("x") as f:
            f.write("# Memories\n\n")
    marker = root / "data/scope-id"
    if not marker.exists():
        with marker.open("x") as f:
            f.write(secrets.token_hex(16))
    _private(marker)
    token = marker.read_text()
    if not re.fullmatch("[a-f0-9]{32}", token):
        raise ValueError("Invalid account namespace.")
    return Account(key, root, token=token, **flags)


def configure(root=HERE, entries=None):
    global SHARED
    SHARED = root / "data/shared-catalog"
    _dir(root / "data")
    _dir(root / "data/access")
    _dir(root / "data/users")
    if entries is None:
        entries = directory(root / "data/access/accounts.json")
    if not entries:
        raise ValueError("Configure the gateway and account grants or run preview.py.")
    pin_grants(entries, root)
    users = {}
    for entry in entries:
        key = entry["key"]
        legacy = key == "owner"
        home = root if legacy else root / "data/users" / key
        if not legacy:
            _dir(home)
        users[key] = _new(
            home, key, legacy=legacy, admin=entry.get("admin", False), paid=entry.get("paid", False)
        )
    if len({v.token for v in users.values()}) != len(users):
        raise ValueError("Duplicate account namespace.")
    _emails.clear()
    _emails.update({r["key"]: r["email"].casefold() for r in entries})
    _users.clear()
    _users.update(users)
    _demos.clear()
    for key in users:
        # No routes in the demo read or write a working user directory.
        _demos[key] = Account(
            "demo-" + key,
            root / "data/access/empty" / key,
            demo=True,
            token=secrets.token_hex(16),
        )


def resolve(key, token=None, *, demo=False):
    user = _users.get(key)
    if user is None:
        return None
    if token is None:
        return _demos[key] if demo else user
    for item in (user, _demos[key]):
        if item.token == token:
            return item
    return None


def pin_grants(entries, root=HERE):
    """Reject reassignment, including after an entry is removed and re-added."""
    import hashlib

    folder = root / "data/access"
    bindings = {}
    for row in entries:
        key = row["key"]
        if not re.fullmatch("owner|[a-f0-9]{32}", key) or key in bindings:
            raise ValueError("Invalid account assignment.")
        bindings[key] = (row["email"].casefold(), row["subject"])
    for key, claim in bindings.items():
        marker = folder / ("grant-" + key)
        fingerprint = hashlib.sha256(
            json.dumps(claim).encode()
        ).hexdigest()
        if not marker.exists():
            home = root if key == "owner" else root / "data/users" / key
            if (home / "data/scope-id").exists():
                raise ValueError("Existing data needs manual ownership review.")
            with marker.open("x") as f:
                f.write(fingerprint)
        _private(marker)
        if marker.read_text() != fingerprint:
            raise ValueError("Stored ownership differs. Review the account registry.")
