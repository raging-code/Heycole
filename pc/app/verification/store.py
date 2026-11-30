"""Voiceprint storage - owned by the voice-auth service, touches ONLY voice_auth.db (Section 4/10).

Only embeddings are stored (192 numbers per sample), never the recordings.
Saving replaces the previous enrollment inside one transaction, so a crash can never leave a
half-enrolled voiceprint.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Sequence

import numpy as np

from .embedder import normalize

SCHEMA = """
CREATE TABLE IF NOT EXISTS voiceprint_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS voiceprint_samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    duration_s REAL NOT NULL,
    embedding BLOB NOT NULL
);
"""


class VoiceprintError(RuntimeError):
    pass


@dataclass
class Voiceprint:
    model_id: str
    enrolled_at: str
    samples: np.ndarray        # (n, dim) normalised embeddings
    centroid: np.ndarray       # (dim,) normalised mean

    @property
    def n_samples(self) -> int:
        return int(self.samples.shape[0])


def centroid_of(embeddings: Sequence[np.ndarray]) -> np.ndarray:
    return normalize(np.mean(np.stack([normalize(e) for e in embeddings]), axis=0))


class VoiceAuthStore:
    def __init__(self, path):
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.path)
        con.executescript(SCHEMA)
        return con

    def is_enrolled(self) -> bool:
        if not self.path.exists():
            return False
        with closing(self._connect()) as con:
            return con.execute("SELECT COUNT(*) FROM voiceprint_samples").fetchone()[0] > 0

    def save_enrollment(self, embeddings: Sequence[np.ndarray], durations: Sequence[float], model_id: str) -> Voiceprint:
        if len(embeddings) < 1 or len(embeddings) != len(durations):
            raise VoiceprintError("need one duration per embedding, and at least one embedding")
        embs = [normalize(e) for e in embeddings]
        dim = len(embs[0])
        if any(len(e) != dim for e in embs):
            raise VoiceprintError("embeddings have different sizes")
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with closing(self._connect()) as con:
            with con:   # one transaction: replace everything or nothing
                con.execute("DELETE FROM voiceprint_samples")
                con.execute("DELETE FROM voiceprint_meta")
                con.executemany(
                    "INSERT INTO voiceprint_samples (created_at, duration_s, embedding) VALUES (?,?,?)",
                    [(now, float(d), e.astype("<f4").tobytes()) for e, d in zip(embs, durations)])
                con.executemany("INSERT INTO voiceprint_meta (key, value) VALUES (?,?)",
                                [("model_id", model_id), ("dim", str(dim)), ("enrolled_at", now)])
        return Voiceprint(model_id, now, np.stack(embs), centroid_of(embs))

    def load(self) -> Optional[Voiceprint]:
        if not self.path.exists():
            return None
        with closing(self._connect()) as con:
            meta = dict(con.execute("SELECT key, value FROM voiceprint_meta").fetchall())
            rows = con.execute("SELECT embedding FROM voiceprint_samples ORDER BY id").fetchall()
        if not rows:
            return None
        try:
            dim = int(meta["dim"])
            embs = [np.frombuffer(r[0], dtype="<f4").astype(np.float32) for r in rows]
            if any(len(e) != dim for e in embs):
                raise ValueError("size mismatch")
            return Voiceprint(meta["model_id"], meta["enrolled_at"], np.stack(embs), centroid_of(embs))
        except (KeyError, ValueError) as exc:
            raise VoiceprintError(f"voiceprint in {self.path.name} is damaged - re-enroll ({exc})") from exc

    def clear(self) -> None:
        """Delete the voiceprint (nothing else lives in this database)."""
        if not self.path.exists():
            return
        with closing(self._connect()) as con:
            with con:
                con.execute("DELETE FROM voiceprint_samples")
                con.execute("DELETE FROM voiceprint_meta")
