"""Local portrait registry and bounded, data-only rendering jobs."""

import asyncio
import copy
import hashlib
import io
import json
import re
import secrets
import shutil
import struct
import sys
import time
from contextlib import suppress
from pathlib import Path

import accounts
import catalog
import library
import numpy as np
from aiohttp import web
from fitting import dispatch
from fitting.contract import (
    CLOUD,
    HOST,
    LABELS,
    RECEIPTS,
    SHARED,
    digest,
    exchange_root,
    fit_timeout,
    write_json,
)
from PIL import Image

D = exchange_root()

HERE = Path(__file__).resolve().parent

LIMIT = 12 * 1024 * 1024
KEY = re.compile("[0-9a-f]{32}")
HOURS = 24 * 3600
POLL = 3
ACTIVE = ("preparing", "waiting", "fitting")
ASSETS = (
    "geometry.json",
    "field.npy",
    "normalization.npy",
    "identity.npz",
    "bind.npz",
    "portrait.jpg",
    "rest.jpg",
    "idle.bin",
)
FAILURES = {
    "format": "Upload a single still JPEG, PNG or WebP, at least 256 pixels on each side and up to 24 megapixels.",
    "faces": "This fit needs one visible face. For a photo of two people, open a two-speaker scene and prepare each face separately.",
    "small": "This earlier fit stopped at a small face. Retry to check the original at full resolution. Fine details may look softer.",
    "detail": "The original lacks enough clear facial detail for a reliable fit. Choose a closer photo or reuse a prepared face in Full body.",
    "angle": "Try a portrait facing the camera.",
    "timeout": "{label} reached the time limit. Review the fit before retrying.",
    "fit": "{label} could not finish this fit. Check the selected backend before retrying.",
    "expired": "This job expired. Check {label} before retrying.",
    "transfer": "The fit did not pass validation. Please try another upload.",
    "worker": "Waiting for {label} to come online.",
    "waiting": "Waiting for a free GPU on {label}.",
    "share": "Waiting for the {label} exchange.",
    "preparing": "Finding the face and mapping its expression controls.",
    "fitting": "Fitting speech and expressions on {label}.",
    "ready": "Ready for conversation.",
    "cancelled": "Cancelled. Any late results will be discarded.",
    "interrupted": "The fit was interrupted. Review and approve a retry.",
    "incomplete": "Some local files are missing. Retry the fit to restore them.",
}


def read(path, limit=4096):
    if path.is_symlink() or path.stat().st_size > limit:
        raise ValueError("Invalid receipt")
    with path.open() as f:
        return json.load(f)


def root():
    folder = accounts.current().root / "data" / "portraits"
    if folder.is_symlink():
        raise ValueError("Invalid private portrait folder")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def _manifest(folder):
    state = read(folder / "manifest.json")
    if "delivery" in state:
        # Files are staged before the SQLite transaction commits. A failed or
        # interrupted delivery must never surface through listing or direct URLs.
        from sharing import require_delivery

        require_delivery(state["delivery"])
    return state


def local(key, *, owned=False):
    if accounts.current().demo:
        raise ValueError("Unknown portrait")
    if not isinstance(key, str) or not KEY.fullmatch(key):
        raise ValueError("Invalid portrait ID")
    if key in catalog.hidden():
        raise ValueError("Unknown portrait")
    row = catalog.shared(key)
    if row and (owned or row["kind"] != "profile"):
        raise ValueError("Unknown portrait")
    folder = (accounts.SHARED if row else root()) / key
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError("Unknown portrait")
    _manifest(folder)
    return folder


def inventory(folder):
    sizes = {}
    for name in ASSETS:
        path = folder / name
        if path.is_symlink() or not path.is_file() or not (size := path.stat().st_size):
            raise ValueError("Incomplete portrait")
        sizes[name] = size
    for name, minimum in (
        ("field.npy", 190 * 200704 * 2),
        ("normalization.npy", 190 * 14464 * 4),
    ):
        if not minimum < sizes[name] < minimum + 4096:
            raise ValueError("Invalid render data")
    return sizes


