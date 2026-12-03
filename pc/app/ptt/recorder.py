"""Record the microphone while the hold button is down (Part 18).

Runs inside the voice loop (`python -m app.interpreter listen`). A small thread watches the button signal; the audio
pipeline hands every mic frame to `feed`, which keeps them only while the button is held (plus a short pre-roll,
because the browser and the 40 ms poll add a little delay before recording starts).

    ptt = PushToTalk(PttSignal(), 16000, 32)
    pipe.add_frame_hook(ptt.feed)
    pipe.add_reset_hook(ptt.clear_pre_roll)
    ptt.start()
    ...
    if ptt.holding: ...wait...
    utt = ptt.take()           # an Utterance (reason "ptt") once the button is let go
"""
from __future__ import annotations

import collections
import threading
import time
from typing import Callable, Optional

import numpy as np

from ..audio.segmenter import Utterance


class PushToTalk:
    def __init__(self, signal, sample_rate: int = 16000, frame_ms: int = 32, max_seconds: float = 30.0,
                 min_seconds: float = 0.3, pre_roll_ms: int = 200, poll_s: float = 0.04,
                 on_change: Optional[Callable[[bool], None]] = None):
        self.signal = signal
        self.sample_rate = sample_rate
        self.min_seconds = min_seconds
        self.max_frames = max(1, int(max_seconds * 1000 / frame_ms))
        self.poll_s = poll_s
        self.on_change = on_change
        self._pre = collections.deque(maxlen=max(0, round(pre_roll_ms / frame_ms)))
        self._frames: list = []
        self._first_idx = 0
        self._last_idx = 0
        self._started = 0.0
        self._rec = False
        self._latched = False            # a recording was cut at max_seconds: ignore the button until it is let go
        self._done: "collections.deque[Utterance]" = collections.deque()
        self._short = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_beat = 0.0

    # ---- state -------------------------------------------------------------
    @property
    def holding(self) -> bool:
        return self._rec

    def take(self) -> Optional[Utterance]:
        with self._lock:
            return self._done.popleft() if self._done else None

    def take_short(self) -> bool:
        """True once for each press that was let go before min_seconds (a tap, not a hold)."""
        with self._lock:
            if self._short:
                self._short -= 1
                return True
            return False

    # ---- audio (pipeline thread) -------------------------------------------
    def feed(self, frame: np.ndarray, idx: int = 0) -> None:
        with self._lock:
            if not self._rec:
                self._pre.append((frame, idx))
                return
            if not self._frames:
                self._first_idx = idx
            self._frames.append(frame)
            self._last_idx = idx
            full = len(self._frames) >= self.max_frames
        if full:
            self._finish(latch=True)

    def clear_pre_roll(self) -> None:
        with self._lock:
            self._pre.clear()

    # ---- the button (watcher thread, or call tick() yourself in tests) -----
    def tick(self) -> None:
        down = self.signal.is_down()
        if down is None:                 # file unreadable just now: keep what we have
            return
        if down:
            if not self._rec and not self._latched:
                self._begin()
        else:
            self._latched = False
            if self._rec:
                self._finish()

    def _begin(self) -> None:
        with self._lock:
            pre = list(self._pre)
            self._pre.clear()
            self._frames = [f for f, _ in pre]
            self._first_idx = pre[0][1] if pre else 0
            self._last_idx = pre[-1][1] if pre else 0
            self._started = time.monotonic()
            self._rec = True
        if self.on_change:
            self.on_change(True)

    def _finish(self, latch: bool = False) -> None:
        with self._lock:
            if not self._rec:
                return
            self._rec = False
            self._latched = latch
            frames, self._frames = self._frames, []
            if frames:
                audio = np.concatenate([np.asarray(f, dtype=np.int16) for f in frames])
            else:
                audio = np.zeros(0, dtype=np.int16)
            dur = len(audio) / self.sample_rate
            if dur >= self.min_seconds:
                self._done.append(Utterance(
                    audio=audio, sample_rate=self.sample_rate, started_at=self._started, duration_s=dur,
                    reason="ptt", speech_ms=int(dur * 1000), start_frame=self._first_idx, end_frame=self._last_idx))
            else:
                self._short += 1
        if self.on_change:
            self.on_change(False)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
                now = time.monotonic()
                if now - self._last_beat >= 1.0:       # tells the dashboard that the voice loop is running
                    self._last_beat = now
                    self.signal.beat()
            except Exception:
                pass                                   # hold-to-talk must never stop the voice loop
            self._stop.wait(self.poll_s)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="hold-to-talk", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)
        self._thread = None
