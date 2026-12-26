"""Acoustic landmarks at 50 Hz, sampled on the same clock as 25 Hz animation.
No word times, example-specific gestures, text alignment or stored user audio.
"""

import json

import numpy as np
from scipy.signal import resample_poly
from scipy.special import softmax


def gate(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


class Phones:
    """Use only the speech available to the streaming player, including 280 ms lookahead."""

    def __init__(self, assets, load):
        self.session = load(assets / "phone.onnx", 4)
        self.symbols = {
            i: ch for ch, i in json.loads((assets / "vocab.json").read_text()).items()
        }

    def landmarks(self, audio, base):
        if np.max(np.abs(audio), initial=0.0) < 0.0005:
            return []
        w = np.pad(resample_poly(audio, 2, 3), (2560, 2560))
        w = (w - w.mean()) / np.sqrt(w.var() + 1e-7)
        scores = softmax(
            self.session.run(None, {"input_values": w[None]})[0][0], axis=-1
        )
        classes = scores.argmax(1)
        # Consolidate consecutive CTC observations and preserve sub-frame timing.
        out = []
        for seq in np.split(
            np.arange(len(scores)), np.flatnonzero(np.diff(classes)) + 1
        ):
            k = classes[seq[0]]
            label = self.symbols.get(k, "")
            if label in ("", " ", "|", "[PAD]", "[UNK]"):
                continue
            post = scores[seq, k]
            if post.max() < 0.34:
                continue
            center = base + 0.5 * np.average(seq, weights=post) - 4 + 0.3125
            out.append((float(center), label, float(gate((post.max() - 0.25) / 0.5))))
        return out


def articulate(a, hits, idx, activity, stress, mood):
    """Separate closures, labiodental contact, rounded lips and teeth-bearing sounds."""

    def curve(labels, advance=0.65, rise=1.3, fall=1.15, hold=0.0):
        y = np.zeros(len(a))
        for center, symbol, confidence in hits:
            if symbol not in labels.split():
                continue
            delta = idx + 0.5 - center + advance
            distance = np.maximum(0, abs(delta) - hold) / np.where(
                delta < 0, rise, fall
            )
            y = np.maximum(y, confidence * np.exp(-0.5 * distance**2))
        return y

    # The closure precedes the release burst. Friction coincides with tooth contact.
    seal = np.maximum(
        curve("p b", 1.12, 0.85, 0.50, 0.52), curve("m", 0.32, 0.67, 0.64, 0.52)
    )
    seal = gate((seal - 0.12) / 0.76)
    bite = curve("f v", 0.32, 0.75, 0.64, 0.30) * (1 - seal)
    hiss = curve("s z ʃ ʧ ʤ", 0.48, 0.92, 0.80, 0.12)
    open_v = curve("æ ɑ aɪ aʊ", 0.45, 1.28, 1.12)
    narrow = curve("i ɪ eɪ ɛ j", 0.27, 0.92, 0.98)
    w = curve("w", 0.65, 0.93, 0.62, 0.14)
    oh = curve("u ʊ oʊ ɔɪ", 0.57, 1.47, 0.99, 0.08)
    rhotic = curve("ɹ ɝ", 0.54, 1.12, 0.83)
    rounded = np.maximum.reduce([w, 0.96 * oh, 0.46 * rhotic, 0.40 * curve("ʃ ʧ ʤ")])
    rounded *= (1 - 0.79 * bite) * (1 - seal) * (1 - 0.87 * narrow)
    closed_teeth = np.maximum(hiss, 0.55 * curve("t d n θ ð", 0.52, 0.71, 0.65))
    # Move off the source portrait's static grin in conversation. Let
    # the cheek lift linger past stresses, after the lip corners relax.
    grin = a[:, 7].copy()
    current = gate((a[:, 11] + 0.06) / 1.08)
    shape = np.maximum(rounded, 0.36 * current * (1 - narrow) * (1 - hiss))
    a[:, 7] = np.clip(
        grin * (1 - 0.56 * activity)
        - 0.15 * activity
        + 0.19 * narrow
        - 0.14 * shape
        + 0.12 * stress * (1 - shape)
        + 0.10 * mood,
        -0.54,
        0.56,
    )
    a[:, 7] *= 1 - 0.67 * seal
    a[:, 13] = np.clip(
        a[:, 13] * 0.74 + 0.28 * stress + 0.09 * narrow - 0.08 * bite, -0.5, 0.9
    )
    # Preserve the continuous diffusion trajectory between phonetic targets.
    jaw = 0.86 * a[:, 8] + 0.045 * activity
    jaw = np.maximum(jaw, 0.86 * open_v + 0.095 * stress)
    jaw = np.maximum(jaw, 0.49 * oh + 0.18 * rhotic)
    jaw = np.maximum(jaw, 0.39 * narrow)
    jaw = np.maximum(jaw, 0.22 * w)
    jaw += (0.32 - jaw) * closed_teeth * 0.85
    jaw += (0.19 - jaw) * bite
    jaw += (0.25 - jaw) * w * 0.79
    a[:, 8] = np.clip(jaw * (1 - seal) - 0.065 * seal, -0.10, 1.11)
    a[:, 9] = (
        np.clip(
            0.47 * a[:, 9]
            - 0.11 * open_v
            - 0.17 * narrow
            + 0.09 * w
            - 0.30 * bite
            - 0.13 * hiss,
            -0.63,
            0.63,
        )
        * (1 - seal)
        + 0.50 * seal
    )
    a[:, 10] = np.clip(
        0.25 * a[:, 10] + 0.26 * activity + 0.54 * shape - 0.26 * narrow - 0.06 * hiss,
        -0.40,
        1.05,
    ) * (1 - 0.7 * seal)
    a[:, 11] = np.clip(
        0.18 * a[:, 11] + 0.77 * shape - 0.22 * narrow - 0.18 * bite - 0.13 * hiss,
        -0.55,
        1.0,
    )
    a[:, 12] *= 0.59
    a[:, 15] = np.clip(
        0.08 * stress
        + 0.52 * bite
        + 0.27 * hiss
        + 0.26 * narrow
        - 0.28 * w
        - 0.15 * oh
        - 0.17 * seal,
        -0.45,
        0.70,
    )
    a[:, 16] = np.clip(
        0.77 * bite + 0.34 * hiss + 0.09 * narrow - 0.22 * open_v - 0.16 * oh,
        -0.46,
        0.85,
    )
    a[:, 17] = np.clip(
        -0.40 * shape + 0.17 * open_v - 0.17 * bite + 0.19 * narrow, -0.64, 0.47
    )
