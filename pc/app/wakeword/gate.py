"""Wake gate: only utterances that follow "Hey Cole" are passed on (Part 5).

Sits between the AudioPipeline (frames + utterances) and everything downstream
(speaker verification, ASR...). Frame indices from the pipeline keep the wake event and
the utterance aligned, so it works for both ways people talk:

  1. "Hey Cole, turn on the red light"   one breath -> the utterance contains the wake word
                                          AND enough speech after it -> delivered at once.
  2. "Hey Cole" ... pause ... "turn on"  the first utterance has (almost) nothing after the wake
                                          word -> the gate stays armed for listen_window_seconds
                                          and delivers the NEXT utterance as a follow-up.

Anything spoken while the gate is not armed is ignored (never leaves this module).
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

from ..audio.config import AudioConfig
from ..audio.segmenter import Utterance
from .detector import WakeEvent, WakeWordDetector

log = logging.getLogger("heycole.wakeword")

TRAIL_KEPT_S = 0.15   # trailing silence the segmenter keeps on 'silence' endings


@dataclass
class CommandUtterance:
    utterance: Utterance
    wake: WakeEvent
    followup: bool               # True = spoken after a wake-word-only utterance
    seconds_after_wake: float    # speech after the wake word (0 for follow-ups: all of it counts)
    wake_offset_s: float = 0.0   # seconds from the start of the utterance audio to the wake detection (0 = unknown / follow-up)
    transcript: object = None    # Part 13e: text the phrase gate already has for this utterance (skips a second transcription)
    command_audio: object = None # Part 13e: joined "Hey Cole ..." + rest: only the REST is transcribed (audio of the rest)
    fast_transcript: object = None  # Part 15: text from the small wake model; used after the speaker check when it is a clear action


class WakeGate:
    def __init__(self, pipeline, detector: WakeWordDetector, audio_cfg: AudioConfig,
                 on_wake: Optional[Callable[[WakeEvent], None]] = None,
                 on_state: Optional[Callable[[str], None]] = None):
        self._pipe = pipeline
        self._det = detector
        self._cfg = detector.cfg
        self._frame_s = audio_cfg.frame_ms / 1000
        self._lock = threading.Lock()
        self._wakes: list[WakeEvent] = []
        self._armed_until = -1
        self._armed_wake: Optional[WakeEvent] = None
        self.on_wake = on_wake          # called on the audio thread: keep it fast
        self.on_state = on_state        # "idle" | "awaiting_command"
        self.ignored_utterances = 0
        pipeline.add_frame_hook(self._on_frame)
        pipeline.add_reset_hook(self.reset)

    # ---- audio thread -----------------------------------------------------
    def _on_frame(self, frame, idx):
        ev = self._det.process(frame, idx)
        if ev:
            log.info("Wake word detected (score %.2f)", ev.score)
            with self._lock:
                self._wakes.append(ev)
            if self.on_wake:
                self.on_wake(ev)

    def reset(self) -> None:
        with self._lock:
            self._wakes.clear()
            self._set_armed(None)
        self._det.reset()

    # ---- consumer ---------------------------------------------------------
    def _set_armed(self, until_frame: Optional[int], wake: Optional[WakeEvent] = None):
        was = self._armed_until >= 0
        self._armed_until = -1 if until_frame is None else until_frame
        self._armed_wake = wake if until_frame is not None else None
        if (until_frame is not None) != was and self.on_state:
            self.on_state("awaiting_command" if until_frame is not None else "idle")

    def _expire(self):
        now = self._pipe.segmenter.frames_seen
        with self._lock:
            if self._armed_until >= 0 and now > self._armed_until:
                self._set_armed(None)
            self._wakes = [w for w in self._wakes if now - w.frame < int(20 / self._frame_s)]

    def _judge(self, utt: Utterance) -> Optional[CommandUtterance]:
        with self._lock:
            inside = [w for w in self._wakes if utt.start_frame <= w.frame <= utt.end_frame + 3]
            self._wakes = [w for w in self._wakes if w.frame > utt.end_frame + 3]
            if inside:
                wake = inside[0]
                tail = TRAIL_KEPT_S if utt.reason == "silence" else 0.0
                after = max(0.0, (utt.end_frame - wake.frame) * self._frame_s - tail)
                if after >= self._cfg.min_command_after_wake_seconds:
                    self._set_armed(None)
                    offset = max(0.0, (wake.frame - utt.start_frame + 1) * self._frame_s)
                    return CommandUtterance(utt, wake, followup=False, seconds_after_wake=after,
                                            wake_offset_s=offset)
                # wake word on its own: stay armed for the follow-up
                until = utt.end_frame + int(self._cfg.listen_window_seconds / self._frame_s)
                self._set_armed(until, wake)
                return None
            if self._armed_until >= 0 and utt.start_frame <= self._armed_until:
                wake = self._armed_wake
                self._set_armed(None)
                return CommandUtterance(utt, wake, followup=True, seconds_after_wake=0.0)
        self.ignored_utterances += 1
        log.debug("Ignored utterance (no wake word)")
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

    async def next_command(self) -> CommandUtterance:
        loop = asyncio.get_running_loop()
        while True:
            cmd = await loop.run_in_executor(None, self.get_command, 0.5)
            if cmd:
                return cmd
