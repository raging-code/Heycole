"""Part 24: an unrecognised voice is reported as unrecognised, also when nobody is enrolled."""
from pathlib import Path

from app.asr.chain import Outcome, VoiceInput
from app.verification import AttemptTracker, Band, VerificationResult


class _Cmd:
    class utterance:
        audio = None
        sample_rate = 16000


class _Verifier:
    def __init__(self, band):
        self.band = band

    def verify_utterance(self, utt):
        return VerificationResult(self.band, None if self.band is Band.NOT_ENROLLED else 0.1, None)


def _hint(band):
    return VoiceInput(_Verifier(band), AttemptTracker(3, count_not_enrolled=True), None, []).process(_Cmd()).hint


def test_nobody_enrolled_says_unrecognised_not_enrolled():
    hint = _hint(Band.NOT_ENROLLED)
    assert hint == "I don't recognise that voice."
    assert "enrol" not in hint.lower()


def test_it_is_the_same_sentence_as_for_a_stranger():
    assert _hint(Band.NOT_ENROLLED) == _hint(Band.FAILED)


def test_the_outcomes_and_the_lock_are_unchanged():
    vi = VoiceInput(_Verifier(Band.NOT_ENROLLED), AttemptTracker(3, count_not_enrolled=True), None, [])
    kinds = [vi.process(_Cmd()).kind for _ in range(4)]
    assert kinds == [Outcome.NOT_ENROLLED, Outcome.NOT_ENROLLED, Outcome.LOCKED, Outcome.LOCKED]


def test_the_console_prints_unrecognised_for_both():
    src = (Path(__file__).resolve().parents[1] / "app" / "interpreter" / "__main__.py").read_text(encoding="utf-8")
    assert "UNRECOGNISED" in src and "Outcome.REJECTED, Outcome.NOT_ENROLLED" in src
