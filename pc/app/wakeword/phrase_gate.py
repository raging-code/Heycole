"""Wake by phrase: "Hey Cole" recognised from the transcript, no trained model needed (Part 13a).

openWakeWord can only hear the phrase it was trained on. Until a hey_cole.onnx exists, this gate listens
the other way round: every utterance the microphone pipeline cuts out is transcribed (speech-to-text),
and only an utterance that STARTS with the wake phrase ("hey cole", "ok cole", "cole, ...") is passed on.

    "Hey Cole, turn on the red light"   one breath  -> delivered at once
    "Hey Cole" ... pause ... "turn on"  armed for listen_window_seconds, the next utterance is delivered

It hands the rest of the voice loop the same CommandUtterance the model-based WakeGate does.

PRIVACY: unlike the model gate, this one turns EVERY detected utterance (anyone's voice, before the speaker
check) into text. That text lives in memory only for the phrase check: it is never saved, never sent to the
dashboard and never printed unless you set wakeword.phrase_debug. Utterances that do not start with the phrase
are dropped. Once hey_cole.onnx exists, mode "auto" switches back to the model gate (no transcription).
"""
from __future__ import annotations

import logging
import re
import threading
import time
from typing import Callable, Iterable, Optional

import numpy as np

from ..audio.segmenter import Utterance
from .detector import WakeEvent
from .gate import CommandUtterance

log = logging.getLogger("heycole.wakeword")


def match_wake_phrase(text: str, names: Iterable[str]) -> Optional[str]:
    """If `text` starts with the wake phrase, return what follows it ("" if nothing). Otherwise None."""
    from ..asr.wake_phrase import strip_wake_phrase      # imported here so `import app.wakeword` stays light
    clean = (text or "").strip()
    if not clean:
        return None
    rest = strip_wake_phrase(clean, names)
    return rest if rest != clean else None


def join_utterances(first: Utterance, second: Utterance, gap_s: float = 0.2) -> Utterance:
    """Two pieces of one sentence ("Hey Cole ..." and "... turn on the red light") as one utterance (Part 13c)."""
    gap = np.zeros(int(gap_s * first.sample_rate), dtype=np.int16)
    audio = np.concatenate([np.asarray(first.audio, dtype=np.int16), gap, np.asarray(second.audio, dtype=np.int16)])
    return Utterance(audio=audio, sample_rate=first.sample_rate, started_at=first.started_at,
                     duration_s=len(audio) / first.sample_rate, reason=second.reason,
                     speech_ms=first.speech_ms + second.speech_ms,
                     start_frame=first.start_frame, end_frame=second.end_frame)


