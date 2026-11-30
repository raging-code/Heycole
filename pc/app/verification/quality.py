"""Audio quality gate. Audio that fails it lands in the plan's "very low" band: the user is asked
to try again and the attempt does NOT count towards the lockout (Section 6.2)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .config import VerificationConfig

FRAME = 512   # 32 ms @ 16 kHz


@dataclass(frozen=True)
class QualityReport:
    ok: bool
    reason: str          # "ok" | "too_short" | "too_quiet" | "clipped"
    duration_s: float
    speech_rms: float    # level of the louder frames (silence does not dilute it)
    clipping: float      # fraction of samples at/near full scale

    def hint(self) -> str:
        return {
            "ok": "",
            "too_short": "That was too short to recognise your voice - say a bit more.",
            "too_quiet": "I could barely hear that - speak a little louder or closer to the microphone.",
            "clipped": "That was distorted - speak a little further from the microphone.",
        }[self.reason]


def to_float32(audio: np.ndarray) -> np.ndarray:
    if audio.dtype == np.int16:
        return audio.astype(np.float32) / 32768.0
    return audio.astype(np.float32, copy=False)


def assess_quality(audio: np.ndarray, sample_rate: int, cfg: VerificationConfig) -> QualityReport:
    x = to_float32(np.asarray(audio)).reshape(-1)
    dur = len(x) / sample_rate if sample_rate else 0.0
    if len(x) == 0:
        return QualityReport(False, "too_short", 0.0, 0.0, 0.0)
    n = len(x) // FRAME
    if n >= 1:
        frames = x[: n * FRAME].reshape(n, FRAME)
        rms = np.sqrt(np.mean(frames ** 2, axis=1))
        speech_rms = float(np.percentile(rms, 90))
    else:
        speech_rms = float(np.sqrt(np.mean(x ** 2)))
    clipping = float(np.mean(np.abs(x) >= 0.999))
    if dur < cfg.min_audio_seconds:
        reason = "too_short"
    elif speech_rms < cfg.min_rms:
        reason = "too_quiet"
    elif clipping > cfg.max_clipping_fraction:
        reason = "clipped"
    else:
        reason = "ok"
    return QualityReport(reason == "ok", reason, dur, speech_rms, clipping)