def ready_geometry(folder, state):
    if state["status"] != "ready" or state["id"] != folder.name:
        raise ValueError("Portrait is not ready")
    actual = inventory(folder)
    if state.get("sizes", actual) != actual:
        raise ValueError("Incomplete portrait")
    geometry = read(folder / "geometry.json")
    if (
        len(geometry["matrix"]) != 6
        or not np.isfinite(geometry["matrix"]).all()
        or len(geometry["box"]) != 4
        or not np.isfinite(geometry["box"]).all()
        or not 0 < geometry["width"] <= 1920
        or not 0 < geometry["height"] <= 1920
    ):
        raise ValueError("Invalid portrait geometry")
    result = {k: geometry[k] for k in ("matrix", "box", "width", "height")}
    if geometry.get("detail_limited") is True:
        result["detail_limited"] = True
    return result


def data_dir(key):
    if key == "avatar":
        return HERE / "data"
    p = local(key)
    try:
        ready_geometry(p, read(p / "manifest.json"))
    except (KeyError, TypeError, OSError, ValueError) as e:
        raise ValueError("Portrait is not ready") from e
    return p


def character_for(key):
    """Map a ready render profile to the owner of its personality and memories."""
    if key == "avatar":
        return key
    state = read(data_dir(key) / "manifest.json")
    return "avatar" if state.get("character") == "avatar" else key


def speech_for(speech, key):
    if key == "avatar":
        return speech
    altered = copy.copy(speech)
    with np.load(data_dir(key) / "bind.npz", allow_pickle=False) as b:
        altered.timbre = b["timbre"]
        altered.condition = np.concatenate(
            [
                (b[k] - int(k == "scale")).reshape(-1)
                for k in ("scale", "pitch", "yaw", "roll", "t", "exp")
            ]
        )[None].astype("f")
    return altered


def worker_active():
    try:
        if abs(time.time() - float(read(D / "worker.json")["when"])) < 25:
            return True
        return any(
            0 <= time.time() - f.stat().st_mtime < 25
            and not (f.parent / "done.json").exists()
            for f in (D / "jobs").glob("*/status.json")
        )
    except (KeyError, OSError, TypeError, ValueError):
        return False


def full_length(geometry):
    # Retain the source framing when a relatively small face is high
    # in the image. This is a framing hint, not a limb detector.
    left, top, right, bottom = geometry["box"]
    h = geometry["height"]
    return (right > left and 0 < bottom - top <= 0.24 * h
            and bottom <= 0.48 * h and h - bottom >= 3 * (bottom - top))


def describe(folder):
    state = _manifest(folder)
    key = state["id"]
    if key != folder.name or not KEY.fullmatch(key):
        raise ValueError("Invalid profile")
    result = {k: state[k] for k in ("name", "id", "status", "progress")}
    result.update(
        character="avatar" if state.get("character") == "avatar" else key,
        photo_id=state.get("photo_id", ""),
    )
    if result["photo_id"] and result["photo_id"] in catalog.hidden():
        result["photo_id"] = ""
    if folder.parent == accounts.SHARED:
        result["shared"] = True
    result["backend"] = state.get("backend", SHARED)
    result["message"] = FAILURES[state["message"]].format(
        label=LABELS[result["backend"]]
    )
    if state["status"] == "ready":
        try:
            geometry = ready_geometry(folder, state)
            result.update(
                full_body=full_length(geometry),
                base=f"/profiles/{key}/portrait.jpg",
                rest=f"/profiles/{key}/rest.jpg",
                idle=f"/profiles/{key}/idle.bin",
                seconds=state["seconds"],
                **geometry,
            )
        except (KeyError, TypeError, ValueError, OSError):
            result.update(status="error", progress=0, message=FAILURES["incomplete"])
    result["can_retry"] = result["status"] in ("error", "cancelled") and bool(
        state.get("source_sha256")
    )
    if state.get("message") == "faces" and result["status"] == "error" and result["photo_id"]:
        result["face_error"] = True
    if state["message"] in ("small", "detail") and result["status"] == "error" and result["photo_id"]:
        result["small_face"] = True
        if state["message"] == "detail":
            result["insufficient_detail"] = True
    if result.get("shared"):
        result["backend"] = "shared"
    return result