class PhraseGate:
    def __init__(self, pipeline, transcriber, audio_cfg, cfg, names: Iterable[str],
                 on_wake: Optional[Callable[[WakeEvent], None]] = None,
                 on_state: Optional[Callable[[str], None]] = None,
                 on_ignored: Optional[Callable[[str], None]] = None,
                 on_heard: Optional[Callable[[str, float], None]] = None):
        self._pipe = pipeline
        self._tr = transcriber
        self._cfg = cfg
        self._names = list(names)
        self._frame_s = audio_cfg.frame_ms / 1000
        self._lock = threading.Lock()
        self._armed_until = -1
        self._armed_wake: Optional[WakeEvent] = None
        self._armed_utt: Optional[Utterance] = None      # the wake fragment, kept when phrase_join_fragments is on
        self.on_heard = on_heard          # called with (text, seconds) for EVERY transcribed utterance (debug only)
        self.on_wake = on_wake
        self.on_state = on_state          # "idle" | "awaiting_command"
        self.on_ignored = on_ignored      # called with the text of an utterance that was not for Cole (debug only)
        self.ignored_utterances = 0
        self.reuse_transcript = True      # Part 14: False when this gate uses a smaller model than the commands do
        self.last_transcribe_s = 0.0      # Part 13e: how long the last transcription took (shown with phrase_debug)
        pipeline.add_reset_hook(self.reset)

    def reset(self) -> None:
        with self._lock:
            self._set_armed(None)

    def _set_armed(self, until_frame: Optional[int], wake: Optional[WakeEvent] = None,
                   utt: Optional[Utterance] = None) -> None:
        was = self._armed_until >= 0
        self._armed_until = -1 if until_frame is None else until_frame
        self._armed_wake = wake if until_frame is not None else None
        self._armed_utt = utt if until_frame is not None else None
        if (until_frame is not None) != was and self.on_state:
            self.on_state("awaiting_command" if until_frame is not None else "idle")

    def _expire(self) -> None:
        # Part 13e: never expire while the user is mid-sentence or a finished utterance is still waiting in the
        # queue. The window is judged by when the command STARTED (in _judge), not by the clock at this moment:
        # a command begun inside the window used to be thrown away if it finished after the window closed.
        out = getattr(self._pipe, "_out", None)
        if self._pipe.segmenter.speaking or (out is not None and not out.empty()):
            return
        now = self._pipe.segmenter.frames_seen
        with self._lock:
            if self._armed_until >= 0 and now > self._armed_until:
                self._set_armed(None)

    def _ignore(self, text: str = "") -> None:
        self.ignored_utterances += 1
        if self.on_ignored and text:
            try:
                self.on_ignored(text)
            except Exception:
                pass

    def _judge(self, utt) -> Optional[CommandUtterance]:
        with self._lock:
            if self._armed_until >= 0 and utt.start_frame <= self._armed_until:
                wake, first = self._armed_wake, self._armed_utt
                self._set_armed(None)
                if self._cfg.phrase_join_fragments and first is not None:
                    # Part 13c: hand on "Hey Cole ..." + the rest as ONE utterance. The speaker check gets all of it
                    # (a short command alone is "too short to recognise your voice") and the voice chain removes the
                    # wake phrase from the text, exactly as for a sentence said in one breath.
                    return CommandUtterance(join_utterances(first, utt), wake, followup=False,
                                            seconds_after_wake=utt.duration_s, command_audio=utt.audio)
                return CommandUtterance(utt, wake, followup=True, seconds_after_wake=0.0)
            if self._armed_until >= 0:
                self._set_armed(None)            # Part 13e: this utterance began after the window closed
        if utt.duration_s > self._cfg.phrase_max_utterance_seconds:
            self._ignore()                       # a wake phrase plus a command is short: skip long speech unread
            return None
        tr = self._tr.transcribe(utt.audio, utt.sample_rate)      # slow part: outside the lock
        self.last_transcribe_s = getattr(tr, "processing_s", 0.0) or 0.0
        rest = match_wake_phrase(tr.text, self._names) if tr.ok else None
        if self.on_heard:
            try:
                self.on_heard(tr.text if tr.ok else "", utt.duration_s)
            except Exception:
                pass
        if rest is None:
            self._ignore(tr.text if tr.ok else "")
            return None
        wake = WakeEvent(score=1.0, frame=utt.start_frame, model=f"phrase:{self._cfg.phrase}")
        log.info("Wake phrase heard")
        if self.on_wake:
            self.on_wake(wake)
        has_words = bool(re.search(r"\w", rest))
        too_short = (self._cfg.phrase_join_fragments and has_words
                     and utt.duration_s < self._cfg.phrase_min_command_seconds)
        if has_words and not too_short:
            # wake_offset_s stays 0: there is no timing to cut the audio at, so the voice chain transcribes
            # the whole utterance and removes the wake phrase from the TEXT (asr.wake_phrase_names).
            return CommandUtterance(utt, wake, followup=False, seconds_after_wake=utt.duration_s,
                                    transcript=tr if self.reuse_transcript else None,
                                    fast_transcript=None if self.reuse_transcript else tr)
        until = utt.end_frame + int(self._cfg.listen_window_seconds / self._frame_s)
        with self._lock:
            self._set_armed(until, wake, utt if self._cfg.phrase_join_fragments else None)
        return None

    def get_command(self, timeout: Optional[float] = None) -> Optional[CommandUtterance]:
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            self._expire()
            remaining = 0.25 if deadline is None else min(0.25, deadline - time.monotonic())
            if remaining <= 0:
                return None
            utt = self._pipe.get_utterance(timeout=remaining)
            if utt is None:
                continue
            cmd = self._judge(utt)
            if cmd:
                return cmd
