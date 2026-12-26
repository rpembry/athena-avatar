"""Independent speech, gaze, cheek and eyebrow controls for one face."""

import numpy as np

# pitch yaw tilt blink brows gaze-x/y smile jaw lip-pressure rounding
# projection asymmetry cheeks brow-arch upper-incisor lower-lip curl
SCALE = np.array(
    [3.4, 4.6, 3.0, 1, 1, 1, 1, 1, 1.12, 1, 1, 1, 1, 1, 1, 1, 1, 1], np.float32
)
N = len(SCALE)
TRI = np.triu_indices(N)


def design(row):
    a = np.asarray(row, dtype="f") / SCALE
    return np.concatenate([np.ones(1, "f"), a, np.outer(a, a)[TRI]])