def profiles(*, include_hidden=False, owned=False):
    if accounts.current().demo:
        return []
    blocked = set() if include_hidden else catalog.hidden()
    result = []
    folders = sorted(root().iterdir(), key=lambda f: f.stat().st_mtime, reverse=True)
    if not owned:
        folders.extend(
            accounts.SHARED / r["id"]
            for r in catalog.inventory()
            if r["kind"] == "profile"
        )
    for f in folders:
        if (
            KEY.fullmatch(f.name)
            and f.name not in blocked
            and not f.is_symlink()
            and (f / "manifest.json").is_file()
        ):
            # One damaged or partially written old entry must not hide the registry.
            with suppress(KeyError, TypeError, ValueError, OSError):
                result.append(describe(f))
    return result


def status(folder, phase, progress, reason=None, **extra):
    f = folder / "manifest.json"
    before = read(f)
    after = dict(
        before, status=phase, progress=progress, message=reason or phase, **extra
    )
    if after != before:
        write_json(f, after)


def job_key(state):
    key = state.get("job", state["id"])
    if not KEY.fullmatch(key):
        raise ValueError("Invalid job")
    return key


def working(folder, state):
    # Legacy in-flight jobs used their profile folder directly.
    path = folder / ("work-" + job_key(state)) if "job" in state else folder
    if path.is_symlink():
        raise ValueError("Invalid working folder")
    return path


def remote(state):
    backend = state.get("backend", SHARED)
    if backend not in LABELS:
        raise ValueError("Invalid computation backend")
    if backend == SHARED:
        path = D / "jobs" / job_key(state)
    else:
        root = accounts.current().root / "data" / "compute"
        if D.absolute() in (root.absolute(), (root / backend).absolute()):
            raise ValueError("Overlapping exchanges")
        for directory in (root, root / backend, root / backend / "jobs"):
            if directory.is_symlink():
                raise ValueError("Invalid private exchange")
            directory.mkdir(mode=0o700, exist_ok=True)
        path = root / backend / "jobs" / job_key(state)
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Invalid job folder")
    if not path.parent.is_dir():
        raise OSError("Share unavailable")
    return path


def retire(folder, state):
    """Persist cleanup separately so a retry never reuses a cancelled GPU job."""
    if not state.get("input"):
        return
    marker = folder / ("retire-" + job_key(state) + ".json")
    if not marker.exists():
        write_json(
            marker,
            dict(
                id=job_key(state),
                input=state["input"],
                backend=state.get("backend", SHARED),
                after=time.time() + fit_timeout(state.get("backend", SHARED)) + 5,
            ),
        )


def discard(marker):
    """Fence late writes, then remove only our own finite set of exchange files."""
    try:
        receipt = read(marker)
        job = remote(receipt)
        req = job / "request.json"
        if not job.exists():
            marker.unlink(missing_ok=True)
            return
        if req.exists() and read(req)["input"] != receipt["input"]:
            return
        if (
            not req.exists()
            and (job / "controls.f32").exists()
            and digest(job / "controls.f32") != receipt["input"]
        ):
            return
        # The deployed Mac monitor skips cancelled requests. Jobs admitted
        # before cancellation may still run until their own process deadline.
        if not (job / "cancel").exists():
            (job / "cancel").touch(mode=0o600, exist_ok=False)
        if (
            req.exists()
            and not (job / "done.json").is_file()
            and not (job / "failed.json").is_file()
            and time.time() < receipt["after"]
        ):
            return
        req.unlink(missing_ok=True)
        for name in (
            "controls.f32",
            "field.f16",
            "norm.f32",
            "idle.bin",
            "status.json",
            "done.json",
            "failed.json",
            "controls.f32.tmp",
            "field.f16.tmp",
            "norm.f32.tmp",
            "idle.bin.tmp",
            "cancel",
        ):
            (job / name).unlink(missing_ok=True)
        with suppress(OSError):
            job.rmdir()
        marker.unlink(missing_ok=True)
    except (KeyError, TypeError, ValueError, OSError):
        pass  # Retry when the share is reachable.


