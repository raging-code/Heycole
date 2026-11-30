"""Command-interpreter settings from pc/config/system.yaml -> `interpreter:` section (Part 9c)."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Dict, List

import yaml

PC_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PC_ROOT / "config" / "system.yaml"

LED_DEVICES = ("led_1", "led_2", "led_3")


class InterpreterConfigError(ValueError):
    pass


def _default_led_names() -> Dict[str, List[str]]:
    # Which spoken colour means which LED. CHANGE THIS to match how you wired and coloured them.
    return {"led_1": ["red", "read"], "led_2": ["green"], "led_3": ["yellow", "amber"]}


@dataclass
class InterpreterConfig:
    led_names: Dict[str, List[str]] = field(default_factory=_default_led_names)
    max_actions: int = 4              # more than this in one sentence is refused

    def spoken_name(self, device: str) -> str:
        """\"led_1\" -> \"red light\" (first name in the list); other devices keep a plain name."""
        names = self.led_names.get(device)
        if names:
            return f"{names[0]} light"
        return {"all_leds": "all lights", "buzzer": "buzzer"}.get(device, device)


def load_interpreter_config(path=None) -> InterpreterConfig:
    path = Path(path or os.environ.get("HEYCOLE_SYSTEM_CONFIG") or DEFAULT_CONFIG)
    raw = {}
    if path.exists():
        raw = (yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}).get("interpreter") or {}
    known = {f.name for f in fields(InterpreterConfig)}
    unknown = set(raw) - known
    if unknown:
        raise InterpreterConfigError(f"Unknown interpreter config keys: {', '.join(sorted(unknown))}")
    cfg = InterpreterConfig(**raw)
    validate(cfg)
    return cfg


def validate(cfg: InterpreterConfig) -> None:
    seen: Dict[str, str] = {}
    for dev, names in cfg.led_names.items():
        if dev not in LED_DEVICES:
            raise InterpreterConfigError(f"interpreter.led_names: '{dev}' is not one of {', '.join(LED_DEVICES)}")
        if not isinstance(names, list) or not names:
            raise InterpreterConfigError(f"interpreter.led_names.{dev} must be a non-empty list of words")
        for n in names:
            w = str(n).strip().lower()
            if not re.fullmatch(r"[a-z]+", w):
                raise InterpreterConfigError(f"interpreter.led_names.{dev}: '{n}' must be a single word (letters only)")
            if w in seen and seen[w] != dev:
                raise InterpreterConfigError(f"interpreter.led_names: '{w}' is used for both {seen[w]} and {dev}")
            seen[w] = dev
    if cfg.max_actions < 1:
        raise InterpreterConfigError("interpreter.max_actions must be at least 1")
