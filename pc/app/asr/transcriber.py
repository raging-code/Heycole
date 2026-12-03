"""Speech-to-text with faster-whisper (Part 9a).

The model loads lazily and only from local files (fetch once: python -m app.asr download), so
starting Cole never goes to the internet by itself. The Transcriber filters Whisper's usual
hallucinations (invented text on noise) before anything downstream sees the result.
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import List, Optional, Protocol, Tuple

import numpy as np

from ..model_cache import auto_threads, get_shared          # Part 23
from .config import ASRConfig

log = logging.getLogger("heycole.asr")


class ASRModelMissing(RuntimeError):
    """faster-whisper or its model files are not available."""


@dataclass(frozen=True)
class RawSegment:
    text: str
    no_speech_prob: float
    avg_logprob: float
    compression_ratio: float


@dataclass(frozen=True)
class Transcript:
    text: str
    ok: bool
    reason: str                 # "ok" | "too_short" | "no_speech" | "hallucination"
    duration_s: float
    processing_s: float
    language: Optional[str] = None


class Backend(Protocol):
    def transcribe(self, audio: np.ndarray, cfg: ASRConfig) -> Tuple[List[RawSegment], Optional[str]]: ...


MODEL_FILES = ("config.json", "model.bin", "tokenizer.json")


def model_present(model_dir) -> bool:
    return (all((model_dir / f).exists() for f in MODEL_FILES)
            and ((model_dir / "vocabulary.json").exists() or (model_dir / "vocabulary.txt").exists()))


class FasterWhisperBackend:
    def __init__(self, cfg: ASRConfig):
        self._cfg = cfg
        self._dir = cfg.model_path()
        self._model = None

    def download(self) -> None:
        """Fetch the model as plain files into model_dir (the only place this module uses the network)."""
        try:
            from faster_whisper.utils import download_model
        except ImportError as exc:
            raise ASRModelMissing("faster-whisper is not installed. Run: pip install faster-whisper") from exc
        self._dir.parent.mkdir(parents=True, exist_ok=True)
        download_model(self._cfg.model_size, output_dir=str(self._dir))

    def _ensure(self):
        if self._model is None:
            if not model_present(self._dir):
                raise ASRModelMissing(
                    f"Speech model not found in {self._dir}. Run: python -m app.asr download")
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise ASRModelMissing("faster-whisper is not installed. Run: pip install faster-whisper") from exc
            threads = self._cfg.cpu_threads or auto_threads(4, 8)      # Part 23: 0 = automatic (about the physical cores)
            key = ("whisper", str(self._dir), self._cfg.device, self._cfg.compute_type, threads, id(WhisperModel))
            try:       # Part 23: the wake-phrase listener and the fast command model use the same files: load them once
                self._model = get_shared(key, lambda: WhisperModel(str(self._dir), device=self._cfg.device,
                                                                   compute_type=self._cfg.compute_type,
                                                                   cpu_threads=threads))
            except Exception as exc:
                raise ASRModelMissing(f"Could not load the speech model: {exc}") from exc
        return self._model

    def transcribe(self, audio: np.ndarray, cfg: ASRConfig):
        model = self._ensure()
        segments, info = model.transcribe(
            audio, language=cfg.language, beam_size=cfg.beam_size,
            initial_prompt=cfg.initial_prompt or None, temperature=0.0,
            condition_on_previous_text=False, vad_filter=False, without_timestamps=True)
        raw = [RawSegment(s.text, float(s.no_speech_prob), float(s.avg_logprob), float(s.compression_ratio))
               for s in segments]      # `segments` is a lazy generator: iterating it runs the model
        return raw, getattr(info, "language", None)


class Transcriber:
    def __init__(self, cfg: ASRConfig, backend: Optional[Backend] = None):
        self.cfg = cfg
        self.backend = backend or FasterWhisperBackend(cfg)

    def warmup(self) -> float:
        """Load the model now (a few seconds) so the first real command is not slow. -> seconds taken."""
        t = time.perf_counter()
        self.transcribe(np.zeros(16000, np.float32), 16000)
        return time.perf_counter() - t

    def transcribe(self, audio: np.ndarray, sample_rate: int) -> Transcript:
        if sample_rate != 16000:
            raise ValueError("speech recognition expects 16 kHz audio")
        x = np.asarray(audio)
        x = x.astype(np.float32) / 32768.0 if x.dtype == np.int16 else x.astype(np.float32, copy=False)
        x = x.reshape(-1)
        dur = len(x) / sample_rate
        if dur < self.cfg.min_audio_seconds:
            return Transcript("", False, "too_short", dur, 0.0)
        t0 = time.perf_counter()
        segments, lang = self.backend.transcribe(x, self.cfg)
        took = time.perf_counter() - t0
        kept = [s for s in segments
                if not (s.no_speech_prob > self.cfg.no_speech_threshold
                        and s.avg_logprob < self.cfg.logprob_threshold)]
        if any(s.compression_ratio > self.cfg.compression_ratio_threshold for s in kept):
            log.warning("Dropped a repetitive (hallucinated) transcript")
            return Transcript("", False, "hallucination", dur, took, lang)
        text = re.sub(r"\s+", " ", " ".join(s.text.strip() for s in kept)).strip()
        if not text:
            return Transcript("", False, "no_speech", dur, took, lang)
        return Transcript(text, True, "ok", dur, took, lang)
