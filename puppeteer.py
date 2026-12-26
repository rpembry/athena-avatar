"""Stream HuBERT speech features and local Ditto expression diffusion.
Each model window uses real prior audio plus bounded look-ahead. No transcripts
or recordings are saved. Motion controls correspond to the calibrated 3D rig.
"""

import re
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import onnxruntime as ort
from scipy.signal import resample_poly
from scipy.ndimage import gaussian_filter1d, maximum_filter1d
from rig import N
from articulation import Phones, articulate

HOP = 960


def smooth(x, w):
    return gaussian_filter1d(x, w, mode="nearest")


def gate(t):
    a = np.clip(t, 0, 1)
    return a * a * (3 - 2 * a)


# Motion profile for each role. A separate identity can carry its own profile.
# Angle range, lift, smile, attentiveness, emphasis.
TRAITS = {
    "everyday": (1.0, 0.70, 0.38, 0.22, 0.86),
    "strategist": (0.76, 0.54, 0.18, 0.39, 1.08),
    "astronaut": (1.10, 0.91, 0.35, 0.32, 0.95),
    "cartographer": (1.16, 0.77, 0.29, 0.42, 0.66),
}


def prosody(pcm):
    """Track voiced accents relative to this speaker's ordinary pitch."""
    samples = pcm.reshape(-1, HOP)
    rms = np.sqrt(np.mean(samples**2, axis=1))
    db = 20 * np.log10(rms + 1e-7)
    x = (samples - samples.mean(1, keepdims=True)) * np.hanning(HOP)
    corr = np.fft.irfft(abs(np.fft.rfft(x, n=2048)) ** 2, n=2048)[:, :241]
    periods = np.argmax(corr[:, 57:], axis=1) + 57
    voiced = (corr[np.arange(len(periods)), periods] > 0.28 * corr[:, 0]) & (db > -43)
    pitch = np.zeros(len(periods))
    if voiced.any():
        med = np.median(periods[voiced])
        pitch[voiced] = np.clip(np.log2(med / periods[voiced]), -0.5, 0.6)
    voiced_energy = np.clip((db + 45) / 27, 0, 1)
    activity = smooth(maximum_filter1d(np.clip((db + 53) / 14, 0, 1), 4), 1.15)
    stress = smooth(voiced_energy * 0.6 + np.maximum(pitch, 0) * 1.2, 1.0)
    return activity, stress, voiced_energy, pitch


class Speech:
    def __init__(self, assets, models, steps=10):
        def load(name, n):
            opt = ort.SessionOptions()
            opt.intra_op_num_threads = n
            opt.inter_op_num_threads = 1
            opt.log_severity_level = 3
            opt.add_session_config_entry("session.intra_op.allow_spinning", "0")
            return ort.InferenceSession(
                str(models / (name + ".onnx")) if isinstance(name, str) else str(name),
                sess_options=opt,
                providers=["CPUExecutionProvider"],
            )

        self.phones = Phones(assets, load)
        self.phone_worker = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="phonemes"
        )
        self.audio = load("hubert", 4)
        self.face = load("lmdm_v0.4_hubert", 4)
        b = np.load(assets / "bind.npz")
        self.timbre = b["timbre"]
        self.condition = np.concatenate(
            [
                (b[k] - int(k == "scale")).reshape(-1)
                for k in ("scale", "pitch", "yaw", "roll", "t", "exp")
            ]
        )[None].astype("f")
        self.silence = self.encode(np.zeros(6480, "f"))[2]
        phase = (np.arange(1001) / 1000 + 0.008) / 1.008 * np.pi / 2
        alpha = np.cos(phase) ** 2
        ab = np.cumprod(1 - np.clip(1 - alpha[1:] / alpha[:-1], 0, 0.999)).astype("f")
        times = np.linspace(-1, 999, steps + 1).astype("i")[::-1]
        self.steps = []
        for a, d in zip(times, times[1:]):
            v = ab[d] if d >= 0 else 1.0
            sigma = np.sqrt(max(0, (1 - ab[a] / v) * (1 - v) / (1 - ab[a])))
            self.steps.append(
                (
                    np.array([a], np.int64),
                    np.float32(np.sqrt(v)),
                    np.float32(np.sqrt(max(0, 1 - v - sigma**2))),
                    np.float32(sigma),
                )
            )

    def encode(self, wav):
        a = self.audio.run(None, {"input_values": wav.reshape(1, -1)})[0]
        return a[-14:-4].reshape(5, 2, 1024).mean(1)

    def infer(self, feat, rng):
        cond = np.concatenate((feat, self.timbre), 1)[None]
        shape = (1, 80, 265)
        x = rng.standard_normal(shape, dtype="f")
        for t, a, c, s in self.steps:
            noise, start = self.face.run(
                None, dict(x=x, cond_frame=self.condition, cond=cond, time_cond=t)
            )
            x = start * a + noise * c + s * rng.standard_normal(shape, dtype="f")
        return x[0, :, 202:].reshape(-1, 21, 3)


