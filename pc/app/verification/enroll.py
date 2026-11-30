"""Enrollment: collect several samples of the owner's voice and turn them into a voiceprint."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

import numpy as np

from .config import VerificationConfig
from .embedder import SpeakerEmbedder, normalize
from .quality import QualityReport, assess_quality, to_float32
from .store import VoiceAuthStore, Voiceprint, centroid_of

PROMPTS = [
    "Hey Cole, turn on the red light.",
    "Hey Cole, switch off all the lights please.",
    "Hey Cole, make the buzzer beep twice.",
    "Hey Cole, blink the green light for a few seconds.",
    "Hey Cole, what is the status of the hardware?",
]


CONSISTENT_MIN = 0.5     # every sample must score at least this against the others to save


@dataclass
class SampleResult:
    accepted: bool
    message: str
    quality: Optional[QualityReport] = None


@dataclass
class EnrollmentReport:
    n_samples: int
    loo_scores: List[float]          # each sample scored against the centroid of the OTHER samples
    suggested_threshold: Optional[float]   # None when the samples are too inconsistent to suggest one
    warnings: List[str] = field(default_factory=list)

    @property
    def min_score(self) -> float:
        return min(self.loo_scores)

    @property
    def mean_score(self) -> float:
        return float(np.mean(self.loo_scores))

    @property
    def worst_index(self) -> int:
        return int(np.argmin(self.loo_scores))

    @property
    def consistent(self) -> bool:
        return self.min_score >= CONSISTENT_MIN


class EnrollmentSession:
    def __init__(self, cfg: VerificationConfig, embedder: SpeakerEmbedder):
        self.cfg = cfg
        self.embedder = embedder
        self.embeddings: List[np.ndarray] = []
        self.durations: List[float] = []

    @property
    def count(self) -> int:
        return len(self.embeddings)

    @property
    def complete(self) -> bool:
        return self.count >= self.cfg.enrollment_samples

    def add_sample(self, audio: np.ndarray, sample_rate: int) -> SampleResult:
        q = assess_quality(audio, sample_rate, self.cfg)
        if not q.ok:
            return SampleResult(False, q.hint(), q)
        dur = len(audio) / sample_rate
        if dur < self.cfg.enrollment_min_seconds:
            return SampleResult(False, "Too short for enrollment - read the whole sentence.", q)
        self.embeddings.append(self.embedder.embed(to_float32(np.asarray(audio)), sample_rate))
        self.durations.append(dur)
        return SampleResult(True, "Sample accepted.", q)

    def drop_sample(self, index: int) -> None:
        del self.embeddings[index]
        del self.durations[index]

    def discard_last(self) -> None:
        if self.embeddings:
            self.embeddings.pop()
            self.durations.pop()

    def analyze(self) -> EnrollmentReport:
        n = self.count
        if n < 3:
            raise ValueError("need at least 3 samples to check consistency")
        loo = []
        for i in range(n):
            others = [e for j, e in enumerate(self.embeddings) if j != i]
            loo.append(float(np.dot(self.embeddings[i], centroid_of(others))))
        consistent = min(loo) >= CONSISTENT_MIN
        suggested = float(np.clip(round(min(loo) - 0.05, 2), 0.30, 0.80)) if consistent else None
        warnings = []
        if not consistent:
            warnings.append(
                f"Sample {int(np.argmin(loo)) + 1} is very different from the others (scored {min(loo):.2f}): "
                "different distance, background noise, or a very quiet recording.")
        elif float(np.mean(loo)) < self.cfg.acceptance_threshold:
            warnings.append(
                f"Your own samples average {np.mean(loo):.2f}, below acceptance_threshold "
                f"({self.cfg.acceptance_threshold:.2f}); you would often be rejected. "
                f"Lower acceptance_threshold (suggested about {suggested:.2f}).")
        return EnrollmentReport(n, loo, suggested, warnings)

    def save(self, store: VoiceAuthStore) -> Voiceprint:
        if not self.complete:
            raise ValueError(f"need {self.cfg.enrollment_samples} samples, have {self.count}")
        return store.save_enrollment(self.embeddings, self.durations, self.embedder.model_id)


NextSample = Callable[[str, int, int], Optional[Tuple[np.ndarray, int]]]


def run_enrollment(sess: EnrollmentSession, next_sample: NextSample, say: Callable[[str], None],
                   max_fix_rounds: int = 3) -> EnrollmentReport:
    """Collect samples until complete; if one sample doesn't match the others, drop it and
    record that one again (up to max_fix_rounds times). Returns the final report - check
    report.consistent before saving. next_sample(prompt, n, total) -> (audio, rate) or None on timeout."""
    def fill():
        while not sess.complete:
            prompt = PROMPTS[sess.count % len(PROMPTS)]
            got = next_sample(prompt, sess.count + 1, sess.cfg.enrollment_samples)
            if got is None:
                say("  (nothing heard - check your microphone)")
                continue
            res = sess.add_sample(*got)
            detail = ""
            if not res.accepted and res.quality is not None:
                detail = f" (heard {res.quality.duration_s:.1f} s, level {res.quality.speech_rms:.3f})"
            say(f"  {res.message}{detail}")

    fill()
    for rnd in range(max_fix_rounds + 1):
        rep = sess.analyze()
        if rep.consistent or rnd == max_fix_rounds:
            return rep
        say(f"\nSample {rep.worst_index + 1} didn't match the others (score {rep.min_score:.2f}) - "
            "recording a replacement.")
        sess.drop_sample(rep.worst_index)
        fill()
    return rep
