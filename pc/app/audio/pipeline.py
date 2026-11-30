"""Mic -> VAD -> utterances, with half-duplex speaker muting (Part 4).

Half-duplex: while Cole is speaking, the mic is muted (and for unmute_tail_ms
afterwards) so Cole never hears and reacts to its own voice. Later parts
(wake word, ASR, voice loop) consume utterances from here.

    pipe = AudioPipeline(load_audio_config())
    pipe.start()
    utt = pipe.get_utterance(timeout=10)        # blocking
    utt = await pipe.next_utterance()           # asyncio
    pipe.speak(audio_int16, 22050)              # mutes the mic while playing
    pipe.stop()
"""
from __future__ import annotations

import asyncio
import logging
import queue
import threading
import time
from typing import Callable, Optional

import numpy as np

from .capture import MicStream
from .config import AudioConfig
from .segmenter import Utterance, UtteranceSegmenter
from .speaker import Speaker
from .vad import make_vad

log = logging.getLogger("heycole.audio")


class AudioPipeline:
    def __init__(self, cfg: AudioConfig, vad=None, mic: Optional[MicStream] = None,
                 speaker: Optional[Speaker] = None,
                 on_level: Optional[Callable[[float, float, bool], None]] = None):
        self.cfg = cfg
        self.vad = vad or make_vad(cfg)
        self.segmenter = UtteranceSegmenter(self.vad, cfg)
        self.mic = mic or MicStream(cfg)
        self.speaker = speaker or Speaker(cfg)
        self.on_level = on_level           # (rms 0-1, speech_prob, speaking) per frame
        self._out: "queue.Queue[Utterance]" = queue.Queue()
        self._frame_hooks: list = []     # fn(frame, frame_index), runs on the pipeline thread
        self._reset_hooks: list = []     # fn(), runs when the mic is un-muted after speak()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def add_frame_hook(self, fn: Callable[[np.ndarray, int], None]) -> None:
        """Tap every mic frame (e.g. the wake-word detector). Keep fn fast; exceptions are logged."""
        self._frame_hooks.append(fn)

    def add_reset_hook(self, fn: Callable[[], None]) -> None:
        self._reset_hooks.append(fn)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self.mic.start()
        self._thread = threading.Thread(target=self._run, name="audio-pipeline", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        self.mic.stop()

    def _run(self) -> None:
        while not self._stop.is_set():
            frame = self.mic.read(timeout=0.1)
            if frame is None:
                continue
            try:
                utt = self.segmenter.feed(frame)
            except Exception:
                log.exception("segmenter failed; resetting")
                self.segmenter.reset()
                continue
            idx = self.segmenter.frames_seen - 1
            for hook in self._frame_hooks:
                try:
                    hook(frame, idx)
                except Exception:
                    log.exception("frame hook failed")
            if self.on_level:
                rms = float(np.sqrt(np.mean((frame.astype(np.float32) / 32768.0) ** 2)))
                self.on_level(rms, self.segmenter.last_prob, self.segmenter.speaking)
            if utt:
                self._out.put(utt)

    def get_utterance(self, timeout: Optional[float] = None) -> Optional[Utterance]:
        try:
            return self._out.get(timeout=timeout)
        except queue.Empty:
            return None

    async def next_utterance(self) -> Utterance:
        loop = asyncio.get_running_loop()
        while True:
            utt = await loop.run_in_executor(None, self.get_utterance, 0.25)
            if utt:
                return utt

    def speak(self, audio: np.ndarray, sample_rate: int) -> None:
        """Play audio with the mic muted (half-duplex)."""
        self.mic.set_muted(True)
        try:
            self.speaker.play(audio, sample_rate, blocking=True)
        finally:
            time.sleep(self.cfg.unmute_tail_ms / 1000)
            self.segmenter.reset()
            for hook in self._reset_hooks:
                try:
                    hook()
                except Exception:
                    log.exception("reset hook failed")
            self.mic.set_muted(False)
