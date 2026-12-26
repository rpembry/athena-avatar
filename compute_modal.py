"""Optional, explicitly approved GPU calibration through one deployed Function.

No SDK import, credential lookup, provider probe or billing action on discovery.
This module only submits a validated versioned packet. The profile manager owns
the durable result cache and must never resubmit a job during crash recovery.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from importlib import metadata
from pathlib import Path

from deployment import setting
from fitting.contract import CLOUD, NBYTES, RECEIPTS

# Integer cents, not an account balance or a promise about provider billing.
JOB_CENTS = 10
LEDGER = Path(__file__).resolve().parent / "data" / "compute-modal.sqlite3"
SIZES = {
    "field.f16": (190 * 200704 * 2,) * 2,
    "norm.f32": (190 * 14464 * 4,) * 2,
    "idle.bin": (96 * 132, 96 * 800004),
}
_BACKGROUND = set()


def _usd(cents):
    return f"{cents // 100}.{cents % 100:02}"


def _config():
    if setting("modal_enabled", False) is not True:
        raise ValueError("Modal is off. A private deployment and budget are required.")
    dest = tuple(setting("modal_" + k, "") for k in ("app", "function", "environment"))
    version = setting("modal_version", None)
    if (
        any(
            type(v) is not str or not re.fullmatch("[a-zA-Z0-9_-]{1,64}", v)
            for v in dest
        )
        or type(version) is not int
        or version < 1
    ):
        raise ValueError(
            "Configure the Modal app, function, environment and published version."
        )
    limit = setting("modal_budget_usd", "0.00")
    if type(limit) is not str or not re.fullmatch(
        r"(?:0|[1-9][0-9]{0,6})[.][0-9]{2}", limit
    ):
        raise ValueError(
            "Set the private Modal budget in dollars with two decimal places."
        )
    cents = int(limit.replace(".", ""))
    if cents < JOB_CENTS:
        raise ValueError("No Modal compute budget is enabled.")
    return (*dest, version, cents)


def _check_sdk():
    # Metadata only. The SDK may initialize a client or load user settings on import.
    try:
        version = metadata.version("modal")
    except metadata.PackageNotFoundError:
        version = ""
    release = re.fullmatch(r"1[.]([0-9]+)[.][0-9]+(?:[.]post[0-9]+)?", version)
    if not release or int(release[1]) < 7:
        raise ValueError(
            "An optional Modal SDK with non-pickle inputs is required (1.7 or later, below 2)."
        )
    if os.environ.get("MODAL_ALLOW_PICKLE") != "0":
        raise ValueError("Set MODAL_ALLOW_PICKLE=0 before starting the application.")


def _counts(db):
    return db.execute(
        "SELECT count(*),coalesce(sum(cents),0),"
        "coalesce(sum(state!='complete'),0) FROM reservations"
    ).fetchone()


def status():
    """Local readiness only. No API call or assertion of available credits."""
    info = {
        "configured": False,
        "available": False,
        "provider_verified": False,
        "budget_usd": _usd(JOB_CENTS),
        "total_usd": "0.00",
        "reserved_usd": "0.00",
        "remaining_usd": "0.00",
        "jobs": 0,
        "unconfirmed": 0,
    }
    try:
        *_, limit = _config()
        info.update(configured=True, total_usd=_usd(limit))
        count = spent = unconfirmed = 0
        if LEDGER.is_symlink():
            raise ValueError("Check the private Modal compute ledger.")
        if LEDGER.exists():
            with closing(
                sqlite3.connect(LEDGER.as_uri() + "?mode=ro", uri=True, timeout=0.25)
            ) as db:
                count, spent, unconfirmed = _counts(db)
        info.update(
            jobs=count,
            unconfirmed=unconfirmed,
            reserved_usd=_usd(spent),
            remaining_usd=_usd(max(0, limit - spent)),
        )
        if spent + JOB_CENTS > limit:
            raise ValueError("The local Modal compute budget is exhausted.")
        _check_sdk()
        info.update(
            available=True,
            reason="Configured locally. Remote access and credits are unverified.",
        )
    except ValueError as exc:
        info["reason"] = (
            str(exc)
            if not isinstance(exc, json.JSONDecodeError)
            else "Check the private deployment file."
        )
    except (OSError, sqlite3.Error):
        info["reason"] = (
            "Cannot verify the private Modal compute ledger or configuration."
        )
    return info


def require_consent(headers):
    """Called only for a fresh user submission, never for cache reads."""
    if headers.get("X-Modal-Consent") != "yes" or headers.get(
        "X-Modal-Budget-USD"
    ) != _usd(JOB_CENTS):
        raise ValueError(
            "Review the transfer and confirm the displayed Modal job budget first."
        )
    info = status()
    if not info["available"]:
        raise ValueError(info["reason"])
    return info["budget_usd"]


def _reserve(job, limit):
    # One database transaction covers both the aggregate cap and replay check,
    # across parallel requests and server processes. Nothing is sent until commit.
    LEDGER.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if LEDGER.is_symlink():
        raise RuntimeError("Unsafe Modal ledger path.")
    try:
        os.close(os.open(LEDGER, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except FileExistsError:
        pass
    with closing(sqlite3.connect(LEDGER, timeout=2)) as db, db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS reservations(
            job TEXT PRIMARY KEY, started INTEGER NOT NULL,
            cents INTEGER NOT NULL CHECK(cents>0), state TEXT NOT NULL)""")
        if db.execute("SELECT 1 FROM reservations WHERE job=?", (job,)).fetchone():
            raise RuntimeError("This job already has a reservation. No resubmission.")
        if _counts(db)[1] + JOB_CENTS > limit:
            raise RuntimeError("The local Modal compute budget is exhausted.")
        db.execute(
            "INSERT INTO reservations VALUES (?,?,?,'pending')",
            (job, int(time.time()), JOB_CENTS),
        )


