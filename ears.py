"""Local English speech recognition. Raw microphone samples stay in memory."""

import re
import threading

import styling
from deployment import workdir

import numpy as np
from scipy.signal import resample_poly

_LOCK = threading.Lock()
_MODEL = None
_SENSITIVE = re.compile(
    r"\b(?:approve|permission|yes|yeah|yep|go ahead|go for it|confirm|sounds good|do it|that.s right|hide|unhide|reveal|show again)\b",
    re.I,
)


def _strict(text):
    # Check the same normalized cues used for an actual purchase, including
    # contractions and punctuation that may differ between ASR engines.
    return styling.agree(text) or bool(_SENSITIVE.search(text))


def _recognized(segments):
    # Reject an uncertain utterance as a whole. Dropping one weak segment can
    # turn a negation into a completely different command.
    speech = [part for part in segments if part.text.strip()]
    text = " ".join(part.text.strip() for part in speech)
    if not re.search(r"[a-z0-9]", text, re.I):
        return ""
    action = _strict(text) or any(_strict(part.text) for part in speech)
    for part in speech:
        if (
            not (part.avg_logprob >= (-0.78 if action else -1.1))
            or not (part.no_speech_prob <= (0.5 if action else 0.78))
            or not (part.compression_ratio <= 2.4)
        ):
            return ""
    return text


def _context(speakers):
    # Local spelling hints only. Never suggest the answer to a confirmation
    # or feed prior dialog, a draft or other user data back into recognition.
    names = [
        name
        for name in speakers[:2]
        if re.fullmatch(r"[\w' .’-]{1,48}", name)
        and not _strict(name)
        and not re.search(r"\b(?:no|cancel|stop|okay|ok)\b", name, re.I)
    ]
    return (
        ", ".join(names) + ". Clothing, T-shirt, shirt, jacket, outfit."
        if names
        else None
    )


def transcribe(pcm: bytes, speakers=()) -> str:
    """Transcribe raw 24 kHz little-endian signed 16-bit mono, without a file or network."""
    global _MODEL
    if not isinstance(pcm, bytes) or not pcm or len(pcm) % 2:
        raise ValueError("Expected 24 kHz mono PCM.")
    samples = np.frombuffer(pcm, "<i2").astype("f") / 32768.0
    if samples.size < 2400 or np.ptp(samples) < 0.0004:
        return ""
    audio = resample_poly(samples, 2, 3)
    # Low-gain microphones can have recognizable speech below the detector's
    # useful range. Lift quiet clips only, without amplifying near-zero input
    # indefinitely. The speech gate still runs on every recording.
    peak = float(np.max(np.abs(audio)))
    if 0 < peak < 0.06:
        audio *= min(64.0, 0.06 / peak)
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
            audio,
            language="en",
            beam_size=4 if speakers else 3,
            initial_prompt=_context(speakers),
            temperature=0.0,
            condition_on_previous_text=False,
            vad_filter=True,
            vad_parameters={
                "min_speech_duration_ms": 96,
                "min_silence_duration_ms": 420,
                "speech_pad_ms": 140,
            },
        )
        return _recognized(segments)