class Performance:
    """Causal turn animation. Per-turn state prevents one voice from affecting another."""

    def __init__(self, model, role, seed):
        self.model = model
        self.traits = TRAITS[role]
        self.rng = np.random.default_rng(seed)
        self.phase = self.rng.uniform(0, 2 * np.pi)
        self.feat = []
        self.previous = None
        self.blinks = []
        self.last_pose = None
        self.blink_at = self.rng.integers(20, 45)
        self.count = 0
        self.last_accent = -8
        self.accents = []
        self.ends = []
        self.starts = []
        self.last_speech = -30
        self.tone = 0.0

    def controls(self, raw, n, final=False, reply=""):
        # raw is the utterance through the next 5 feature frames plus the
        # two-frame HuBERT look-ahead. The additional context never plays twice.
        offset = self.count
        end = offset + n
        need = ((end + 4) // 5) * 5 + 5
        audio = np.frombuffer(raw, dtype="<i2").astype("f") / 32768.0
        stop = (need + 2) * HOP
        audio = np.pad(audio[:stop], (0, max(0, stop - len(audio))))
        # Overlap phoneme detection and HuBERT in the same bounded window.
        ph_start = max(0, offset - 33)
        phones = self.model.phone_worker.submit(
            self.model.phones.landmarks, audio[ph_start * HOP : stop], ph_start
        )
        start = len(self.feat)
        part = audio[max(0, (start - 4) * HOP) :]
        wave = resample_poly(part, 2, 3)
        begin = 640 * min(start, 4) - 2000
        if begin < 0:
            wave = np.pad(wave, (-begin, 0))
            begin = 0
        for k in range(start, need, 5):
            a = begin + (k - start) * 640
            self.feat.extend(self.model.encode(wave[a : a + 6480]))
        # Use overlap on both sides so the jaw never has a discontinuous reset.
        window = offset - 30
        feats = np.repeat(self.model.silence[None], 80, axis=0)
        lo = max(0, window)
        hi = min(len(self.feat), window + 80)
        feats[lo - window : hi - window] = self.feat[lo:hi]
        pred = self.model.infer(feats, self.rng)
        if self.previous is not None:
            alpha = gate(np.arange(4) / 4.0)[:, None, None]
            pred[30:34] = self.previous * (1 - alpha) + pred[30:34] * alpha
        self.previous = pred[30 + n : 34 + n].copy()
        e = pred[30 : 30 + n]
        act, stress, energy, pitch = prosody(audio[max(0, offset - 25) * HOP :])
        base = min(25, offset)
        move, lift, smile, attention, punch = self.traits
        idx = np.arange(offset, end)
        a = np.zeros((n, N), "f")
        # Relative displacements in the portrait's learned speech space.
        # Separation and rounding are independent of volume. This preserves
        # a sealed /p/, /m/ or /b/ while neighboring vowels are still audible.
        sep = e[:, 19, 1] - e[:, 20, 1]
        a[:, 8] = np.clip((sep + 0.014) * 17.5, -0.13, 1.21)
        a[:, 9] = np.clip((e[:, 20, 1] - 0.004) * 101.0, -0.82, 0.9)
        a[:, 10] = np.clip((e[:, 14, 1] + 0.002) * 144.0, -0.65, 1.03)
        a[:, 11] = np.clip(
            (e[:, 20, 2] - 0.0005) * 113 + (0.003 - e[:, 17, 2]) * 75, -0.8, 1.12
        )
        a[:, 12] = np.clip((e[:, 19, 0] - 0.0025) * 230, -0.85, 0.85)
        # Rounded vowels combine a slightly lowered jaw, pursed corners
        # and lip projection. Compression takes priority on closures.
        rounded = gate((a[:, 11] - 0.04) / 0.47) * gate((a[:, 10] + 0.12) / 0.48)
        a[:, 10] = np.clip(a[:, 10] + 0.47 * rounded, -0.66, 1.10)
        a[:, 11] = np.clip(a[:, 11] + 0.46 * rounded, -0.80, 1.15)
        a[:, 8] += rounded * 0.26 * gate((a[:, 8] + 0.07) / 0.26)
        a[:, 9] -= rounded * 0.22
        a[:, 8:13] *= act[base : base + n, None]
        a[:, 8:13] *= gate((idx + 1) / 2.4)[:, None]
        if final:
            a[:, 8:13] *= gate((end - idx) / 2.6)[:, None]
        # Prosodic gestures start before a stress and decay more slowly after it.
        for k in range(offset, end + 4):
            j = k - offset + base
            if k < getattr(self, "tracked", 0):
                continue
            if energy[j] > 0.16:
                if k - self.last_speech >= 7:
                    self.starts.append(k)
                self.last_speech = k
            if k - self.last_speech == 5 and self.last_speech >= 0:
                self.ends.append(k - 3)
                if self.blink_at - k < 19:
                    self.blink_at = k
            if k >= self.blink_at:
                self.blinks.append(k)
                self.blink_at = k + int(self.rng.integers(62, 123))
            if (
                k > self.last_accent + 10
                and stress[j] > 0.46
                and stress[j] >= max(stress[max(0, j - 2) : j + 3])
            ):
                self.accents.append((k, min(1.0, float(stress[j]))))
                self.last_accent = k
        self.tracked = end + 4

        def bell(point, width):
            return np.exp(-0.5 * ((idx - point) / width) ** 2)

        def waves(points, width, lag=0):
            return sum(
                (bell(k + lag, width) for k in points if offset - 36 < k < end + 30),
                np.zeros(n),
            )

        def accent(width, lag):
            return sum(
                (
                    v * bell(k + lag, width)
                    for k, v in self.accents
                    if offset - 36 < k < end + 30
                ),
                np.zeros(n),
            )

        t = idx / 25.0
        p = self.phase
        first = waves(self.starts, 5, -1)
        ender = waves(self.ends, 6, 1)
        emphasis = accent(3, 1)
        a[:, 0] = move * (
            0.61 * np.sin(2.72 * t + p) - 0.66 * first + 0.95 * ender
        ) + punch * (1.65 * emphasis - 1.15 * accent(3.1, -3))
        a[:, 1] = move * (
            1.52 * np.sin(1.82 * t + p)
            + 0.66 * np.sin(3.02 * t + p * 0.5)
            + 0.49 * ender
        )
        a[:, 2] = move * (
            1.12 * np.cos(1.73 * t + p - 0.22) + 0.46 * np.cos(2.43 * t) + 0.32 * first
        )
        a[:, 4] = lift * (0.82 * first + 0.73 * accent(4, -2) - 0.21 - 0.14 * ender)
        a[:, 5] = (
            0.09 * a[:, 1] + 0.09 * np.sin(3.5 * t + p) + 0.19 * ender * np.cos(t + p)
        )
        a[:, 6] = -0.08 * a[:, 0] + 0.08 * np.sin(2 * t + p) + 0.13 * ender
        a[:, 7] = np.clip(
            smile * (0.44 + 0.28 * np.sin(2.3 * t + p) + 0.59 * ender)
            - 0.22 * np.maximum(0, a[:, 10]),
            -0.21,
            0.53,
        )
        # Reduce the smile at consonant closures.
        a[:, 7] *= 1 - 0.85 * act[base : base + n] * np.clip(1 - 3 * a[:, 8], 0, 1)
        # Subtle semantic cues from the incoming reply. No extra model call.
        # Ease in changes when new transcript fragments arrive mid-phrase.
        if re.search(
            r"\b(sorry|grief|condolences|painful|loss|died|death|struggling|devastating|terrible|emergency|dangerous|scary|frightening|hurt|tragedy|sad|troubling|heartbreaking|concerned)\b",
            reply,
            re.I,
        ):
            dest = -1.0
        elif re.search(
            r"\b(congratulations|delighted|brilliant|fantastic|wonderful|amazing|thrilled|hilarious|excited|beautiful)\b",
            reply,
            re.I,
        ):
            dest = 0.7
        else:
            dest = 0.0
        mood = self.tone + (dest - self.tone) * gate((np.arange(n) + 1) / 9.0)
        self.tone = float(mood[-1])
        concern = np.maximum(0, -mood)
        a[:, 7] -= 0.23 * rounded
        a[:, 7] = np.clip(a[:, 7] * (1 - concern) + mood * 0.30, -0.46, 0.63)
        a[:, 0] *= 1 - 0.33 * concern
        a[:, 2] += 0.46 * concern
        a[:, 4] = np.clip(a[:, 4] + 0.23 * mood, -0.85, 1.03)
        a[:, 13] = a[:, 7] + 0.14 * ender
        a[:, 14] = attention * (0.92 * first + 0.68 * np.cos(2.5 * t + p))
        for k in self.blinks:
            a[:, 3] += np.interp(
                idx - k,
                [-2, -1, 0, 1, 2, 3, 5, 7],
                [0, 0.23, 0.95, 0.99, 0.52, 0.26, 0.08, 0],
            )
        # Multi-scale phrase gestures. Eyes lead the small turns by a few frames.
        # Asymmetric brow movement on a fresh thought, then a delayed cheek lift.
        settle = waves(self.ends, 5, 4)
        question = float(reply.rstrip().endswith("?"))
        a[:, 0] = (
            a[:, 0] * 1.12
            + 0.64 * accent(3.3, 2)
            - 0.43 * first
            - question * 0.70 * ender
        )
        a[:, 1] = 1.22 * a[:, 1] + (0.92 * first - 0.46 * settle) * np.cos(1.32 * t + p)
        a[:, 2] = 1.26 * a[:, 2] + 0.35 * ender * np.sin(1.44 * t + p)
        a[:, 4] = np.clip(
            1.12 * a[:, 4]
            + 0.26 * first
            - 0.18 * emphasis
            + 0.19 * settle
            + 0.34 * question * ender,
            -0.80,
            1.0,
        )
        a[:, 14] += 0.42 * first * np.sin(t * 1.65 + p) + 0.22 * accent(3.1, -2)
        a[:, 5] += (
            0.26 * waves(self.starts, 1.85, -3) - 0.43 * waves(self.ends, 2.6, 3)
        ) * np.cos(1.28 * t + p)
        a[:, 6] += 0.21 * waves(self.ends, 2.65, 4) - 0.13 * waves(self.starts, 2.4, -3)
        a[:, 3] = np.clip(a[:, 3] * 0.93 + 0.056 * settle - 0.054 * first, -0.06, 0.97)
        a[:, 13] += 0.31 * settle * (1 - concern)
        hits = phones.result()
        active = act[base : base + n]
        articulate(a, hits, idx, active, stress[base : base + n], mood)
        # This also keeps a quiet, concerned reply quiet throughout the mouth.
        a[:, 8:13] *= active[:, None]
        a[:, 15:] *= active[:, None]
        a[:, 8:13] *= gate((idx + 1) / 2.2)[:, None]
        a[:, 15:] *= gate((idx + 1) / 2.2)[:, None]
        a[:, :8] *= gate((idx + 1) / 6)[:, None]
        a[:, 13:] *= gate((idx + 1) / 6)[:, None]
        if final:
            a[:, :8] *= gate((end - idx - 1) / 7)[:, None]
            a[:, 13:] *= gate((end - idx - 1) / 7)[:, None]
            a[:, 8:13] *= gate((end - idx - 1) / 3.0)[:, None]
        # Smooth tiny independent chunk estimates without delaying fast closures.
        if self.last_pose is not None:
            delta = self.last_pose - a[0]
            delta[8:13] = 0
            delta[3] = 0
            delta[15:] = 0
            a += gate(1 - (np.arange(n) + 1) / 4.0)[:, None] * delta
        self.last_pose = a[-1].copy()
        self.count = end
        return a