def sweep():
    for marker in root().glob("*/retire-*.json"):
        if KEY.fullmatch(marker.parent.name) and not marker.parent.is_symlink():
            discard(marker)


def transfer(folder, job, sha, stop):
    job.mkdir(mode=0o700, exist_ok=True)
    req = job / "request.json"
    if not req.exists():
        if any((job / f).exists() for f in ("done.json", "failed.json", "cancel")):
            raise ValueError("Old job")
        tmp = job / "controls.f32.tmp"
        tmp.unlink(missing_ok=True)
        with (folder / "controls.f32").open("rb") as src, tmp.open("xb") as dest:
            shutil.copyfileobj(src, dest)
        if digest(tmp) != sha:
            raise ValueError("Transfer failed")
        tmp.replace(job / "controls.f32")
        if not stop.is_set():
            write_json(req, dict(input=sha))
    elif read(req)["input"] != sha:
        raise ValueError("Job collision")


def collect(folder, job, sha, backend=SHARED):
    """Use exact shape, size and provenance checks before any accelerator sees a result."""
    meta = read(job / "done.json")
    if (
        not isinstance(meta, dict)
        or set(meta) != {"input", "backend", "seconds", "sha256"}
        or meta["input"] != sha
        or meta["backend"] != RECEIPTS[backend]
        or type(meta["seconds"]) not in (int, float)
        or not isinstance(meta["sha256"], dict)
        or set(meta["sha256"]) != {"field.f16", "norm.f32", "idle.bin"}
        or not all(
            isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v)
            for v in meta["sha256"].values()
        )
    ):
        raise ValueError("Wrong fit")
    seconds = float(meta["seconds"])
    if not 0 < seconds <= fit_timeout(backend):
        raise ValueError("Invalid duration")
    for name, dtype, shape, dest in [
        ("field.f16", "<f2", (190, 200704), "field.npy"),
        ("norm.f32", "<f4", (190, 14464), "normalization.npy"),
        ("idle.bin", None, None, "idle.bin"),
    ]:
        source = job / name
        expected = int(np.prod(shape)) * np.dtype(dtype).itemsize if dtype else None
        if source.is_symlink() or not source.is_file():
            raise ValueError("Missing fit")
        size = source.stat().st_size
        if size > 80 * 1024 * 1024 or (expected and expected != size):
            raise ValueError("Bad fit size")
        tmp = folder / (name + ".part")
        with source.open("rb") as src, tmp.open("wb") as target:
            remaining = size
            while remaining > 0:
                chunk = src.read(min(remaining, 1024 * 1024))
                if not chunk:
                    raise ValueError("Truncated fit")
                target.write(chunk)
                remaining -= len(chunk)
        if digest(tmp) != meta["sha256"][name]:
            raise ValueError("Wrong fit digest")
        if dtype:
            arr = np.fromfile(tmp, dtype=dtype).reshape(shape)
            if not np.isfinite(arr).all() or float(np.abs(arr).max()) > 1e5:
                raise ValueError("Invalid coefficients")
            np.save(folder / dest, arr, allow_pickle=False)
            tmp.unlink()
        else:
            with tmp.open("rb") as f:
                for i in range(96):
                    n = struct.unpack("<I", f.read(4))[0]
                    if not 128 <= n <= 800000:
                        raise ValueError("Bad frame")
                    blob = f.read(n)
                    if len(blob) != n:
                        raise ValueError("Truncated frame")
                    with Image.open(io.BytesIO(blob)) as im:
                        if im.format != "JPEG" or im.size != (512, 512):
                            raise ValueError("Invalid idle pose")
                        im.load()
                    if i == 0:
                        (folder / "rest.jpg").write_bytes(blob)
                if f.read(1):
                    raise ValueError("Invalid frame count")
            tmp.replace(folder / dest)
    write_json(folder / (backend + ".json"), meta)
    return seconds


