"""Two-tier speaker verification (Section 6.2) and the consecutive-failure counter.

    Band            when                                         effect
    VERY_LOW        audio too short / quiet / distorted          retry prompt, NOT a failed attempt
    FAILED          clear audio, score below acceptance          1 failed attempt
    ACCEPTED        score >= acceptance_threshold                owner recognised, counter resets
    NOT_ENROLLED    no voiceprint yet                            setup required, not a failure

NOTE: "very low" is decided by audio quality, not by the score. If a low score also meant "retry",
a stranger's clear voice would never count as a failed attempt and the lockout could never trigger.
"""
from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import Optional

import numpy as np

from .config import VerificationConfig
from .embedder import SpeakerEmbedder, normalize
from .quality import QualityReport, assess_quality, to_float32
from .store import Voiceprint, VoiceprintError


class Band(str, enum.Enum):
    ACCEPTED = "accepted"
    FAILED = "failed"
    VERY_LOW = "very_low"
    NOT_ENROLLED = "not_enrolled"


@dataclass(frozen=True)
class VerificationResult:
    band: Band
    score: Optional[float]            # cosine similarity to the owner's voiceprint (None if not scored)
    quality: Optional[QualityReport]

    @property
    def accepted(self) -> bool:
        return self.band is Band.ACCEPTED

    @property
    def counts_as_failure(self) -> bool:
        return self.band is Band.FAILED

    @property
    def retry(self) -> bool:
        return self.band is Band.VERY_LOW

    def describe(self) -> str:
        s = "" if self.score is None else f" score {self.score:.2f}"
        extra = f" ({self.quality.hint()})" if self.band is Band.VERY_LOW and self.quality else ""
        return f"{self.band.value}{s}{extra}"


class SpeakerVerifier:
    def __init__(self, cfg: VerificationConfig, embedder: SpeakerEmbedder, voiceprint: Optional[Voiceprint]):
        self.cfg = cfg
        self.embedder = embedder
        self.voiceprint = voiceprint
        if voiceprint is not None and voiceprint.model_id != embedder.model_id:
            raise VoiceprintError(
                f"voiceprint was made with '{voiceprint.model_id}' but the active model is "
                f"'{embedder.model_id}' - re-enroll")

    @property
    def enrolled(self) -> bool:
        return self.voiceprint is not None

    def score_embedding(self, emb: np.ndarray) -> float:
        return float(np.clip(np.dot(normalize(emb), self.voiceprint.centroid), -1.0, 1.0))

    def verify(self, audio: np.ndarray, sample_rate: int) -> VerificationResult:
        if self.voiceprint is None:
            return VerificationResult(Band.NOT_ENROLLED, None, None)
        quality = assess_quality(audio, sample_rate, self.cfg)
        if not quality.ok:
            return VerificationResult(Band.VERY_LOW, None, quality)
        score = self.score_embedding(self.embedder.embed(to_float32(np.asarray(audio)), sample_rate))
        band = Band.ACCEPTED if score >= self.cfg.acceptance_threshold else Band.FAILED
        return VerificationResult(band, score, quality)

    def verify_utterance(self, utt) -> VerificationResult:
        return self.verify(utt.audio, utt.sample_rate)


class AttemptTracker:
    """Counts consecutive failed attempts and reports when the system must lock.

    Only FAILED increments. VERY_LOW and NOT_ENROLLED leave the counter alone. ACCEPTED resets it
    and also unlocks (the plan lists "verified owner voice" as one way out of LOCKED). The other
    ways (admin password, recovery code) come with Part 7 and call reset().
    """

    def __init__(self, limit: int, count_not_enrolled: bool = False, voice_unlocks: bool = True):
        self.limit = limit
        # Part 21: False = once locked, even the owner's voice does not unlock; only reset() (admin password) does.
        self.voice_unlocks = voice_unlocks
        # Part 20: with no voice enrolled every voice is unrecognised. The voice loop turns this on so that
        # `limit` unrecognised voices in a row lock Cole even then (default off keeps the old behaviour).
        self.count_not_enrolled = count_not_enrolled
        self.consecutive_failures = 0
        self.locked = False

    def record(self, result: VerificationResult) -> bool:
        if result.band is Band.ACCEPTED:
            if self.locked and not self.voice_unlocks:
                return True                       # Part 21: stays locked until the admin password
            self.consecutive_failures = 0
            self.locked = False
        elif result.band is Band.FAILED or (self.count_not_enrolled and result.band is Band.NOT_ENROLLED):
            self.consecutive_failures += 1
            if self.consecutive_failures >= self.limit:
                self.locked = True
        return self.locked

    def reset(self) -> None:
        self.consecutive_failures = 0
        self.locked = False
