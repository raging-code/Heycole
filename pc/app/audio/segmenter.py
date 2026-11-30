"""Turns a stream of 32 ms frames into complete utterances (Part 4).

Pure logic (no audio hardware) so it is fully unit-tested.

    idle --(start_speech_ms of speech)--> speaking --(end_silence_ms of silence)--> emit
    * pre-roll keeps pre_roll_ms of audio from before speech was detected
    * utterances with less than min_speech_ms of actual speech are discarded
    * utterances longer than max_utterance_seconds are cut and emitted (reason='max_length')
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from typing import Optional

import numpy as np

from .config import AudioConfig


@dataclass
class Utterance:
    audio: np.ndarray          # int16 mono
    sample_rate: int
    started_at: float          # time.monotonic() when speech was detected
    duration_s: float
    reason: str                # "silence" | "max_length"
    speech_ms: int = 0
    start_frame: int = 0       # global frame index of the first frame in `audio` (Part 5)
    end_frame: int = 0         # global frame index of the last frame in `audio`

    def to_float32(self) -> np.ndarray:
        return self.audio.astype(np.float32) / 32768.0


class UtteranceSegmenter:
    def __init__(self, vad, cfg: AudioConfig):
        self._vad = vad
        self._cfg = cfg
        self._pre = deque(maxlen=cfg.frames(cfg.pre_roll_ms))
        self._start_frames = cfg.frames(cfg.start_speech_ms)
        self._end_frames = cfg.frames(cfg.end_silence_ms)
        self._max_frames = int(cfg.max_utterance_seconds * 1000 / cfg.frame_ms)
        self._trail_keep = cfg.frames(150)  # keep a little trailing silence for ASR
        self.last_prob = 0.0
        self.frames_seen = 0    # global frame counter; never reset (lets other stages align events)
        self.reset()

    @property
    def speaking(self) -> bool:
        return self._speaking

    def reset(self) -> None:
        self._pre.clear()
        self._buf: list = []
        self._speaking = False
        self._run = 0           # consecutive speech frames while idle
        self._silence = 0       # consecutive silent frames while speaking
        self._speech_frames = 0
        self._started_at = 0.0
        self._start_idx = 0
        self._vad.reset()

    def feed(self, frame: np.ndarray) -> Optional[Utterance]:
        idx = self.frames_seen
        self.frames_seen += 1
        prob = self._vad.speech_prob(frame)
        self.last_prob = prob
        is_speech = prob >= self._cfg.vad_threshold

        if not self._speaking:
            self._pre.append(frame)
            self._run = self._run + 1 if is_speech else 0
            if self._run >= self._start_frames:
                self._speaking = True
                self._buf = list(self._pre)
                self._speech_frames = self._run
                self._silence = 0
                self._started_at = time.monotonic()
                self._start_idx = idx - len(self._buf) + 1
            return None

        self._buf.append(frame)
        if is_speech:
            self._silence = 0
            self._speech_frames += 1
        else:
            self._silence += 1

        if self._silence >= self._end_frames:
            return self._finish("silence")
        if len(self._buf) >= self._max_frames:
            return self._finish("max_length")
        return None

    def _finish(self, reason: str) -> Optional[Utterance]:
        buf = self._buf
        if reason == "silence" and self._silence > self._trail_keep:
            buf = buf[: len(buf) - (self._silence - self._trail_keep)]
        speech_ms = self._speech_frames * self._cfg.frame_ms
        started = self._started_at
        start_idx = self._start_idx
        self.reset()
        if speech_ms < self._cfg.min_speech_ms:
            return None
        audio = np.concatenate(buf).astype(np.int16)
        return Utterance(
            audio=audio, sample_rate=self._cfg.sample_rate, started_at=started,
            duration_s=len(audio) / self._cfg.sample_rate, reason=reason, speech_ms=speech_ms,
            start_frame=start_idx, end_frame=start_idx + len(buf) - 1,
        )
