"""Manually launched Mac worker. No remote commands and no background installation."""

import argparse
import fcntl
import io
import json
import os
import re
import struct
import subprocess
import sys
import time
from functools import partial
from pathlib import Path

if __package__:
    from .contract import (
        CLOUD,
        DEFAULT_HOST_TIMEOUT,
        HOST,
        RECEIPTS,
        SHARED,
        digest,
        exchange_root,
        np,
        read_packet,
        write_json,
    )
else:
    from contract import (
        CLOUD,
        DEFAULT_HOST_TIMEOUT,
        HOST,
        RECEIPTS,
        SHARED,
        digest,
        exchange_root,
        np,
        read_packet,
        write_json,
    )

HASHES = {
    "warp_network.onnx": "615de6da6e8eaf78fa6e804b6cb69f143e9ef32486d690ec10d2af49f9406fcb",
    "decoder.onnx": "94fca15fe5b67885edebfacbcadcac29e79238ac0d9ffbf0d688391cefb890be",
}


def publish(folder, progress, phase="fitting"):
    write_json(folder / "status.json", dict(progress=progress, status=phase))


def device_for(t, backend):
    """Validate the accelerator actually in use before writing a receipt."""
    if backend == SHARED and sys.platform == "darwin" and t.backends.mps.is_available():
        return "mps"
    if sys.platform == "linux" and backend in (HOST, CLOUD) and t.cuda.is_available():
        if backend == HOST and t.version.hip:
            return "cuda"  # ROCm uses the PyTorch CUDA API.
        if backend == CLOUD and t.version.cuda and not t.version.hip:
            return "cuda"
    raise RuntimeError("Requested accelerator unavailable")


