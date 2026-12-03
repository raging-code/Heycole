"""Text-to-speech settings: pc/config/system.yaml -> `tts:` section (Part 10 / patch 09d),
plus anything the dashboard saved in system.db (Part 11F). A saved dashboard value wins over the yaml value."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, fields
from pathlib import Path

import yaml

from ..system_settings import read_overrides

PC_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PC_ROOT / "config" / "system.yaml"


class TTSConfigError(ValueError):
    pass


@dataclass
class TTSConfig:
    engine: str = "sapi"      # "sapi" = the voices built into Windows; "edge" = natural neural voice (Part 19)
    voice: str = ""           # part of a voice name, e.g. "zira" or "david"; "" = Windows default voice
    rate: int = 0             # -10 (slow) .. 10 (fast); 0 = normal
    volume: int = 100         # 0 .. 100
    enabled: bool = True      # false = print replies instead of speaking them
    edge_voice: str = "en-US-AndrewMultilingualNeural"   # Part 19: the voice used when engine is "edge"


def load_tts_config(path=None, overrides=None) -> TTSConfig:
    """overrides: None = read them from system.db (never fails: a problem just means "no overrides");
    {} = yaml only; or a dict like {"tts.rate": 2} to use exactly those."""
    path = Path(path or os.environ.get("HEYCOLE_SYSTEM_CONFIG") or DEFAULT_CONFIG)
    raw = {}
    if path.exists():
        raw = (yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}).get("tts") or {}
    known = {f.name for f in fields(TTSConfig)}
    # keys left over from the original placeholder block (engine: piper, voice_dir) are ignored
    raw = {k: v for k, v in raw.items() if k in known}
    if overrides is None:
        overrides = read_overrides()
    for key, value in overrides.items():
        if key.startswith("tts.") and key[4:] in known:
            raw[key[4:]] = value
    cfg = TTSConfig(**raw)
    if str(cfg.engine).lower() == "piper":
        cfg.engine = "sapi"   # Piper is not installed in this build; fall back to Windows voices
    if cfg.engine not in ("sapi", "edge"):
        raise TTSConfigError(f"tts.engine must be 'sapi' or 'edge' (got '{cfg.engine}')")
    if cfg.engine == "edge" and not re.fullmatch(r"[A-Za-z0-9-]{3,60}", str(cfg.edge_voice or "")):
        raise TTSConfigError("tts.edge_voice must be a voice name like en-US-AndrewMultilingualNeural")
    if not -10 <= int(cfg.rate) <= 10:
        raise TTSConfigError("tts.rate must be between -10 and 10")
    if not 0 <= int(cfg.volume) <= 100:
        raise TTSConfigError("tts.volume must be between 0 and 100")
    return cfg
