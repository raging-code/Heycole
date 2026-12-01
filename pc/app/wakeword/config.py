"""Wake-word settings from pc/config/system.yaml -> `wakeword:` section (Part 5)."""
from __future__ import annotations

import os
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Optional

import yaml

PC_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PC_ROOT / "config" / "system.yaml"


class WakeModelMissing(RuntimeError):
    """The wake-word model (or openWakeWord's feature models) is not available."""


class WakeConfigError(ValueError):
    pass


@dataclass
class WakeWordConfig:
    phrase: str = "hey cole"
    model_path: str = "./data/wakeword/hey_cole.onnx"
    placeholder_model: str = "hey_jarvis"   # used until model_path exists; "" disables the fallback
    inference_framework: str = "onnx"       # tflite is not supported on Windows
    threshold: float = 0.5                  # score (0-1) that counts as a detection
    patience_chunks: int = 1                # consecutive 80 ms chunks above threshold required
    cooldown_seconds: float = 2.0           # ignore re-triggers right after a detection
    listen_window_seconds: float = 8.0      # after "Hey Cole" alone, wait this long for the command
    min_command_after_wake_seconds: float = 0.6   # speech after the wake word needed to count as a command
    mode: str = "model"                     # model | phrase | auto (Part 13a). auto = model if hey_cole.onnx exists, else phrase
    phrase_max_utterance_seconds: float = 10.0   # phrase mode: longer speech is skipped without being transcribed
    phrase_debug: bool = False              # phrase mode: print what was heard when it was NOT the wake phrase
    phrase_min_command_seconds: float = 0.0     # phrase mode: a "Hey Cole ..." utterance shorter than this is not a complete command (Part 13c)
    phrase_join_fragments: bool = False         # phrase mode: join "Hey Cole ..." with the next utterance (Part 13c)


def load_wakeword_config(path=None) -> WakeWordConfig:
    path = Path(path or os.environ.get("HEYCOLE_SYSTEM_CONFIG") or DEFAULT_CONFIG)
    raw = {}
    if path.exists():
        raw = (yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}).get("wakeword") or {}
    known = {f.name for f in fields(WakeWordConfig)}
    unknown = set(raw) - known
    if unknown:
        raise WakeConfigError(f"Unknown wakeword config keys: {', '.join(sorted(unknown))}")
    cfg = WakeWordConfig(**raw)
    if cfg.inference_framework not in ("onnx", "tflite"):
        raise WakeConfigError("wakeword.inference_framework must be 'onnx' or 'tflite'")
    if not 0 < cfg.threshold < 1:
        raise WakeConfigError("wakeword.threshold must be between 0 and 1")
    if cfg.patience_chunks < 1:
        raise WakeConfigError("wakeword.patience_chunks must be at least 1")
    if cfg.mode not in ("model", "phrase", "auto"):
        raise WakeConfigError("wakeword.mode must be 'model', 'phrase' or 'auto'")
    if cfg.phrase_max_utterance_seconds <= 0:
        raise WakeConfigError("wakeword.phrase_max_utterance_seconds must be positive")
    if cfg.phrase_min_command_seconds < 0:
        raise WakeConfigError("wakeword.phrase_min_command_seconds must not be negative")
    return cfg


def effective_mode(cfg: WakeWordConfig) -> str:
    """"model" or "phrase" (Part 13a). auto uses the trained model when its file exists, else the spoken phrase."""
    if cfg.mode == "auto":
        return "model" if model_file(cfg) else "phrase"
    return cfg.mode


def phrase_description(cfg: WakeWordConfig) -> str:
    return (f'PHRASE mode: listening for "{cfg.phrase}" by speech recognition (no wake-word model). '
            "Train hey_cole.onnx to switch to the model - see docs/WAKEWORD_TRAINING.md")


def model_file(cfg: WakeWordConfig) -> Optional[Path]:
    """Absolute path of the custom model if it exists, else None."""
    if not cfg.model_path:
        return None
    p = Path(cfg.model_path)
    if not p.is_absolute():
        p = PC_ROOT / p
    return p if p.exists() else None


def resolve_model(cfg: WakeWordConfig):
    """-> (model spec for openWakeWord, is_placeholder, human description)."""
    custom = model_file(cfg)
    if custom:
        return str(custom), False, f'custom model "{cfg.phrase}" ({custom.name})'
    if cfg.placeholder_model:
        return cfg.placeholder_model, True, (
            f'PLACEHOLDER model "{cfg.placeholder_model}" (say "{cfg.placeholder_model.replace("_", " ")}", '
            f'not "{cfg.phrase}"). Train hey_cole.onnx - see docs/WAKEWORD_TRAINING.md')
    raise WakeModelMissing(
        f"Wake-word model not found: {cfg.model_path}. Train one (docs/WAKEWORD_TRAINING.md) "
        "or set wakeword.placeholder_model: hey_jarvis in pc/config/system.yaml for testing.")
