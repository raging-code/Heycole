"""Speaker-verification settings from pc/config/system.yaml (Part 6).

Reads the `verification:` section (two-tier bands, lockout count, quality gate, enrollment)
and `databases.voice_auth` (where the voiceprint is stored).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, fields
from pathlib import Path

import yaml

PC_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PC_ROOT / "config" / "system.yaml"


class VerificationConfigError(ValueError):
    pass


@dataclass
class VerificationConfig:
    # --- bands (Section 6.2) ---
    acceptance_threshold: float = 0.70       # cosine score at/above which the owner is recognised
    consecutive_failures_to_lock: int = 3
    # Kept so older config files still load. Since Part 6 the "very low" band is decided by
    # audio quality (below), not by score - see docs/PART6.md for why.
    very_low_confidence_max: float = 0.35
    medium_low_confidence_max: float = 0.70
    # --- audio quality gate (-> "very low": retry, never counts as a failed attempt) ---
    min_audio_seconds: float = 1.0           # ECAPA is unreliable on very short audio
    min_rms: float = 0.005                   # speech level (0-1) below which audio is too quiet
    max_clipping_fraction: float = 0.02      # share of samples at full scale that counts as distorted
    # --- enrollment ---
    enrollment_samples: int = 5
    enrollment_min_seconds: float = 1.5
    # --- model / storage ---
    model_source: str = "speechbrain/spkrec-ecapa-voxceleb"
    model_dir: str = "./data/models/speaker"
    device: str = "cpu"
    cpu_threads: int = 0                  # Part 23: CPU threads for the speaker model (0 = automatic)
    voice_auth_db: str = "./data/voice_auth.db"

    def resolve(self, p: str) -> Path:
        path = Path(p)
        return path if path.is_absolute() else PC_ROOT / path


def load_verification_config(path=None) -> VerificationConfig:
    path = Path(path or os.environ.get("HEYCOLE_SYSTEM_CONFIG") or DEFAULT_CONFIG)
    data = {}
    if path.exists():
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
    raw = dict(data.get("verification") or {})
    db = (data.get("databases") or {}).get("voice_auth")
    if db and "voice_auth_db" not in raw:
        raw["voice_auth_db"] = db
    known = {f.name for f in fields(VerificationConfig)}
    unknown = set(raw) - known
    if unknown:
        raise VerificationConfigError(f"Unknown verification config keys: {', '.join(sorted(unknown))}")
    cfg = VerificationConfig(**raw)
    validate(cfg)
    return cfg


def validate(cfg: VerificationConfig) -> None:
    if not 0 < cfg.acceptance_threshold < 1:
        raise VerificationConfigError("verification.acceptance_threshold must be between 0 and 1")
    if cfg.consecutive_failures_to_lock < 1:
        raise VerificationConfigError("verification.consecutive_failures_to_lock must be at least 1")
    if cfg.min_audio_seconds <= 0 or cfg.enrollment_min_seconds <= 0:
        raise VerificationConfigError("verification minimum audio lengths must be positive")
    if not 0 <= cfg.max_clipping_fraction < 1:
        raise VerificationConfigError("verification.max_clipping_fraction must be in [0, 1)")
    if cfg.enrollment_samples < 3:
        raise VerificationConfigError("verification.enrollment_samples must be at least 3")