def fit(folder, *, backend=SHARED, models=Path("."), host_timeout=DEFAULT_HOST_TIMEOUT):
    if __package__:
        from . import avatar_volume as volume
    else:
        import avatar_volume as volume
    from PIL import Image

    t = volume.t
    device = device_for(t, backend)
    budget = host_timeout - 15 if backend == HOST else 139
    upload = partial(volume.upload, device=device)
    models = Path(models)
    start = time.monotonic()
    for name, h in HASHES.items():
        if digest(models / name) != h:
            raise ValueError("Model hash mismatch")
    request = folder / "request.json"
    if request.stat().st_size > 512:
        raise ValueError("Bad job receipt")
    expected = json.loads(request.read_text())["input"]
    packet = folder / "controls.f32"
    data = read_packet(packet)
    if digest(packet) != expected:
        raise ValueError("Invalid pose transfer")

    def checkpoint(percentage):
        if time.monotonic() - start > budget:
            raise TimeoutError("Budget")
        if (folder / "cancel").exists():
            raise InterruptedError
        publish(folder, percentage)

    def save(name, raw):
        dest = folder / name
        temp = folder / (name + ".tmp")
        with temp.open("xb") as f:
            f.write(raw)
        os.replace(temp, dest)
        return digest(dest)

    checkpoint(10)
    with t.inference_mode():
        src = upload(data["source"])
        feat = upload(data["features"], True)
        warp = volume.Graph(models / "warp_network.onnx", device=device)
        warp.extract_field = True
        Y = np.empty((821, 200704), "f")
        for i, p in enumerate(data["poses"]):
            Y[i] = (
                warp(feature_3d=feat, kp_source=src, kp_driving=upload(p)).cpu().numpy()
            )
            if i % 50 == 0:
                checkpoint(11 + int(35 * i / 821))
        neutral = Y[0].copy()
        Y -= neutral
        fit = (data["projector"] @ Y).astype("<f2")
        del Y
        fit[0] = neutral
        if not np.isfinite(fit).all():
            raise ValueError("Unstable fit")
        basis = upload(fit.astype("f"))
        warp.extract_field = False
        warp.plan = warp.plan[77:]
        warp.last = {k: i - 77 for k, i in warp.last.items() if i >= 77}
        dec = volume.Graph(models / "decoder.onnx", device=device)

        def synth(row):
            z = upload(row).reshape(1, 190) @ basis
            return dec(
                feature=warp(
                    feature_3d=feat,
                    **{
                        warp.plan[0][1][1]: z[:, :196608].reshape(1, 16, 64, 64, 3),
                        warp.plan[-1][1][1]: z[:, 196608:].reshape(1, 1, 64, 64).half(),
                    },
                )
            )

        checkpoint(47)
        dec.collect = True
        vals = np.empty((821, 14464), "f")
        for i, row in enumerate(data["design"]):
            dec.stats = []
            synth(row)
            vals[i] = t.cat(dec.stats, dim=1).reshape(-1).cpu().numpy()
            if i % 50 == 0:
                checkpoint(48 + int(39 * i / 821))
        dec.collect = False
        norm = (data["projector"] @ (vals - vals[0])).astype("<f4")
        norm[0] = vals[0]
        if not np.isfinite(norm).all():
            raise ValueError("Bad decoder calibration")
        checkpoint(88)
        buf = io.BytesIO()
        for i, row in enumerate(data["idle"]):
            rgb = synth(row)[0].permute(1, 2, 0).float().contiguous().cpu().numpy()
            if rgb.shape != (512, 512, 3) or not np.isfinite(rgb).all():
                raise ValueError("Invalid frame")
            pic = io.BytesIO()
            Image.fromarray(np.rint(rgb.clip(0, 1) * 255).astype("uint8")).save(
                pic, format="JPEG", quality=95, subsampling=0
            )
            buf.write(struct.pack("<I", pic.tell()))
            buf.write(pic.getvalue())
            if i % 24 == 0:
                checkpoint(89 + i // 24)
        checkpoint(93)
        hashes = {
            "field.f16": save("field.f16", fit.tobytes()),
            "norm.f32": save("norm.f32", norm.tobytes()),
            "idle.bin": save("idle.bin", buf.getvalue()),
        }
        checkpoint(95)
        write_json(
            folder / "done.json",
            dict(
                input=expected,
                sha256=hashes,
                seconds=round(time.monotonic() - start, 3),
                backend=RECEIPTS[backend],
            ),
        )
        print(
            "Completed",
            folder.name,
            round(time.monotonic() - start, 2),
            "seconds",
            flush=True,
        )


def eligible(jobs):
    for folder in sorted(jobs.iterdir(), key=lambda p: p.stat().st_mtime):
        if (
            not re.fullmatch("[0-9a-f]{32}", folder.name)
            or folder.is_symlink()
            or not folder.is_dir()
        ):
            continue
        if not (folder / "request.json").is_file() or any(
            (folder / f).exists() for f in ("cancel", "done.json", "failed.json")
        ):
            continue
        if time.time() - (folder / "request.json").stat().st_mtime > 86400:
            continue
        yield folder


def main():
    os.umask(0o077)
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", help=argparse.SUPPRESS)
    ap.add_argument(
        "--watch",
        action="store_true",
        help="Poll until stopped. Without this flag, handle only one pending fit.",
    )
    args = ap.parse_args()
    exchange = exchange_root()
    jobs = exchange / "jobs"
    if args.job:
        if not re.fullmatch("[0-9a-f]{32}", args.job):
            raise ValueError
        folder = jobs / args.job
        if folder.is_symlink():
            raise ValueError
        return fit(folder)
    if sys.platform != "darwin" or not Path("admit.py").is_file():
        raise SystemExit(
            "Start the worker in its configured model directory with admit.py"
        )
    jobs.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = Path(".avatar-fit.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    while True:
        try:
            write_json(exchange / "worker.json", dict(when=time.time()))
            folder = next(eligible(jobs), None)
            if folder is not None:
                publish(folder, 9, "waiting")
                try:
                    proc = subprocess.run(
                        [
                            sys.executable,
                            "-u",
                            "admit.py",
                            str(Path(__file__).resolve()),
                            "--job",
                            folder.name,
                        ],
                        capture_output=True,
                        timeout=150,
                    )
                    if proc.returncode:
                        if b"HOLD:" in proc.stderr + proc.stdout:
                            print("Mac busy. No GPU work started.", flush=True)
                            if not args.watch:
                                return
                            time.sleep(12)
                            continue
                        print(
                            "Fit failed",
                            proc.stderr[-1024:].decode(errors="replace"),
                            flush=True,
                        )
                        write_json(folder / "failed.json", dict(reason="fit"))
                    else:
                        print(proc.stdout[-500:].decode(errors="replace"), flush=True)
                except subprocess.TimeoutExpired:
                    write_json(folder / "failed.json", dict(reason="timeout"))
                if not args.watch:
                    return
                # Leave a gap between requests even if another profile is pending.
                time.sleep(12)
            elif not args.watch:
                print("No pending profiles. Use --watch to listen for uploads.")
                return
        except OSError as err:
            if not args.watch:
                raise
            print("Share unavailable:", type(err).__name__, flush=True)
            time.sleep(6)
        time.sleep(3)


if __name__ == "__main__":
    main()
