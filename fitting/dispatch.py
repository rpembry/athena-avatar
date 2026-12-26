"""Backend discovery and one-shot execution. The shared worker polls independently."""

import asyncio
import os
import sys
from importlib.util import find_spec
from pathlib import Path

from deployment import workdir

from .contract import CLOUD, HOST, LABELS, NBYTES, SHARED, digest, fit_timeout, write_json


def model_dir():
    return (workdir() / "models" / "ditto_onnx").absolute()


def local_available():
    # No GPU initialization or network calls in the request handler.
    torch = sys.modules.get("torch")
    return bool(
        sys.platform == "linux"
        and os.access("/dev/kfd", os.R_OK | os.W_OK)
        and (getattr(torch.version, "hip", None) if torch else find_spec("torch"))
        and all(
            (model_dir() / name).is_file()
            for name in ("warp_network.onnx", "decoder.onnx")
        )
    )


def modal_status():
    try:
        import compute_modal

        state = compute_modal.status()
        return {
            "configured": bool(state["configured"]),
            "available": bool(state["configured"] and state["available"]),
            "message": str(state["reason"])[:240],
            **{k: state.get(k) for k in ("budget_usd", "total_usd", "remaining_usd")},
        }
    except (ImportError, OSError, ValueError, TypeError, KeyError, AttributeError):
        return {
            "configured": False,
            "available": False,
            "message": "Cloud fitting is not configured.",
        }


def backends(worker):
    local = local_available()
    return [
        {
            "id": SHARED,
            "label": LABELS[SHARED],
            "available": bool(worker),
            "queueable": True,
            "message": "Default worker online."
            if worker
            else "Default worker offline. Approved jobs wait for it.",
        },
        {
            "id": HOST,
            "label": LABELS[HOST],
            "available": local,
            "message": "Use this computer’s ROCm GPU. Live calls may slow down."
            if local
            else "Local ROCm GPU or required models unavailable.",
        },
        {"id": CLOUD, "label": LABELS[CLOUD], **modal_status()},
    ]


async def run_local(job):
    timeout = fit_timeout(HOST)
    env = {
        key: os.environ[key]
        for key in (
            "PATH",
            "HOME",
            "TMPDIR",
            "LD_LIBRARY_PATH",
            "HIP_VISIBLE_DEVICES",
            "ROCR_VISIBLE_DEVICES",
            "CUDA_VISIBLE_DEVICES",
            "HSA_OVERRIDE_GFX_VERSION",
            "MIOPEN_FIND_MODE",
            "OMP_NUM_THREADS",
            "OPENBLAS_NUM_THREADS",
            "MKL_NUM_THREADS",
        )
        if key in os.environ
    }
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-B",
        str(Path(__file__).with_name("local_runner.py").resolve()),
        str(job.absolute()),
        str(timeout),
        cwd=model_dir(),
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        code = await asyncio.wait_for(proc.wait(), timeout=timeout)
        if code and not (job / "failed.json").exists():
            raise RuntimeError("Local computation failed")
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()


def cloud_payload(job, sha):
    controls = job / "controls.f32"
    request = job / "request.json"
    if (
        controls.is_symlink()
        or request.is_symlink()
        or controls.stat().st_size != NBYTES
        or request.stat().st_size > 512
        or digest(controls) != sha
    ):
        raise ValueError("Invalid input")
    return {
        "version": 1,
        "controls.f32": controls.read_bytes(),
        "request.json": request.read_bytes(),
    }


def save_cloud(job, result):
    expected = {
        "field.f16": 190 * 200704 * 2,
        "norm.f32": 190 * 14464 * 4,
        "idle.bin": None,
        "done.json": None,
    }
    if (
        not isinstance(result, dict)
        or result.get("version") != 1
        or set(result) != set(expected) | {"version"}
    ):
        raise ValueError("Unexpected cloud response")
    for name, size in expected.items():
        data = result[name]
        limit = 4096 if name == "done.json" else 80 * 1024**2
        if (
            not isinstance(data, bytes)
            or not 0 < len(data) <= limit
            or (size and len(data) != size)
        ):
            raise ValueError("Invalid cloud response")
    for name in expected:  # Receipt last, then the registry checks all hashes.
        if (job / "cancel").exists():
            return
        tmp = job / (name + ".tmp")
        with tmp.open("xb") as f:
            f.write(result[name])
        tmp.replace(job / name)


async def run_cloud(job, sha, budget):
    if not budget:
        raise ValueError("Cloud approval required")
    import compute_modal

    payload = await asyncio.to_thread(cloud_payload, job, sha)
    result = await asyncio.wait_for(
        compute_modal.run(
            job.name, payload, timeout=255, consent=True, budget_usd=budget
        ),
        timeout=270,
    )
    await asyncio.to_thread(save_cloud, job, result)


async def drive(job, state, budget, lock, stop):
    """Cancel only this attempt. A retry will have a new exchange directory."""
    async with lock:
        if stop.is_set() or (job / "cancel").exists():
            return
        write_json(job / "status.json", {"status": "fitting", "progress": 10})
        try:
            if state["backend"] == HOST:
                await run_local(job)
            elif state["backend"] == CLOUD:
                await run_cloud(job, state["input"], budget)
            else:
                raise ValueError("Unsupported computation backend")
            if not any(
                (job / f).is_file() for f in ("done.json", "failed.json", "cancel")
            ):
                raise RuntimeError("No result")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 -- never expose a provider exception
            if job.is_dir() and not (job / "cancel").exists():
                reason = "timeout" if isinstance(exc, TimeoutError) else "fit"
                write_json(job / "failed.json", {"reason": reason})
