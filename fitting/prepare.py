"""Extract only the appearance volume and speech poses needed on Worker."""

import os, sys
from pathlib import Path

os.environ.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
os.umask(0o077)
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from deployment import workdir

WORK = workdir()
sys.path.insert(1, str(WORK / "motion"))
import cv2, numpy as np
from PIL import Image, ImageOps
from core.atomic_components.motion_stitch import MotionStitch, bin66_to_degree
from core.atomic_components.cfg import parse_cfg
from core.atomic_components.avatar_registrar import AvatarRegistrar
from core.atomic_components.condition_handler import ConditionHandler
from calibration import train
from contract import write_packet, write_json
from rig import design, N


def idle():
    t = np.arange(96)
    q = 2 * np.pi * t / len(t)
    rows = np.zeros((len(t), N), "f")
    gate = np.sin(q / 2) ** 2
    rows[:, 0] = 0.37 * np.sin(q * 2) * gate
    rows[:, 1] = 0.72 * np.sin(q) * gate
    rows[:, 2] = 0.32 * np.sin(q) * gate
    rows[:, 3] = np.interp(
        t,
        [0, 49, 50, 51, 52, 53, 54, 56, 59, 95],
        [0, 0, 0.21, 0.93, 0.92, 0.53, 0.24, 0.05, 0, 0],
    )
    rows[:, 4] = 0.16 * gate
    rows[:, 5] = 0.19 * np.sin(2 * q) * gate
    rows[:, 6] = -0.09 * np.sin(3 * q) * gate
    rows[:, 7] = 0.12 * gate
    rows[:, 13] = 0.18 * gate
    return np.stack([design(row) for row in rows])


def reject(reason):
    raise ValueError(reason)


def prepare(folder):
    cv2.setNumThreads(1)
    cfg = parse_cfg(str(WORK / "cpu.pkl"), str(WORK / "models/ditto_onnx"))
    with Image.open(folder / "upload") as src:
        if (
            src.format not in ("PNG", "JPEG", "WEBP")
            or getattr(src, "n_frames", 1) != 1
            or src.width * src.height > 24000000
            or min(src.size) < 256
        ):
            reject("format")
        # Keep dimensions and orientation consistent with the Ditto registrar.
        src = ImageOps.exif_transpose(src)
        pic = src.convert("RGB")
        rgb = np.array(pic)
    from core.atomic_components.loader import check_resize

    h, w, _ = check_resize(*rgb.shape[:2], 1920)
    rgb = cv2.resize(rgb, (w, h))
    reg = AvatarRegistrar(**cfg[0])
    boxes, _ = reg.source2info.insightface_det(rgb, max_num=0)
    if len(boxes) != 1:
        reject("faces")
    if min(boxes[0, 2:4] - boxes[0, :2]) < 112:
        reject("small")
    face = reg.source2info(rgb, crop_scale=1.95, crop_vy_ratio=-0.075)
    x = face["x_s_info"]
    if (
        abs(bin66_to_degree(x["yaw"]).item()) > 36
        or abs(bin66_to_degree(x["pitch"]).item()) > 33
    ):
        reject("angle")
    info = {k + "_lst": [face[k]] for k in ("x_s_info", "eye_open", "eye_ball")}
    info["sc"] = x["kp"].flatten()
    ch = ConditionHandler(**cfg[1])
    default = cfg[-1]
    ch.setup(info, default["emo"], ch_info=default["ch_info"])
    bind = dict(
        **x,
        eye=default["delta_eye_arr"],
        timbre=ch(np.zeros((80, 1024), np.float32), 0)[:, 1024:],
        limits=default["v_min_max_for_clip"],
    )
    np.savez(folder / "bind.npz", **bind)
    motion = MotionStitch(cfg[3])
    motion.setup(
        N_d=-1,
        x_s_info=x,
        delta_eye_arr=None,
        overall_ctrl_info={},
        is_image_flag=True,
        drive_eye=True,
    )
    poses, projector, X = train(x, bind, motion)
    features = face["f_s"]
    matrix = face["M_c2o"]
    np.savez(folder / "identity.npz", features=features, transform=matrix)
    write_packet(
        folder / "controls.f32",
        dict(
            source=motion.x_s,
            features=features,
            poses=poses,
            projector=projector,
            design=X,
            idle=idle(),
        ),
    )
    # Re-encode the local-only display image without EXIF/GPS metadata.
    Image.fromarray(rgb).save(folder / "portrait.jpg", quality=97, subsampling=0)
    write_json(
        folder / "geometry.json",
        dict(
            matrix=matrix[:2, :].T.ravel().tolist(),
            width=w,
            height=h,
            box=boxes[0, :4].tolist(),
        ),
    )


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    try:
        prepare(folder)
    except ValueError as e:
        if str(e) in ("faces", "angle", "format", "small"):
            write_json(folder / "rejected.json", dict(reason=str(e)))
        raise
