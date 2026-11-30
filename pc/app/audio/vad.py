"""Voice activity detection backends (Part 4).

SileroVad  - the real thing (neural, robust to noise). Needs `pip install silero-vad`.
EnergyVad  - tiny RMS gate. No dependencies; good enough for quick mic checks and tests.

Both take one int16 frame of exactly cfg.frame_samples (512) and return a
speech probability in [0, 1].
"""
from __future__ import annotations

import numpy as np

from .config import AudioConfig


class EnergyVad:
    name = "energy"

    def __init__(self, cfg: AudioConfig):
        self._thr = cfg.energy_threshold

    def speech_prob(self, frame: np.ndarray) -> float:
        x = frame.astype(np.float32) / 32768.0
        rms = float(np.sqrt(np.mean(x * x))) if x.size else 0.0
        return float(min(1.0, rms / (2 * self._thr)))   # rms == threshold -> 0.5

    def reset(self) -> None:
        pass


class SileroVad:
    name = "silero"

    def __init__(self, cfg: AudioConfig):
        try:
            import torch
            from silero_vad import load_silero_vad
        except ImportError as exc:
            raise RuntimeError(
                "Silero VAD is not installed. Run: pip install silero-vad   "
                "(or set audio.vad.backend: energy in pc/config/system.yaml)"
            ) from exc
        torch.set_num_threads(1)
        self._torch = torch
        self._model = load_silero_vad()
        self._sr = cfg.sample_rate
        self._n = cfg.frame_samples

    def speech_prob(self, frame: np.ndarray) -> float:
        if frame.shape[0] != self._n:
            raise ValueError(f"Silero needs frames of {self._n} samples, got {frame.shape[0]}")
        x = self._torch.from_numpy(frame.astype(np.float32) / 32768.0)
        with self._torch.no_grad():
            return float(self._model(x, self._sr).item())

    def reset(self) -> None:
        self._model.reset_states()


def make_vad(cfg: AudioConfig, backend: str | None = None):
    backend = backend or cfg.vad_backend
    if backend == "energy":
        return EnergyVad(cfg)
    if backend == "silero":
        return SileroVad(cfg)
    raise ValueError(f"Unknown VAD backend: {backend!r}")
