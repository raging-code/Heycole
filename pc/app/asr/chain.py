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
                 trim: bool = True, trim_before_s: float = 0.30, trim_after_s: float = 0.10,
                 fast_transcriber=None, fast_accept=None):
        self.verifier = verifier
        self.fast_transcriber = fast_transcriber   # Part 15: small model tried first (after the speaker check)
        self.fast_accept = fast_accept             # Part 15: fn(text) -> True when that text is a clear action
        self.last_fast_text = ""                   # Part 16: what the small model heard when its text was not used
        self.last_path = "full"                    # Part 15: "fast" | "full" | "reused" (for the timing line)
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

        if locked and not getattr(self.tracker, "voice_unlocks", True):     # Part 21: nothing gets through while locked
            return out(Outcome.LOCKED, "I am locked. Enter the admin password on the dashboard.")
        if r.band is Band.NOT_ENROLLED:
            if locked:                                     # Part 20: counted like any unrecognised voice
                return out(Outcome.LOCKED, "Too many unrecognised voices. I am locked.")
            return out(Outcome.NOT_ENROLLED, "I don't recognise that voice.")     # Part 24: same words as a stranger's voice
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
        self.last_path = "reused" if tr is not None else "full"
        self.last_fast_text = ""
        if tr is None:
            tr = self._fast(cmd, audio, utt.sample_rate)
            if tr is not None:
                self.last_path = "fast"
        if tr is None:
            tr = self.transcriber.transcribe(audio, utt.sample_rate)
        if not tr.ok:
            return out(Outcome.NO_SPEECH, "Sorry, I didn't catch that.", tr=tr)
        text = tr.text if getattr(cmd, "followup", False) else strip_wake_phrase(tr.text, self.wake_names)
        if not text:
            return out(Outcome.NO_SPEECH, "Sorry, I didn't catch that.", tr=tr)
        return out(Outcome.COMMAND, "", text=text, tr=tr)

    def _fast(self, cmd, audio, sample_rate):
        """Part 15: the small model's transcript, but only when it is a clear action; otherwise None (use the full model).
        Runs after the speaker check, so audio from another voice is never transcribed."""
        if self.fast_transcriber is None or self.fast_accept is None:
            return None
        ft = getattr(cmd, "fast_transcript", None)
        if ft is None:
            ft = self.fast_transcriber.transcribe(audio, sample_rate)
        if not getattr(ft, "ok", False):
            return None
        text = ft.text if getattr(cmd, "followup", False) else strip_wake_phrase(ft.text, self.wake_names)
        self.last_fast_text = text
        try:
            if text and self.fast_accept(text):
                self.last_fast_text = ""
                return ft
            return None
        except Exception:
            return None
