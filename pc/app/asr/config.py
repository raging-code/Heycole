"""Speech-to-text settings from pc/config/system.yaml -> `asr:` section (Part 9a)."""
from __future__ import annotations

import os
import dataclasses
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import List, Optional

import yaml

PC_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PC_ROOT / "config" / "system.yaml"


class ASRConfigError(ValueError):
    pass


@dataclass
class ASRConfig:
    engine: str = "faster-whisper"
    model_size: str = "small.en"          # tiny.en | base.en | small.en | medium.en | small | medium ...
    language: Optional[str] = "en"        # None = auto-detect (needs a multilingual model, e.g. "small")
    device: str = "cpu"
    compute_type: str = "int8"            # fastest on CPU
    cpu_threads: int = 0                  # 0 = library default
    beam_size: int = 1                    # 1 = fastest; raise to 5 for slightly better accuracy
    initial_prompt: str = ("Hey Cole, turn on the red LED. Turn off the green LED. "
                           "Blink the yellow LED. Beep the buzzer. Siren. Stop. All LEDs off.")
    # Hallucination guards (Whisper invents text such as "Thank you." on non-speech)
    no_speech_threshold: float = 0.6
    logprob_threshold: float = -1.0
    compression_ratio_threshold: float = 2.4
    min_audio_seconds: float = 0.3
    # How the wake word may be transcribed (stripped from the start of a command)
    wake_phrase_names: List[str] = field(default_factory=lambda: ["cole", "coal", "kohl", "col", "jarvis"])
    # Cut the wake word off the audio (using the wake detector's timing) before transcribing
    wake_trim: bool = True
    wake_trim_before_s: float = 0.30      # look for the gap this far before the detection point...
    wake_trim_after_s: float = 0.10       # ...and this far after it
    model_dir: str = "./data/models/asr/"
    # Part 14: a smaller, faster model that only listens for the wake phrase ("" = use model_size for everything).
    # Commands are still transcribed with model_size, so Tagalog accuracy is unchanged.
    wake_model_size: str = ""
    wake_language: Optional[str] = "en"   # Part 14b: "Hey Cole" is English; auto-detect on a 1 s clip guessed Danish / Arabic
    fast_command_prompt: str = "LED, red LED, green LED, yellow LED, all LEDs."   # Part 17: vocabulary hint for the fast model on commands (no verbs)
    fast_command_path: bool = True        # Part 15: use the small model's text for a command when it is a clear action (skips the slow model)
    wake_initial_prompt: str = ""         # "" = none (a prompt can make Whisper echo it on very short clips)
    # Legacy keys from the Part 1 skeleton (Qwen3-ASR / whisper.cpp). Accepted, ignored.
    primary_model: Optional[str] = None
    fallback_model: Optional[str] = None

    def wake_config(self) -> "ASRConfig":
        """The settings for the wake-phrase listener: same as this one, but the smaller model."""
        return dataclasses.replace(self, model_size=self.wake_model_size, initial_prompt=self.wake_initial_prompt,
                                   language=self.wake_language)

    def model_path(self) -> Path:
        base = Path(self.model_dir)
        if not base.is_absolute():
            base = PC_ROOT / base
        return base / f"faster-whisper-{self.model_size}"


def load_asr_config(path=None) -> ASRConfig:
    path = Path(path or os.environ.get("HEYCOLE_SYSTEM_CONFIG") or DEFAULT_CONFIG)
    raw = {}
    if path.exists():
        raw = (yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}).get("asr") or {}
    known = {f.name for f in fields(ASRConfig)}
    unknown = set(raw) - known
    if unknown:
        raise ASRConfigError(f"Unknown asr config keys: {', '.join(sorted(unknown))}")
    cfg = ASRConfig(**raw)
    validate(cfg)
    return cfg


def validate(cfg: ASRConfig) -> None:
    if cfg.engine != "faster-whisper":
        raise ASRConfigError("asr.engine must be 'faster-whisper' (the only engine implemented)")
    if cfg.model_size.endswith(".en") and cfg.language not in ("en", None):
        raise ASRConfigError(f"asr.model_size '{cfg.model_size}' is English-only; set language: en or use a multilingual model")
    if cfg.wake_model_size and cfg.wake_model_size.endswith(".en") and cfg.wake_language != "en":
        raise ASRConfigError(f"asr.wake_model_size '{cfg.wake_model_size}' is English-only; set language: en or use a multilingual model")
    if cfg.beam_size < 1:
        raise ASRConfigError("asr.beam_size must be at least 1")
    if not 0 < cfg.no_speech_threshold <= 1:
        raise ASRConfigError("asr.no_speech_threshold must be in (0, 1]")
    if cfg.min_audio_seconds <= 0:
        raise ASRConfigError("asr.min_audio_seconds must be positive")
    if cfg.wake_trim_before_s < 0 or cfg.wake_trim_after_s < 0:
        raise ASRConfigError("asr.wake_trim_before_s and asr.wake_trim_after_s must not be negative")
    if not cfg.wake_phrase_names:
        raise ASRConfigError("asr.wake_phrase_names must not be empty")
