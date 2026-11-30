"""Microphone capture (Part 4): 16 kHz mono int16, delivered as exact 32 ms frames."""
from __future__ import annotations

import logging
import queue
import threading
from typing import Callable, Optional

import numpy as np

from .config import AudioConfig
from .devices import get_sd, resolve_device

log = logging.getLogger("heycole.audio")


class MicStream:
    def __init__(self, cfg: AudioConfig, device=None, stream_factory: Optional[Callable] = None,
                 max_queue_frames: int = 400):
        self._cfg = cfg
        self._device_spec = cfg.input_device if device is None else device
        self._factory = stream_factory
        self._q: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=max_queue_frames)
        self._stream = None
        self._muted = threading.Event()
        self.dropped_frames = 0
        self.status_flags = 0

    # called on PortAudio's audio thread - keep it tiny, never block
    def _callback(self, indata, frames, time_info, status):
        if status:
            self.status_flags += 1
        if self._muted.is_set():
            return
        frame = np.array(indata[:, 0] if indata.ndim == 2 else indata, dtype=np.int16, copy=True)
        try:
            self._q.put_nowait(frame)
        except queue.Full:
            try:
                self._q.get_nowait()      # drop oldest, keep latency bounded
            except queue.Empty:
                pass
            self.dropped_frames += 1
            try:
                self._q.put_nowait(frame)
            except queue.Full:
                pass

    def start(self) -> None:
        if self._stream is not None:
            return
        factory = self._factory
        device = None
        if factory is None:
            sd = get_sd()
            device = resolve_device(self._device_spec, "input")
            factory = sd.InputStream
        self._stream = factory(
            samplerate=self._cfg.sample_rate, channels=1, dtype="int16",
            blocksize=self._cfg.frame_samples, device=device, callback=self._callback,
        )
        self._stream.start()

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            finally:
                self._stream = None

    def read(self, timeout: float = 0.1) -> Optional[np.ndarray]:
        try:
            return self._q.get(timeout=timeout)
        except queue.Empty:
            return None

    def set_muted(self, muted: bool) -> None:
        if muted:
            self._muted.set()
        else:
            self._muted.clear()
        self.clear()

    @property
    def muted(self) -> bool:
        return self._muted.is_set()

    def clear(self) -> None:
        try:
            while True:
                self._q.get_nowait()
        except queue.Empty:
            pass
