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


class PhraseGate:
    def __init__(self, pipeline, transcriber, audio_cfg, cfg, names: Iterable[str],
                 on_wake: Optional[Callable[[WakeEvent], None]] = None,
                 on_state: Optional[Callable[[str], None]] = None,
                 on_ignored: Optional[Callable[[str], None]] = None):
        self._pipe = pipeline
        self._tr = transcriber
        self._cfg = cfg
        self._names = list(names)
        self._frame_s = audio_cfg.frame_ms / 1000
        self._lock = threading.Lock()
        self._armed_until = -1
        self._armed_wake: Optional[WakeEvent] = None
        self.on_wake = on_wake
        self.on_state = on_state          # "idle" | "awaiting_command"
        self.on_ignored = on_ignored      # called with the text of an utterance that was not for Cole (debug only)
        self.ignored_utterances = 0
        pipeline.add_reset_hook(self.reset)

    def reset(self) -> None:
        with self._lock:
            self._set_armed(None)

    def _set_armed(self, until_frame: Optional[int], wake: Optional[WakeEvent] = None) -> None:
        was = self._armed_until >= 0
        self._armed_until = -1 if until_frame is None else until_frame
        self._armed_wake = wake if until_frame is not None else None
        if (until_frame is not None) != was and self.on_state:
            self.on_state("awaiting_command" if until_frame is not None else "idle")

    def _expire(self) -> None:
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
                wake = self._armed_wake
                self._set_armed(None)
                return CommandUtterance(utt, wake, followup=True, seconds_after_wake=0.0)
        if utt.duration_s > self._cfg.phrase_max_utterance_seconds:
            self._ignore()                       # a wake phrase plus a command is short: skip long speech unread
            return None
        tr = self._tr.transcribe(utt.audio, utt.sample_rate)      # slow part: outside the lock
        rest = match_wake_phrase(tr.text, self._names) if tr.ok else None
        if rest is None:
            self._ignore(tr.text if tr.ok else "")
            return None
        wake = WakeEvent(score=1.0, frame=utt.start_frame, model=f"phrase:{self._cfg.phrase}")
        log.info("Wake phrase heard")
        if self.on_wake:
            self.on_wake(wake)
        if re.search(r"\w", rest):
            # wake_offset_s stays 0: there is no timing to cut the audio at, so the voice chain transcribes
            # the whole utterance and removes the wake phrase from the TEXT (asr.wake_phrase_names).
            return CommandUtterance(utt, wake, followup=False, seconds_after_wake=utt.duration_s)
        until = utt.end_frame + int(self._cfg.listen_window_seconds / self._frame_s)
        with self._lock:
            self._set_armed(until, wake)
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