def _finish(job, state):
    # Never auto-refund, even on auth failure, timeout, cancellation or an
    # uncertain network outcome. No packet, filename, credentials or RPC details.
    with (
        closing(
            sqlite3.connect(LEDGER.as_uri() + "?mode=rw", uri=True, timeout=2)
        ) as db,
        db,
    ):
        db.execute("UPDATE reservations SET state=? WHERE job=?", (state, job))


def _request(payload):
    if (
        type(payload) is not dict
        or set(payload) != {"version", "controls.f32", "request.json"}
        or type(payload["version"]) is not int
        or payload["version"] != 1
        or type(payload["controls.f32"]) is not bytes
        or len(payload["controls.f32"]) != NBYTES
        or type(payload["request.json"]) is not bytes
        or len(payload["request.json"]) > 512
    ):
        raise ValueError("Invalid calibration input.")
    data = payload["controls.f32"]
    fingerprint = hashlib.sha256(data).hexdigest()
    manifest = {"input": fingerprint}
    if json.loads(payload["request.json"]) != manifest:
        raise ValueError("Calibration input mismatch.")
    # Canonicalize rather than forwarding arbitrary JSON bytes.
    return {
        "version": 1,
        "controls.f32": data,
        "request.json": json.dumps(manifest).encode(),
    }, fingerprint


def _result(result, fingerprint):
    if (
        type(result) is not dict
        or set(result) != {"version", "done.json", *SIZES}
        or type(result["version"]) is not int
        or result["version"] != 1
        or type(result["done.json"]) is not bytes
        or len(result["done.json"]) > 4096
    ):
        raise ValueError("Invalid calibration output.")
    meta = json.loads(result["done.json"])
    if (
        type(meta) is not dict
        or set(meta) != {"input", "seconds", "backend", "sha256"}
        or meta["input"] != fingerprint
        or meta["backend"] != RECEIPTS[CLOUD]
        or type(meta["seconds"]) not in (int, float)
        or not 0 < meta["seconds"] <= 150
        or type(meta["sha256"]) is not dict
        or set(meta["sha256"]) != set(SIZES)
    ):
        raise ValueError("Unexpected calibration receipt.")
    for name, (lo, hi) in SIZES.items():
        raw = result[name]
        if (
            type(raw) is not bytes
            or not lo <= len(raw) <= hi
            or hashlib.sha256(raw).hexdigest() != meta["sha256"][name]
        ):
            raise ValueError("Invalid calibration output.")
    return result


def _track(coro):
    """Preserve outstanding SDK operations if the HTTP request is cancelled."""
    task = asyncio.ensure_future(coro)
    _BACKGROUND.add(task)

    def done(future):
        _BACKGROUND.discard(future)
        if not future.cancelled():
            future.exception()

    task.add_done_callback(done)
    return task


async def _stop(submission):
    # A late spawn response may arrive after the caller goes away. Keep trying
    # to cancel that specific function call without terminating other jobs.
    try:
        call = await asyncio.shield(submission)
        async with asyncio.timeout(6):
            await call.cancel.aio()
    except Exception:  # noqa: BLE001 -- A lost receipt does not authorize another invocation.
        return


async def run(job_id, payload, timeout=255, *, consent=False, budget_usd=None):
    """One opt-in GPU call. No fallback, application retry or credential discovery."""
    if consent is not True or budget_usd != _usd(JOB_CENTS):
        raise RuntimeError(
            "Explicit approval for this Modal job and budget is required."
        )
    if type(job_id) is not str or not re.fullmatch("[a-f0-9]{32}", job_id):
        raise RuntimeError("Invalid job ID.")
    if type(timeout) not in (int, float) or not 0 < timeout <= 255:
        raise RuntimeError("Invalid Modal job timeout.")
    try:
        app, name, env, version, limit = _config()
        _check_sdk()
        packet, digest = _request(payload)
    except (ValueError, RecursionError, OSError):
        raise RuntimeError(
            "Check the local Modal deployment, budget and input."
        ) from None

    try:
        _reserve(job_id, limit)
    except (OSError, sqlite3.Error):
        raise RuntimeError("Cannot reserve the Modal compute budget.") from None

    state = "failed"
    submission = None
    try:
        import modal

        async with asyncio.timeout(timeout):
            function = modal.Function.from_name(
                app, name, environment_name=env, version=version
            )
            submission = _track(function.spawn.aio(packet))
            call = await asyncio.shield(submission)
            # get.aio itself is not cancellation-safe. Keep it shielded and use
            # the explicit remote cancellation mechanism if the caller stops.
            result = await asyncio.shield(_track(call.get.aio(timeout=timeout)))
            submission = None
            validated = await asyncio.to_thread(_result, result, digest)
            state = "complete"
            return validated
    except asyncio.CancelledError:
        state = "cancelled"
        raise
    except TimeoutError:
        state = "timeout"
        raise TimeoutError(
            "Modal timed out. Its budget reservation remains in place."
        ) from None
    except Exception:  # noqa: BLE001 -- Do not expose remote exceptions, identifiers or payloads.
        raise RuntimeError(
            "Modal calibration failed. Its budget reservation remains in place."
        ) from None
    finally:
        if submission is not None:
            stop = _track(_stop(submission))
            await asyncio.wait((stop,), timeout=3)
        try:
            _finish(job_id, state)
        except (OSError, sqlite3.Error):
            # The original reservation stays pending and still consumes budget.
            pass
