"""Speaker embeddings: SpeechBrain's ECAPA-TDNN (Part 6).

The model is loaded lazily and only from local files, so starting Cole never silently goes to
the internet. Fetch it once with:  python -m app.verification download
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Protocol

import numpy as np

from .config import VerificationConfig

log = logging.getLogger("heycole.verification")

MODEL_FILES = ("hyperparams.yaml", "embedding_model.ckpt")   # minimum needed to run offline


class SpeakerModelMissing(RuntimeError):
    """The ECAPA model (or SpeechBrain itself) is not available."""


class SpeakerEmbedder(Protocol):
    model_id: str

    def embed(self, audio: np.ndarray, sample_rate: int) -> np.ndarray:
        """-> L2-normalised 1-D float32 embedding."""


def normalize(v: np.ndarray) -> np.ndarray:
    v = np.asarray(v, dtype=np.float32).reshape(-1)
    n = float(np.linalg.norm(v))
    if n == 0 or not np.isfinite(n):
        raise ValueError("embedding has zero or invalid norm")
    return v / n


def model_present(model_dir: Path) -> bool:
    return all((model_dir / f).exists() for f in MODEL_FILES)


class EcapaEmbedder:
    def __init__(self, cfg: VerificationConfig):
        self._cfg = cfg
        self._dir = cfg.resolve(cfg.model_dir)
        self._clf = None
        self.model_id = f"speechbrain:{cfg.model_source}"

    def download(self) -> None:
        """Fetch the model into model_dir (the only place this module uses the network)."""
        self._dir.mkdir(parents=True, exist_ok=True)
        self._load(source=self._cfg.model_source)

    def _load(self, source: str):
        try:
            try:
                from speechbrain.inference.speaker import EncoderClassifier   # SpeechBrain >= 1.0
            except ImportError:
                from speechbrain.pretrained import EncoderClassifier          # older releases
        except Exception as exc:
            raise SpeakerModelMissing(
                f"SpeechBrain could not be imported ({exc}). Run: pip install speechbrain") from exc
        kwargs = dict(source=source, savedir=str(self._dir), run_opts={"device": self._cfg.device})
        try:   # Windows: symlinks need admin / developer mode, so copy files instead
            from speechbrain.utils.fetching import LocalStrategy
            kwargs["local_strategy"] = LocalStrategy.COPY
        except Exception:
            pass
        try:
            self._clf = EncoderClassifier.from_hparams(**kwargs)
        except Exception as exc:
            raise SpeakerModelMissing(f"Could not load the speaker model: {exc}") from exc
        return self._clf

    def _ensure(self):
        if self._clf is None:
            if not model_present(self._dir):
                raise SpeakerModelMissing(
                    f"Speaker model not found in {self._dir}. Run: python -m app.verification download")
            self._load(source=str(self._dir))
        return self._clf

    def embed(self, audio: np.ndarray, sample_rate: int) -> np.ndarray:
        if sample_rate != 16000:
            raise ValueError("speaker model expects 16 kHz audio")
        clf = self._ensure()          # raises SpeakerModelMissing with a clear hint first
        import torch
        x = np.asarray(audio)
        if x.dtype == np.int16:
            x = x.astype(np.float32) / 32768.0
        wav = torch.from_numpy(x.astype(np.float32, copy=False)).reshape(1, -1)
        with torch.no_grad():
            emb = clf.encode_batch(wav)
        return normalize(emb.squeeze().cpu().numpy())
