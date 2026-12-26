"""Optional in-memory English transcription for text-only directors."""

import threading
from deployment import workdir

import numpy as np
from scipy.signal import resample_poly

_LOCK = threading.Lock()
_MODEL = None


def transcribe(pcm: bytes) -> str:
    """Transcribe raw 24 kHz little-endian signed 16-bit mono, without a file or network."""
    global _MODEL
    if not isinstance(pcm, bytes) or not pcm or len(pcm) % 2:
        raise ValueError("Expected 24 kHz mono PCM.")
    samples = np.frombuffer(pcm, "<i2").astype("f") / 32768.0
    if float(np.max(np.abs(samples))) < 1e-4:
        return ""
    with _LOCK:
        if _MODEL is None:
            from faster_whisper import WhisperModel

            _MODEL = WhisperModel(
                str(workdir() / "asr"),
                device="cpu",
                compute_type="int8",
                local_files_only=True,
                cpu_threads=2,
            )
        segments, _ = _MODEL.transcribe(
            resample_poly(samples, 2, 3),
            language="en",
            beam_size=3,
            condition_on_previous_text=False,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 420, "speech_pad_ms": 140},
        )
        return " ".join(part.text.strip() for part in segments if part.text.strip())
