"""What the dashboard's settings and diagnostics screens show (Part 11F). Plain functions, no web framework.

Nothing here returns a file path, the voiceprint, a password or a token: only names, numbers and yes/no.
"""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, Optional

from .store import read_overrides

APPLIES = "Saved now. Cole's voice loop picks it up the next time it starts (stop it and run listen again)."


def tts_view(config_path=None, db_path=None) -> Dict[str, Any]:
    """Speaking-voice settings: what is in effect, what the yaml default is, and which values the dashboard set."""
    from ..tts import load_tts_config
    saved = read_overrides(db_path)
    defaults = asdict(load_tts_config(config_path, overrides={}))
    effective = asdict(load_tts_config(config_path, overrides=saved))
    keep = ("voice", "rate", "volume", "enabled")
    return {
        "values": {k: effective[k] for k in keep},
        "defaults": {k: defaults[k] for k in keep},
        "customised": sorted(k[4:] for k in saved if k.startswith("tts.")),
    }


def wakeword_view(config=None) -> Dict[str, Any]:
    """Read-only wake-word information. The wake word itself is retrained with the scripts, not from here."""
    try:
        from ..wakeword.config import load_wakeword_config, model_file
        cfg = config or load_wakeword_config()
        custom = model_file(cfg) is not None
    except Exception as exc:                    # a bad system.yaml must not break the settings screen
        return {"error": str(exc)[:200]}
    return {
        "error": None,
        "phrase": cfg.phrase,
        "threshold": cfg.threshold,
        "cooldown_seconds": cfg.cooldown_seconds,
        "custom_model_present": custom,
        "using_placeholder": (not custom) and bool(cfg.placeholder_model),
        "placeholder_model": "" if custom else cfg.placeholder_model,
    }


def file_info(path: Optional[Path]) -> Dict[str, Any]:
    """Does the file exist, and how big is it. (No path is returned.)"""
    if path is None:
        return {"exists": None, "size_bytes": None}
    try:
        p = Path(path)
        if p.exists():
            return {"exists": True, "size_bytes": p.stat().st_size}
        return {"exists": False, "size_bytes": None}
    except OSError:
        return {"exists": None, "size_bytes": None}
