"""Loads and validates pi/config/hardware.yaml (Part 2)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml

PI_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PI_ROOT / "config" / "hardware.yaml"

LED_NAMES = ("led_1", "led_2", "led_3")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    led_pins: dict
    buzzer_pin: int
    buzzer_type: str = "passive"
    buzzer_max_seconds: float = 10.0
    blink_interval_seconds: float = 0.5
    max_blink_seconds: float = 60.0
    host: str = "0.0.0.0"
    port: int = 8420


def load_settings(path=None) -> Settings:
    path = Path(path or os.environ.get("HEYCOLE_HARDWARE_CONFIG") or DEFAULT_CONFIG_PATH)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError as exc:
        raise ConfigError(f"Hardware config not found: {path}") from exc

    gpio = raw.get("gpio") or {}
    missing = [k for k in (*LED_NAMES, "buzzer") if k not in gpio]
    if missing:
        raise ConfigError(f"hardware.yaml gpio section missing: {', '.join(missing)}")

    pins = [gpio[k] for k in (*LED_NAMES, "buzzer")]
    if not all(isinstance(p, int) and 0 <= p <= 27 for p in pins):
        raise ConfigError("GPIO pins must be integers in the range 0-27 (BCM numbering)")
    if len(set(pins)) != len(pins):
        raise ConfigError("GPIO pins must all be different")

    buzzer = raw.get("buzzer") or {}
    buzzer_type = buzzer.get("type", "passive")
    if buzzer_type not in ("passive", "active"):
        raise ConfigError("buzzer.type must be 'passive' or 'active'")
    max_buzz = float(buzzer.get("max_duration_seconds", 10))
    if not 0 < max_buzz <= 60:
        raise ConfigError("buzzer.max_duration_seconds must be between 0 and 60")

    blink = raw.get("blink") or {}
    interval = float(blink.get("interval_seconds", 0.5))
    max_blink = float(blink.get("max_duration_seconds", 60))
    if interval <= 0 or max_blink <= 0:
        raise ConfigError("blink values must be positive")

    net = raw.get("network") or {}
    return Settings(
        led_pins={k: gpio[k] for k in LED_NAMES},
        buzzer_pin=gpio["buzzer"],
        buzzer_type=buzzer_type,
        buzzer_max_seconds=max_buzz,
        blink_interval_seconds=interval,
        max_blink_seconds=max_blink,
        host=os.environ.get("HARDWARE_SERVICE_HOST", net.get("host", "0.0.0.0")),
        port=int(os.environ.get("HARDWARE_SERVICE_PORT", net.get("port", 8420))),
    )
