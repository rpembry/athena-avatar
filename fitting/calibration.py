"""Generate the same 821 calibrated 18-control samples for each new face."""

import numpy as np
from scipy.stats import qmc
from rig import SCALE, design, N


def points(row, x, b, motion):
    (
        pitch,
        yaw,
        roll,
        blink,
        brow,
        gx,
        gy,
        smile,
        jaw,
        pressure,
        rounding,
        pout,
        side,
        cheeks,
        arch,
        incisor,
        tuck,
        curl,
    ) = row
    d = np.zeros((21, 3), "f")
    eyes = [11, 13, 15, 16, 18]
    d[eyes] = b["eye"][7].reshape(21, 3)[eyes] * blink
    d[[11, 15], 0] += gx * 0.0048
    d[[11, 15], 1] += gy * 0.0034
    d[[1, 2], 1] += [-0.0105 * brow + 0.006 * arch, -0.0105 * brow - 0.006 * arch]
    d[[11, 15], 1] -= 0.0015 * brow * (1 - blink)
    d[[13, 16], 1] -= 0.003 * cheeks
    d[[3, 7], 1] -= 0.004 * cheeks
    d[19] += [0.0026 * side, 0.048 * jaw, 0.001 * jaw + 0.0045 * tuck - 0.001 * pout]
    d[20] += [
        -0.0021 * side,
        0.0078 * pressure - 0.002 * smile,
        0.0094 * pout - 0.001 * incisor,
    ]
    d[14] += [0.0028 * side, 0.0128 * rounding - 0.008 * smile, 0.0]
    d[17] += [
        0.003 * curl,
        0.0053 * incisor + 0.0012 * smile,
        -0.0032 * pout + 0.002 * curl,
    ]
    return motion(
        x,
        {k: v.copy() for k, v in x.items()},
        delta_pitch=pitch,
        delta_yaw=yaw,
        delta_roll=roll,
        delta_exp=d.reshape(1, -1),
    )[1].astype("f")


def train(x, b, motion):
    q = qmc.Sobol(N, scramble=True, seed=302).random_base2(10).astype("f")[:784] * 2 - 1
    q[:, 3] = (q[:, 3] + 1) * 0.525 - 0.05
    q[:, 8] = q[:, 8] * 0.54 + 0.46
    q[:, 7] *= 0.75
    q[:, 9:13] *= 0.83
    q[:, 15:] *= 0.80
    q[:390, 3] = 0
    q[390:460, 7:13] = 0
    q[390:460, 15:] = 0
    q[460:, 3] *= 0.18
    q[460:, :3] *= 0.68
    q[460:, 4:7] *= 0.66
    # Additional training examples in the region used by natural speech.
    q[460:, 10] = 0.48 * q[460:, 10] + 0.47 * q[460:, 11] + 0.18
    q[460:, 15] = 0.68 * q[460:, 15] - 0.27 * q[460:, 9]
    q[460:, 16:] *= 0.65
    q[460:, 12] *= 0.45
    q[460:, 8] = np.clip(q[460:, 8] - 0.30 * q[460:, 9], -0.09, 1.08)
    rows = (
        np.vstack(
            [
                np.zeros((1, N), "f"),
                np.eye(N, dtype="f"),
                -np.eye(N, dtype="f") * 0.72,
                q,
            ]
        )
        * SCALE
    )
    poses = np.stack([points(r, x, b, motion) for r in rows])
    X = np.stack([design(r) for r in rows]).astype("d")
    w = np.ones(len(rows))
    w[: 1 + 2 * N] = 3.5
    w[1 + 2 * N + 460 :] = 1.7
    A = X.T * w
    projector = np.linalg.solve(A @ X + np.eye(X.shape[1]) * 0.095, A).astype("f")
    return poses, projector, X.astype("f")
