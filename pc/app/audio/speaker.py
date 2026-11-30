"""Speaker output (Part 4). Part 10 (TTS) plays Piper audio through this."""
from __future__ import annotations

import numpy as np

from .config import AudioConfig
from .devices import get_sd, resolve_device


def make_tone(freq: float = 440.0, seconds: float = 1.0, sample_rate: int = 16000, volume: float = 0.3):
    t = np.arange(int(seconds * sample_rate)) / sample_rate
    fade = np.minimum(1.0, np.minimum(t, seconds - t) / 0.02)   # 20 ms fades avoid clicks
    return (np.sin(2 * np.pi * freq * t) * volume * fade * 32767).astype(np.int16)


class Speaker:
    def __init__(self, cfg: AudioConfig, device=None):
        self._cfg = cfg
        self._device_spec = cfg.output_device if device is None else device

    def play(self, audio: np.ndarray, sample_rate: int, blocking: bool = True) -> None:
        sd = get_sd()
        device = resolve_device(self._device_spec, "output")
        sd.play(audio, samplerate=sample_rate, device=device)
        if blocking:
            sd.wait()

    def stop(self) -> None:
        get_sd().stop()
