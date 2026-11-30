"""Cut the wake word off the START of a command's audio, using the wake detector's timing (Part 9b).

Whisper spells "hey jarvis" many ways ("Hey HRVs", "These are the"), so removing it from the
transcript by spelling is unreliable. The wake gate already knows when the wake word was
detected, so we cut the audio there and only transcribe what follows.

The detector fires close to the END of the wake word, but not to the millisecond. So instead of
cutting at one exact instant, we look in a small window around it for the quietest moment (the
tiny gap between "hey jarvis" and the command) and cut there. If there is no clear gap we cut a
little BEFORE the detection point: leaving a sliver of the wake word is better than clipping the
first syllable of the command.

Pure numpy, no audio hardware: unit-tested.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

HOP_MS = 10
WIN_MS = 20
LEAD_MS = 20            # keep this much audio before the quiet point (never clip a consonant)
DIP_RATIO = 0.5         # the quiet point must be below half of the loudest part of the window
FALLBACK_BACKOFF_S = 0.10


@dataclass(frozen=True)
class TrimResult:
    audio: np.ndarray
    cut_s: float            # seconds of audio removed from the start (0.0 = nothing removed)
    method: str             # "dip" | "fallback" | "none"


def trim_wake_word(audio, sample_rate: int, wake_offset_s: float, before_s: float = 0.30,
                   after_s: float = 0.10, min_keep_s: float = 0.4) -> TrimResult:
    """Remove the wake word from the start of `audio`.

    wake_offset_s: seconds from the start of `audio` to the moment the wake word was detected.
    before_s / after_s: how far before / after that moment to look for the gap.
    min_keep_s: never leave less than this much audio.
    """
    x = np.asarray(audio)
    n = len(x)
    keep = int(min_keep_s * sample_rate)
    if wake_offset_s <= 0 or n - keep <= 0:
        return TrimResult(x, 0.0, "none")
    wake_i = int(round(wake_offset_s * sample_rate))
    hi_limit = n - keep                              # latest allowed cut position
    lo = max(0, wake_i - int(before_s * sample_rate))
    hi = min(hi_limit, wake_i + int(after_s * sample_rate))
    if hi <= lo:
        cut = min(max(0, wake_i - int(FALLBACK_BACKOFF_S * sample_rate)), hi_limit)
        return _result(x, cut, sample_rate, "fallback" if cut else "none")

    f = x.astype(np.float32)
    win, hop = int(WIN_MS * sample_rate / 1000), int(HOP_MS * sample_rate / 1000)
    starts = np.arange(lo, max(lo + 1, hi - win + 1), hop)
    rms = np.array([np.sqrt(np.mean(f[s:s + win] ** 2)) if s + win <= n else np.inf for s in starts])
    finite = rms[np.isfinite(rms)]
    if len(finite) < 3 or finite.max() <= 0:
        cut = min(max(0, wake_i - int(FALLBACK_BACKOFF_S * sample_rate)), hi_limit)
        return _result(x, cut, sample_rate, "fallback" if cut else "none")
    lowest = finite.min()
    if lowest < DIP_RATIO * finite.max():
        # quietest moment; among equally quiet ones take the one nearest the detection point
        near = np.flatnonzero(rms <= lowest * 1.05 + 1e-6)
        centres = starts[near] + win // 2
        best = int(centres[np.argmin(np.abs(centres - wake_i))])
        cut = min(max(0, best - int(LEAD_MS * sample_rate / 1000)), hi_limit)
        return _result(x, cut, sample_rate, "dip")
    cut = min(max(0, wake_i - int(FALLBACK_BACKOFF_S * sample_rate)), hi_limit)
    return _result(x, cut, sample_rate, "fallback" if cut else "none")


def _result(x, cut, sample_rate, method) -> TrimResult:
    if cut <= 0:
        return TrimResult(x, 0.0, "none")
    return TrimResult(x[cut:], cut / sample_rate, method)


def trim_command(cmd, before_s: float = 0.30, after_s: float = 0.10, min_keep_s: float = 0.4) -> TrimResult:
    """Trim a WakeGate CommandUtterance. Follow-ups (spoken after the wake word alone) are left whole."""
    utt = cmd.utterance
    offset = getattr(cmd, "wake_offset_s", 0.0) or 0.0
    if getattr(cmd, "followup", False) or offset <= 0:
        return TrimResult(np.asarray(utt.audio), 0.0, "none")
    return trim_wake_word(utt.audio, utt.sample_rate, offset, before_s, after_s, min_keep_s)
