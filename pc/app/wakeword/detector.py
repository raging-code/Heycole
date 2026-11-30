"""Streaming wake-word detector on top of openWakeWord (Part 5).

openWakeWord scores audio in 80 ms (1280-sample) chunks. Our pipeline delivers 32 ms
(512-sample) frames, so the detector accumulates frames and scores each full chunk.
Detections are expressed in *pipeline frame indices* so the WakeGate can line them up
with the utterance segmenter exactly.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

import numpy as np

from .config import WakeModelMissing, WakeWordConfig, resolve_model

log = logging.getLogger("heycole.wakeword")

CHUNK = 1280  # 80 ms @ 16 kHz


@dataclass(frozen=True)
class WakeEvent:
    score: float
    frame: int            # pipeline frame index at which the detection fired
    model: str
    placeholder: bool = False


class OpenWakeWordBackend:
    """Thin wrapper so tests can swap in a fake. Imports openWakeWord lazily."""

    def __init__(self, model_spec: str, framework: str = "onnx"):
        try:
            import openwakeword
            from openwakeword.model import Model
        except ImportError as exc:
            raise WakeModelMissing(
                "openWakeWord is not installed. Run: pip install openwakeword") from exc
        self._check_files(openwakeword, model_spec, framework)
        self._m = Model(wakeword_models=[model_spec], inference_framework=framework)
        self.name = next(iter(self._m.models), model_spec)

    @staticmethod
    def _check_files(oww, spec, framework):
        import os
        ext = ".onnx" if framework == "onnx" else ".tflite"
        needed = [f["model_path"].replace(".tflite", ext) for f in oww.FEATURE_MODELS.values()]
        if spec in oww.MODELS:
            needed.append(oww.MODELS[spec]["model_path"].replace(".tflite", ext))
        missing = [p for p in needed if not os.path.exists(p)]
        if missing:
            raise WakeModelMissing(
                "openWakeWord model files are missing. Run: python -m app.wakeword download")

    def predict(self, chunk: np.ndarray) -> float:
        scores = self._m.predict(chunk)
        return float(max(scores.values())) if scores else 0.0

    def reset(self) -> None:
        self._m.reset()


class WakeWordDetector:
    def __init__(self, cfg: WakeWordConfig, backend, frame_samples: int = 512,
                 sample_rate: int = 16000, placeholder: bool = False):
        self.cfg = cfg
        self.backend = backend
        self.placeholder = placeholder
        self._frame_ms = frame_samples * 1000 / sample_rate
        self._cooldown_frames = int(cfg.cooldown_seconds * 1000 / self._frame_ms)
        self._buf = np.zeros(0, dtype=np.int16)
        self._above = 0
        self._cooldown_until = -1
        self.last_score = 0.0
        self.max_score = 0.0

    @classmethod
    def from_config(cls, cfg: WakeWordConfig, frame_samples: int = 512):
        spec, placeholder, desc = resolve_model(cfg)
        if placeholder:
            log.warning("Using %s", desc)
        backend = OpenWakeWordBackend(spec, cfg.inference_framework)
        det = cls(cfg, backend, frame_samples=frame_samples, placeholder=placeholder)
        det.description = desc
        return det

    description = ""

    def reset(self) -> None:
        self._buf = np.zeros(0, dtype=np.int16)
        self._above = 0
        self.backend.reset()

    def process(self, frame: np.ndarray, frame_idx: int) -> Optional[WakeEvent]:
        """Feed one pipeline frame; returns a WakeEvent when the wake word is detected."""
        self._buf = np.concatenate([self._buf, frame.astype(np.int16, copy=False)])
        event = None
        while len(self._buf) >= CHUNK:
            chunk, self._buf = self._buf[:CHUNK], self._buf[CHUNK:]
            score = self.backend.predict(chunk)
            self.last_score = score
            self.max_score = max(self.max_score, score)
            if score >= self.cfg.threshold:
                self._above += 1
            else:
                self._above = 0
            if (self._above >= self.cfg.patience_chunks and frame_idx > self._cooldown_until
                    and event is None):
                event = WakeEvent(score=score, frame=frame_idx,
                                  model=getattr(self.backend, "name", "?"), placeholder=self.placeholder)
                self._cooldown_until = frame_idx + self._cooldown_frames
                self._above = 0
                self.backend.reset()   # stop the same utterance of the word re-triggering
        return event
