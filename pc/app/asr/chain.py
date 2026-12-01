"""voice -> text: wake gate output -> speaker check -> transcription (Parts 5, 6, 9a joined).

    vi = VoiceInput(verifier, AttemptTracker(3), transcriber, cfg.wake_phrase_names)
    outcome = vi.process(gate.get_command())
    if outcome.kind is Outcome.COMMAND: ...outcome.text...

Speech is transcribed ONLY after the speaker check accepts it: audio from a voice that is not the
owner's is never turned into text.
"""
from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import Optional

from ..verification import AttemptTracker, Band, VerificationResult
from .transcriber import Transcript, Transcriber
from .wake_phrase import strip_wake_phrase
from .wake_trim import trim_command


class Outcome(str, enum.Enum):
    COMMAND = "command"            # owner recognised and we have command text
    RETRY = "retry"                # audio too short/quiet/distorted: try again (not a failed attempt)
    REJECTED = "rejected"          # clear audio, not the owner: 1 failed attempt
    LOCKED = "locked"              # too many failed attempts in a row
    NOT_ENROLLED = "not_enrolled"  # no voiceprint yet
    NO_SPEECH = "no_speech"        # owner recognised but nothing usable was transcribed


@dataclass(frozen=True)
class CommandOutcome:
    kind: Outcome
    text: str
    hint: str                      # short sentence the voice layer can speak
    locked: bool
    verification: VerificationResult
    transcript: Optional[Transcript] = None
    cut_s: float = 0.0             # seconds of wake word removed from the start of the audio (0 = none)


class VoiceInput:
    def __init__(self, verifier, tracker: AttemptTracker, transcriber: Transcriber, wake_names,
                 trim: bool = True, trim_before_s: float = 0.30, trim_after_s: float = 0.10):
        self.verifier = verifier
        self.tracker = tracker
        self.transcriber = transcriber
        self.wake_names = list(wake_names)
        self.trim = trim
        self.trim_before_s = trim_before_s
        self.trim_after_s = trim_after_s

    def process(self, cmd) -> CommandOutcome:
        utt = cmd.utterance
        r = self.verifier.verify_utterance(utt)
        locked = self.tracker.record(r)

        cut = 0.0

        def out(kind, hint, text="", tr=None):
            return CommandOutcome(kind, text, hint, self.tracker.locked, r, tr, cut)

        if r.band is Band.NOT_ENROLLED:
            return out(Outcome.NOT_ENROLLED, "Your voice is not enrolled yet.")
        if r.band is Band.VERY_LOW:
            return out(Outcome.RETRY, r.quality.hint() if r.quality else "Please try again.")
        if r.band is Band.FAILED:
            if locked:
                return out(Outcome.LOCKED, "Too many failed attempts. I am locked.")
            return out(Outcome.REJECTED, "I don't recognise that voice.")
        # The speaker check above used the WHOLE utterance (more audio = a more reliable score).
        # Only the transcription gets the audio with the wake word cut off.
        audio = utt.audio
        tr = getattr(cmd, "transcript", None)            # Part 13e: the phrase gate already transcribed this utterance
        rest = getattr(cmd, "command_audio", None)       # Part 13e: joined "Hey Cole ..." + rest: transcribe only the rest
        if rest is not None:
            audio, tr = rest, None
        elif tr is None and self.trim:
            t = trim_command(cmd, self.trim_before_s, self.trim_after_s)
            audio, cut = t.audio, t.cut_s
        if tr is None:
            tr = self.transcriber.transcribe(audio, utt.sample_rate)
        if not tr.ok:
            return out(Outcome.NO_SPEECH, "Sorry, I didn't catch that.", tr=tr)
        text = tr.text if getattr(cmd, "followup", False) else strip_wake_phrase(tr.text, self.wake_names)
        if not text:
            return out(Outcome.NO_SPEECH, "Sorry, I didn't catch that.", tr=tr)
        return out(Outcome.COMMAND, "", text=text, tr=tr)