def check_remote(work, state, send, stop):
    """Poll an existing receipt. Only the original, live submission may publish."""
    job = remote(state)
    backend = state.get("backend", SHARED)
    req = job / "request.json"
    if send and not stop.is_set():
        transfer(work, job, state["input"], stop)
    if stop.is_set():
        return None
    if not req.is_file():
        return "error", 0, "interrupted"
    if read(req)["input"] != state["input"]:
        raise ValueError("Mismatched job receipt")
    if (job / "cancel").exists():
        return "cancelled", 0, "cancelled"
    if (job / "done.json").is_file():
        return "ready", 100, collect(work, job, state["input"], backend)
    if (job / "failed.json").is_file():
        reason = read(job / "failed.json").get("reason")
        return "error", 0, "timeout" if reason == "timeout" else "fit"
    current = job / "status.json"
    if current.is_file():
        s = read(current)
        if (
            s["status"] == "fitting"
            and abs(time.time() - current.stat().st_mtime) < fit_timeout(backend) + 5
        ):
            return "fitting", max(10, min(98, int(s["progress"]))), "fitting"
    return "waiting", 8, "waiting" if backend != SHARED or worker_active() else "worker"


async def prepare(folder, stop):
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-B",
        str(HERE / "fitting" / "prepare.py"),
        str(folder),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    proc = asyncio.create_task(process.wait())
    cancelled = asyncio.create_task(stop.wait())
    try:
        await asyncio.wait(
            (proc, cancelled), timeout=55, return_when=asyncio.FIRST_COMPLETED
        )
        if proc.done() and proc.result() == 0:
            return None
        if (folder / "rejected.json").exists():
            return read(folder / "rejected.json")["reason"]
        return "format"
    finally:
        cancelled.cancel()
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
        await asyncio.gather(proc, cancelled, return_exceptions=True)
        (folder / "upload").unlink(missing_ok=True)


def forget(work, folder):
    if work == folder:  # Only the known scratch inputs of a legacy job.
        for name in ("controls.f32", "upload"):
            (work / name).unlink(missing_ok=True)
    elif work.is_dir() and not work.is_symlink():
        shutil.rmtree(work)


async def progress(
    folder, state, stop, *, resume=False, budget=None, compute_lock=None
):
    """Only this event loop publishes a profile. Threaded I/O stays in staging."""
    work = working(folder, state)
    send = not resume
    backend = state.get("backend", SHARED)
    driver = None
    try:
        if send:
            reason = await prepare(work, stop)
            if stop.is_set():
                return
            if reason:
                status(folder, "error", 0, reason)
                return
            state["input"] = await asyncio.to_thread(digest, work / "controls.f32")
            if stop.is_set():
                return
            status(folder, "waiting", 7, input=state["input"])
        while not stop.is_set():
            if time.time() - state["created"] > HOURS:
                status(folder, "error", 0, "expired")
                break
            try:
                result = await asyncio.to_thread(check_remote, work, state, send, stop)
            except OSError:
                if backend != SHARED:
                    raise
                result = ("waiting", 7, "share")
            if stop.is_set():
                return
            phase, percent, detail = result
            if backend != SHARED and phase in ACTIVE:
                if resume:
                    # A completed receipt survives restart. Starting a new
                    # computation (including a paid one) needs fresh approval.
                    status(folder, "error", 0, "interrupted")
                    break
                if driver is None:
                    driver = asyncio.create_task(
                        dispatch.drive(remote(state), state, budget, compute_lock, stop)
                    )
                elif driver.done():
                    driver.result()
            if detail != "share":
                send = False
            if phase == "ready":
                sizes = inventory(work)
                ready_geometry(work, dict(id=work.name, status="ready", sizes=sizes))
                if work != folder:
                    for name in (*ASSETS, backend + ".json"):
                        (work / name).replace(folder / name)
                # A complete validated asset set is published by one atomic rename.
                status(folder, "ready", 100, seconds=detail, sizes=sizes)
                break
            status(folder, phase, percent, detail)
            if phase not in ACTIVE:
                break
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(stop.wait(), POLL)
    except Exception:  # noqa: BLE001 -- keep transport and provider details private
        if not stop.is_set():
            status(folder, "error", 0, "transfer")
    finally:
        if driver is not None:
            if not driver.done():
                driver.cancel()
            await asyncio.gather(driver, return_exceptions=True)
        now = read(folder / "manifest.json")
        # Service shutdown preserves staged files only for already submitted
        # jobs. A cancelled attempt can never promote results over a retry.
        if job_key(now) != job_key(state) or now["status"] not in ACTIVE:
            retire(folder, state)
            forget(work, folder)
            if state.get("input"):
                await asyncio.to_thread(
                    discard, folder / ("retire-" + job_key(state) + ".json")
                )


