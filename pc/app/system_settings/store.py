"""system.db: dashboard-editable settings that sit on top of pc/config/system.yaml (Part 11F).

system.yaml holds the defaults. A value saved here wins over the yaml value; removing it (or resetting)
brings the yaml value back. Only the keys in SPECS can be stored, and every value is checked before it is saved
AND when it is read back, so a damaged or hand-edited database can never feed a bad value to the voice loop.
Reading never raises and never creates the database: if system.db is missing, locked or damaged you simply get {}.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable, Dict, Mapping

import yaml

PC_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PC_ROOT / "config" / "system.yaml"

MAX_VOICE_CHARS = 60
# Letters, digits, space and . ( ) - only. This is what real Windows voice names use, and it keeps quotes,
# `$`, backticks and `;` out: the voice name ends up inside a PowerShell command in the speech fallback.
_VOICE_OK = re.compile(r"[\w .()\-]*")


class SettingsError(ValueError):
    """A setting name or value that is not allowed."""


def _voice(v: Any) -> str:
    if not isinstance(v, str):
        raise SettingsError("tts.voice must be text")
    v = v.strip()
    if len(v) > MAX_VOICE_CHARS:
        raise SettingsError(f"tts.voice can be at most {MAX_VOICE_CHARS} characters")
    if not _VOICE_OK.fullmatch(v):
        raise SettingsError("tts.voice may only contain letters, digits, spaces and . ( ) -")
    return v


def _whole_number(name: str, low: int, high: int) -> Callable[[Any], int]:
    def check(v: Any) -> int:
        if isinstance(v, bool) or not isinstance(v, int):
            raise SettingsError(f"{name} must be a whole number")
        if not low <= v <= high:
            raise SettingsError(f"{name} must be between {low} and {high}")
        return v
    return check


def _flag(name: str) -> Callable[[Any], bool]:
    def check(v: Any) -> bool:
        if not isinstance(v, bool):
            raise SettingsError(f"{name} must be true or false")
        return v
    return check


# The whole list of things the dashboard can change here. Add a key = add a line.
SPECS: Dict[str, Callable[[Any], Any]] = {
    "tts.voice": _voice,                                  # "" = the Windows default voice
    "tts.rate": _whole_number("tts.rate", -10, 10),
    "tts.volume": _whole_number("tts.volume", 0, 100),
    "tts.enabled": _flag("tts.enabled"),
}


def default_db_path(path=None) -> Path:
    if path:
        return Path(path)
    if os.environ.get("HEYCOLE_SYSTEM_DB"):         # used by the tests so they never touch your real database
        return Path(os.environ["HEYCOLE_SYSTEM_DB"])
    cfg = Path(os.environ.get("HEYCOLE_SYSTEM_CONFIG") or DEFAULT_CONFIG)
    rel = "./data/system.db"
    if cfg.exists():
        rel = ((yaml.safe_load(cfg.read_text(encoding="utf-8-sig")) or {}).get("databases") or {}).get("system", rel)
    p = Path(rel)
    return p if p.is_absolute() else PC_ROOT / p


def _checked(rows) -> Dict[str, Any]:
    """Keep only rows whose key is known and whose stored value still passes its check."""
    out: Dict[str, Any] = {}
    for key, raw in rows:
        check = SPECS.get(key)
        if check is None:
            continue
        try:
            out[key] = check(json.loads(raw))
        except (SettingsError, ValueError, TypeError):
            continue
    return out


class SettingsStore:
    """Read/write access for the dashboard. Open one per request and close it (same pattern as CommandStore)."""

    def __init__(self, path=None):
        self.path = default_db_path(path)
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(self.path), timeout=3.0)
        self._db.execute("CREATE TABLE IF NOT EXISTS settings("
                         "key TEXT PRIMARY KEY, value TEXT NOT NULL, updated REAL NOT NULL)")
        self._db.commit()

    def close(self) -> None:
        try:
            self._db.close()
        except Exception:
            pass

    def get_all(self) -> Dict[str, Any]:
        return _checked(self._db.execute("SELECT key, value FROM settings").fetchall())

    def set_many(self, changes: Mapping[str, Any]) -> Dict[str, Any]:
        """Save several settings at once: all of them or none. A value of None removes the saved value
        (the yaml default applies again). Returns everything saved afterwards."""
        if not changes:
            raise SettingsError("nothing to change")
        clean: Dict[str, Any] = {}
        for key, value in changes.items():          # check everything BEFORE writing anything
            if key not in SPECS:
                raise SettingsError(f"unknown setting: {key}")
            clean[key] = None if value is None else SPECS[key](value)
        now = time.time()
        with self._db:                              # one transaction
            for key, value in clean.items():
                if value is None:
                    self._db.execute("DELETE FROM settings WHERE key = ?", (key,))
                else:
                    self._db.execute("INSERT OR REPLACE INTO settings(key, value, updated) VALUES(?, ?, ?)",
                                     (key, json.dumps(value), now))
        return self.get_all()

    def reset(self) -> int:
        """Remove every saved setting. Returns how many there were. Nothing outside system.db is touched."""
        with self._db:
            return self._db.execute("DELETE FROM settings").rowcount


def read_overrides(path=None) -> Dict[str, Any]:
    """What the voice loop uses. Never raises, never creates the file: any problem gives {}."""
    db = None
    try:
        p = default_db_path(path)
        if str(p) != ":memory:" and not p.exists():
            return {}
        db = sqlite3.connect(str(p), timeout=1.0)
        return _checked(db.execute("SELECT key, value FROM settings").fetchall())
    except Exception:
        return {}
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                pass
