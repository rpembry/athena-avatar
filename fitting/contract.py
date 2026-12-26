"""Only fixed-size real arrays cross the share. No pickles, paths or callbacks."""

import hashlib
import json
import os
from pathlib import Path

import numpy as np

if not __package__:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def exchange_root():
    # Standalone computation never needs the serving application's settings.
    from deployment import setting

    default = Path(__file__).resolve().parents[1] / "data" / "fitting"
    return Path(setting("fitting_dir", str(default))).expanduser()


SHARED, HOST, CLOUD = "worker", "host", "modal"
DEFAULT_HOST_TIMEOUT = 300


def fit_timeout(backend):
    if backend != HOST:
        return 150
    from deployment import setting

    seconds = setting("host_fit_timeout_seconds", DEFAULT_HOST_TIMEOUT)
    if type(seconds) is not int or not 16 <= seconds <= 3600:
        raise ValueError("Use an integer host fit timeout between 16 and 3600 seconds.")
    return seconds


LABELS = {SHARED: "Worker", HOST: "Host", CLOUD: "Modal"}
RECEIPTS = {
    SHARED: "Worker Apple MPS",
    HOST: "Host ROCm",
    CLOUD: "Modal CUDA",
}
REQUEST = {
    "features": (1, 32, 16, 64, 64),
    "source": (1, 21, 3),
    "poses": (821, 1, 21, 3),
    "projector": (190, 821),
    "design": (821, 190),
    "idle": (96, 190),
}
NBYTES = sum(int(np.prod(v)) * 4 for v in REQUEST.values())


def read_packet(path):
    if path.is_symlink() or path.stat().st_size != NBYTES:
        raise ValueError("Invalid request size")
    with path.open("rb") as f:
        arrays = {
            k: np.fromfile(f, dtype="<f4", count=int(np.prod(shape))).reshape(shape)
            for k, shape in REQUEST.items()
        }
    for a in arrays.values():
        if not np.isfinite(a).all() or abs(a).max() > 1024:
            raise ValueError("Invalid data")
    return arrays


def write_packet(path, arrays):
    with path.open("xb") as f:
        for key, shape in REQUEST.items():
            a = arrays[key]
            if a.shape != shape or not np.isfinite(a).all():
                raise ValueError("Invalid control data")
            f.write(a.astype("<f4", copy=False).tobytes())


def digest(f):
    with f.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(f, data):
    t = f.with_name(f.name + "." + os.urandom(6).hex() + ".tmp")
    with t.open("x") as h:
        json.dump(data, h, allow_nan=False)
    os.replace(t, f)
