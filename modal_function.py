"""Optional, private Modal Function for one CUDA appearance calibration.

Only an owner-controlled deployment process should enable this module, from a
clean source tree. Set AVATAR_MODAL_ENABLED=1 and choose AVATAR_MODAL_APP,
AVATAR_MODAL_FUNCTION, AVATAR_MODAL_IMAGE_ID and AVATAR_MODAL_VOLUME there.
Importing it with the switch off requires no Modal SDK. There is no deploy,
run, HTTP endpoint, model download or local directory mount in this module.

The prebuilt image must already contain the matching fitting worker package,
CUDA PyTorch, NumPy, ONNX and Pillow. The existing private
Volume must contain the licensed warp_network.onnx and decoder.onnx at its
root. Only the nested function definition is serialized for deployment.
Inputs and outputs are sensitive biometric data, even without the photograph.
A private provider call still transfers data to the provider. Local temporary
file cleanup does not control retention of provider call inputs or results.

SDK reference https://modal.com/docs/sdk/py/latest/App#function
"""

import os


def _definition():
    """Register the isolated function only with explicit owner configuration."""
    names = ("APP", "FUNCTION", "IMAGE_ID", "VOLUME")
    values = [os.environ.get("AVATAR_MODAL_" + k, "").strip() for k in names]
    if not all(values):
        raise ValueError(
            "Configure the private app, function, image ID and volume first."
        )

    import modal

    app_name, function_name, image_id, volume_name = values
    app = modal.App(app_name, include_source=False)
    image = modal.Image.from_id(image_id)
    models = modal.Volume.from_name(volume_name, create_if_missing=False)
    mount = "/opt/portrait-models"

    @app.function(
        name=function_name,
        image=image,
        volumes={mount: models.with_mount_options(read_only=True)},
        # Only this self-contained callable is shipped. No package discovery.
        serialized=True,
        include_source=False,
        allow_pickle=False,
        gpu="L4",
        cpu=(4, 4),
        memory=(16384, 16384),
        min_containers=0,
        max_containers=1,
        buffer_containers=0,
        scaledown_window=2,
        single_use_containers=True,
        retries=0,
        startup_timeout=60,
        timeout=180,
        block_network=True,
        restrict_modal_access=True,
        enable_memory_snapshot=False,
        env={
            "OPENBLAS_NUM_THREADS": "4",
            "OMP_NUM_THREADS": "4",
            "MKL_NUM_THREADS": "4",
        },
    )
    def calibrate(payload: dict) -> dict:
        """Receive a versioned control packet. No paths or model choices in RPC."""
        import hashlib
        import json
        import os
        import tempfile
        from pathlib import Path

        if (
            type(payload) is not dict
            or set(payload) != {"version", "request.json", "controls.f32"}
            or type(payload["version"]) is not int
            or payload["version"] != 1
            or type(payload["controls.f32"]) is not bytes
            or type(payload["request.json"]) is not bytes
            or len(payload["request.json"]) > 512
        ):
            raise ValueError("Invalid calibration request.")

        os.umask(0o077)
        with tempfile.TemporaryDirectory(prefix="calibration-", dir="/tmp") as tmp:
            job = Path(tmp)
            from fitting.contract import CLOUD, NBYTES, RECEIPTS

            controls = payload["controls.f32"]
            if len(controls) != NBYTES:
                raise ValueError("Invalid control packet size.")
            fingerprint = hashlib.sha256(controls).hexdigest()
            try:
                request = json.loads(payload["request.json"])
            except ValueError:
                raise ValueError("Invalid calibration receipt.") from None
            if request != {"input": fingerprint}:
                raise ValueError("Calibration receipt mismatch.")

            from fitting.avatar_worker import fit

            (job / "controls.f32").write_bytes(controls)
            (job / "request.json").write_text(json.dumps(request), encoding="utf-8")
            try:
                fit(job, backend=CLOUD, models=Path(mount))
            except Exception:  # noqa: BLE001 -- keep provider errors free of profile data
                # Never forward an exception containing model paths or input metadata.
                raise RuntimeError("CUDA calibration did not complete.") from None

            def read(name, minimum, maximum):
                path = job / name
                if (
                    path.is_symlink()
                    or not path.is_file()
                    or not minimum <= path.stat().st_size <= maximum
                ):
                    raise ValueError("Unexpected calibration output.")
                return path.read_bytes()

            receipt = read("done.json", 1, 4096)
            meta = json.loads(receipt)
            sizes = {
                "field.f16": 190 * 200704 * 2,
                "norm.f32": 190 * 14464 * 4,
                "idle.bin": None,
            }
            if (
                not isinstance(meta, dict)
                or set(meta) != {"input", "seconds", "backend", "sha256"}
                or meta["input"] != fingerprint
                or meta["backend"] != RECEIPTS[CLOUD]
                or type(meta["seconds"]) not in (float, int)
                or not 0 < meta["seconds"] <= 150
                or not isinstance(meta["sha256"], dict)
                or set(meta["sha256"]) != set(sizes)
            ):
                raise ValueError("Unexpected calibration receipt.")
            result = {"version": 1, "done.json": receipt}
            for filename, size in sizes.items():
                raw = read(filename, size or 96 * 132, size or 96 * 800004)
                if hashlib.sha256(raw).hexdigest() != meta["sha256"][filename]:
                    raise ValueError("Incorrect calibration output digest.")
                result[filename] = raw
            return result

    return app, calibrate


app, calibrate = (
    _definition() if os.environ.get("AVATAR_MODAL_ENABLED") == "1" else (None, None)
)