def install(app, host):
    tasks = {}
    lock = asyncio.Lock()
    compute_lock = asyncio.Lock()
    thumbnail_slots = asyncio.Semaphore(2)
    closing = asyncio.Event()

    def start(folder, state, *, resume=False, budget=None):
        key = job_key(state)
        stop = asyncio.Event()
        t = asyncio.create_task(
            progress(
                folder,
                state,
                stop,
                resume=resume,
                budget=budget,
                compute_lock=compute_lock,
            )
        )
        task_id = (accounts.current().key, key)
        tasks[task_id] = (stop, t)
        t.add_done_callback(lambda _: tasks.pop(task_id, None))

    async def housekeep():
        while not closing.is_set():
            for account in accounts.all_users():
                with accounts.scope(account):
                    await asyncio.to_thread(sweep)
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(closing.wait(), 10)

    def resume_pending():
        for item in profiles(owned=True, include_hidden=True):
            folder = root() / item["id"]
            state = read(folder / "manifest.json")
            if state["status"] in ("waiting", "fitting") and state.get("input"):
                # On restart, poll only. Never re-send a private packet.
                start(folder, state, resume=True)
            elif state["status"] in ACTIVE:
                status(folder, "error", 0, "interrupted")
                forget(working(folder, state), folder)
            elif state["status"] in ("cancelled", "error"):
                forget(working(folder, state), folder)

    async def monitor(app):
        for account in accounts.all_users():
            with accounts.scope(account):
                resume_pending()
        cleanup = asyncio.create_task(housekeep())
        yield
        closing.set()
        pending = list(tasks.values())
        for stop, _ in pending:
            stop.set()
        await asyncio.gather(
            cleanup, *(task for _, task in pending), return_exceptions=True
        )

    app.cleanup_ctx.append(monitor)

    def check(req, write=False):
        if write and accounts.current().demo:
            raise web.HTTPForbidden()
        if req.host != host or (
            write and req.headers.get("Origin") != "http://" + host
        ):
            raise web.HTTPForbidden()

    def reply(body, status=200):
        return web.json_response(
            body,
            status=status,
            headers={
                "Cache-Control": "no-store",
                "Cross-Origin-Resource-Policy": "same-origin",
            },
        )

    def fail(text, code=400):
        return reply({"error": text}, code)

    def find_duplicate(items, photo_id, character, sha):
        for item in items:
            if (item["character"] == "avatar") != (character == "avatar"):
                continue
            if photo_id:
                if photo_id == item["photo_id"]:
                    return item
            elif character == "avatar" and not item["photo_id"]:
                old = read(local(item["id"]) / "manifest.json")
                if old.get("source_sha256") == sha:
                    return item

    def begin(folder, state, body, budget):
        work = working(folder, state)
        work.mkdir(mode=0o700)
        try:
            (work / "upload").write_bytes(body)
            write_json(folder / "manifest.json", state)
        except OSError:
            forget(work, folder)
            raise
        start(folder, state, budget=budget)
        return reply(describe(folder), 202)

    async def listing(req):
        check(req)
        if accounts.current().demo:
            return reply(
                dict(profiles=[], worker=False, backends=[], default_backend="")
            )
        worker = await asyncio.to_thread(worker_active)
        choices = await asyncio.to_thread(dispatch.backends, worker)
        user = accounts.current()
        for i, choice in enumerate(choices):
            if choice["id"] != CLOUD:
                continue
            if not user.paid:
                choices[i] = dict(
                    id=CLOUD,
                    label=LABELS[CLOUD],
                    available=False,
                    message="Paid rendering is disabled for this account.",
                )
            elif not user.admin:
                # A paid user needs the per-job reservation, never global usage.
                choices[i] = {
                    key: choice[key]
                    for key in ("id", "label", "configured", "available", "budget_usd")
                    if key in choice
                }
                choices[i]["message"] = (
                    "Paid rendering requires approval."
                    if choice["available"]
                    else "Cloud rendering is unavailable."
                )
        return reply(
            dict(
                profiles=profiles(),
                worker=worker,
                backends=choices,
                default_backend=SHARED,
            )
        )

    async def upload(req):
        check(req, True)
        if req.headers.get("X-Avatar-Consent") != "yes":
            return fail(
                "Confirm permission to animate this adult, non-public portrait with the selected backend.",
                403,
            )
        if (req.content_length or 0) > LIMIT:
            return fail("Use a photo up to 12 MiB.", 413)
        body = await req.read()
        retry_id = req.match_info.get("id")
        async with lock:
            items = profiles(owned=True)
            if retry_id:
                try:
                    folder = local(retry_id, owned=True)
                    old = read(folder / "manifest.json")
                    prior = describe(folder)
                except (KeyError, TypeError, ValueError, OSError):
                    return fail("Unknown portrait.", 404)
                if not prior["can_retry"]:
                    return fail(
                        "Retry is only available for a failed or cancelled fit with a known source.",
                        409,
                    )
                name, photo_id, character = (
                    prior["name"],
                    prior["photo_id"],
                    prior["character"],
                )
            else:
                name = " ".join(req.query.get("name", "").split()) or "Guest"
                character = req.query.get("character", "")
                photo_id = req.query.get("photo_id", "")
                if len(name) > 48 or not name.isprintable():
                    return fail("Choose a name up to 48 characters.")
                if character not in ("", "avatar", "guest"):
                    return fail("Choose Avatar or a separate portrait.")
            backend = req.query.get(
                "backend", old.get("backend", SHARED) if retry_id else SHARED
            )
            if backend not in LABELS:
                return fail("Choose an available fitting backend.")
            if backend == CLOUD and not accounts.current().paid:
                return fail("Paid rendering is disabled for this account.", 403)
            if photo_id:
                if not KEY.fullmatch(photo_id):
                    return fail("Choose a registered photo.")
                try:
                    _, original = await asyncio.to_thread(
                        library._photo, photo_id, owned=True
                    )
                except (ValueError, OSError):
                    return fail("The original photo is unavailable.", 404)
                if retry_id and not body:
                    body = original
                if original != body:
                    return fail("The photo must match its registered original.")
            if not 0 < len(body) <= LIMIT:
                return fail("Send the original photo, up to 12 MiB.", 413)
            sha = hashlib.sha256(body).hexdigest()
            if retry_id:
                if old["source_sha256"] != sha:
                    return fail("Use the original photo for a retry.")
            else:
                duplicate = find_duplicate(items, photo_id, character, sha)
                if duplicate:
                    return reply(
                        duplicate, 202 if duplicate["status"] in ACTIVE else 200
                    )
            if tasks or any(x["status"] in ACTIVE for x in items):
                return fail(
                    "Another portrait is being prepared. Wait for it to finish.", 409
                )
            budget = None
            if backend == HOST and not dispatch.local_available():
                return fail(
                    "The local ROCm backend is unavailable. No fit was started.", 503
                )
            if backend == CLOUD:
                if req.headers.get("X-Modal-Consent") != "yes":
                    return fail(
                        "Confirm the paid cloud fit and its cost ceiling first.", 403
                    )
                try:
                    import compute_modal

                    budget = compute_modal.require_consent(req.headers)
                    if not budget or req.headers.get("X-Modal-Budget-USD") != budget:
                        raise ValueError("Invalid budget")
                except (ImportError, OSError, AttributeError):
                    return fail(
                        "Cloud fitting is unavailable. No fit was started.", 503
                    )
                except (ValueError, TypeError):
                    return fail(
                        "Check the cloud provider, remaining budget and exact per-fit approval.",
                        403,
                    )
            key = retry_id or secrets.token_hex(16)
            folder = root() / key
            if not retry_id:
                folder.mkdir(mode=0o700)
            state = dict(
                name=name,
                id=key,
                photo_id=photo_id,
                source_sha256=sha,
                character="avatar" if character == "avatar" else key,
                backend=backend,
                job=secrets.token_hex(16) if retry_id else key,
                status="preparing",
                progress=2,
                message="preparing",
                created=time.time(),
            )
            return begin(folder, state, body, budget)

    async def cancel(req):
        check(req, True)
        async with lock:
            try:
                folder = local(req.match_info["id"], owned=True)
                state = read(folder / "manifest.json")
            except (KeyError, TypeError, ValueError, OSError):
                return fail("Unknown portrait.", 404)
            if state["status"] == "cancelled":
                return reply(describe(folder))
            if state["status"] not in ACTIVE:
                return fail("Only a pending fit can be cancelled.", 409)
            entry = tasks.get((accounts.current().key, job_key(state)))
            if entry:
                entry[0].set()
            status(folder, "cancelled", 0)
            retire(folder, state)
            return reply(describe(folder))

    async def metadata(req):
        check(req)
        try:
            return reply(describe(local(req.match_info["id"])))
        except (KeyError, TypeError, ValueError, OSError):
            raise web.HTTPNotFound()

    def portrait_card(key):
        # data_dir checks the account, hidden status and completed fit.
        folder = data_dir(key)
        name = "portrait.jpg" if full_length(read(folder / "geometry.json")) else "rest.jpg"
        return library.thumbnail((folder / name).read_bytes())

    async def thumbnail(req):
        check(req)
        try:
            async with thumbnail_slots:
                raw = await asyncio.to_thread(portrait_card, req.match_info["id"])
        except (ValueError, OSError):
            raise web.HTTPNotFound(headers=library.HEADERS) from None
        return web.Response(
            body=raw, content_type="image/jpeg", headers=library.HEADERS
        )

    async def asset(req):
        check(req)
        filename = req.match_info["file"]
        if filename not in ("idle.bin", "rest.jpg", "portrait.jpg"):
            raise web.HTTPNotFound()
        try:
            folder = data_dir(req.match_info["id"])
        except (ValueError, OSError):
            raise web.HTTPNotFound()
        return web.FileResponse(
            folder / filename,
            headers={
                "Cache-Control": "no-store",
                "Cross-Origin-Resource-Policy": "same-origin",
                "X-Content-Type-Options": "nosniff",
            },
        )

    route = "/profiles/{id:[0-9a-f]{32}}"
    app.router.add_get("/profiles", listing)
    app.router.add_post("/profiles", upload)
    app.router.add_post(route + "/cancel", cancel)
    app.router.add_post(route + "/retry", upload)
    app.router.add_get(route, metadata)
    app.router.add_get(route + "/thumb.jpg", thumbnail)
    app.router.add_get(route + "/{file}", asset)
