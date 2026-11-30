"""Audio settings from pc/config/system.yaml -> `audio:` section (Part 4)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Optional, Union

import yaml

PC_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PC_ROOT / "config" / "system.yaml"

Device = Optional[Union[int, str]]


@dataclass
class AudioConfig:
    sample_rate: int = 16000          # Silero VAD, wake word and ASR all expect 16 kHz mono
    frame_ms: int = 32                # 512 samples @16 kHz - the exact frame size Silero needs
    input_device: Device = None       # None = system default; int index or name substring
    output_device: Device = None
    # --- VAD ---
    vad_backend: str = "silero"       # "silero" | "energy"
    vad_threshold: float = 0.5        # speech probability cut-off
    energy_threshold: float = 0.015   # RMS (0-1) that counts as 0.5 probability for the energy backend
    # --- segmenter ---
    start_speech_ms: int = 96         # consecutive speech needed to open an utterance
    min_speech_ms: int = 250          # total speech needed to keep it (drops clicks/coughs)
    end_silence_ms: int = 700         # silence that closes an utterance
    pre_roll_ms: int = 300            # audio kept from before speech started
    max_utterance_seconds: float = 15.0
    # --- speaker / echo ---
    unmute_tail_ms: int = 250         # keep mic muted this long after playback (room echo)
    debug_dir: str = "./data/audio_debug"

    @property
    def frame_samples(self) -> int:
        return self.sample_rate * self.frame_ms // 1000

    def frames(self, ms: float) -> int:
        return max(1, round(ms / self.frame_ms))


class AudioConfigError(ValueError):
    pass


def load_audio_config(path=None) -> AudioConfig:
    path = Path(path or os.environ.get("HEYCOLE_SYSTEM_CONFIG") or DEFAULT_CONFIG)
    raw = {}
    if path.exists():
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
        raw = data.get("audio") or {}
    vad = raw.pop("vad", None) or {}
    seg = raw.pop("segmenter", None) or {}
    flat = {**raw, **seg}
    if "backend" in vad:
        flat["vad_backend"] = vad["backend"]
    if "threshold" in vad:
        flat["vad_threshold"] = vad["threshold"]
    if "energy_threshold" in vad:
        flat["energy_threshold"] = vad["energy_threshold"]
    known = {f.name for f in fields(AudioConfig)}
    unknown = set(flat) - known
    if unknown:
        raise AudioConfigError(f"Unknown audio config keys: {', '.join(sorted(unknown))}")
    cfg = AudioConfig(**flat)
    validate(cfg)
    return cfg


def validate(cfg: AudioConfig) -> None:
    if cfg.sample_rate != 16000:
        raise AudioConfigError("sample_rate must be 16000 (Silero VAD, wake word and ASR need 16 kHz)")
    if cfg.frame_ms != 32:
        raise AudioConfigError("frame_ms must be 32 (512 samples at 16 kHz, required by Silero VAD)")
    if cfg.vad_backend not in ("silero", "energy"):
        raise AudioConfigError("vad.backend must be 'silero' or 'energy'")
    if not 0 < cfg.vad_threshold < 1:
        raise AudioConfigError("vad.threshold must be between 0 and 1")
    if cfg.max_utterance_seconds <= 0 or cfg.end_silence_ms <= 0:
        raise AudioConfigError("segmenter durations must be positive")
