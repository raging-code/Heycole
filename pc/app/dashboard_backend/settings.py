"""Dashboard settings from system.yaml (`dashboard:`) and environment variables (Part 11B).

    HEYCOLE_DASHBOARD_PASSWORD   the login password (8+ characters). If not set, a random one is made
                                 and printed when the server starts.
    HEYCOLE_DASHBOARD_SECRET     optional token secret. If not set, a random one is made, so everyone is
                                 logged out whenever the server restarts.
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import yaml

from .auth import MIN_PASSWORD, hash_password

PC_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PC_ROOT / "config" / "system.yaml"


@dataclass(frozen=True)
class DashboardSettings:
    host: str
    port: int
    password_hash: str
    secret: bytes
    token_ttl_s: int = 12 * 3600
    generated_password: Optional[str] = None     # set only when no password was configured


def load_settings(config_path=None, env=None) -> DashboardSettings:
    env = os.environ if env is None else env
    cfg = Path(config_path or env.get("HEYCOLE_SYSTEM_CONFIG") or DEFAULT_CONFIG)
    section = {}
    if cfg.exists():
        section = (yaml.safe_load(cfg.read_text(encoding="utf-8-sig")) or {}).get("dashboard") or {}
    password = (env.get("HEYCOLE_DASHBOARD_PASSWORD") or "").strip()
    generated = None
    if len(password) < MIN_PASSWORD:
        password = generated = secrets.token_urlsafe(9)
    secret = (env.get("HEYCOLE_DASHBOARD_SECRET") or "").encode("utf-8")
    if len(secret) < 16:
        secret = secrets.token_bytes(32)
    return DashboardSettings(
        host=str(section.get("host", "127.0.0.1")),
        port=int(section.get("port", 8000)),
        password_hash=hash_password(password),
        secret=secret,
        token_ttl_s=int(section.get("token_ttl_hours", 12)) * 3600,
        generated_password=generated,
    )
