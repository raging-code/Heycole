"""Learned phrase -> actions database (commands.db, Part 8).

Only this module touches commands.db (plan Section 4: data isolation). Every action is checked with
validate_action() when it is SAVED and again when it is LOADED, so a hand-edited database can never
make Cole send something the allowlist does not permit.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

import yaml

from ..validator import ActionValidationError, HardwareAction, validate_action

PC_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PC_ROOT / "config" / "system.yaml"
MAX_COMMANDS = 50


class CommandStoreError(ValueError):
    pass


@dataclass(frozen=True)
class LearnedCommand:
    phrase: str                       # normalised phrase used for matching ("party mode")
    display: str                      # as it is spoken back
    actions: Tuple[HardwareAction, ...]
    use_count: int = 0


def default_db_path(path=None) -> Path:
    if path:
        return Path(path)
    if os.environ.get("HEYCOLE_COMMANDS_DB"):      # used by the tests so they never touch your real database
        return Path(os.environ["HEYCOLE_COMMANDS_DB"])
    cfg = Path(os.environ.get("HEYCOLE_SYSTEM_CONFIG") or DEFAULT_CONFIG)
    rel = "./data/commands.db"
    if cfg.exists():
        rel = ((yaml.safe_load(cfg.read_text(encoding="utf-8-sig")) or {}).get("databases") or {}).get("commands", rel)
    p = Path(rel)
    return p if p.is_absolute() else PC_ROOT / p


class CommandStore:
    def __init__(self, path=None):
        self.path = default_db_path(path)
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(self.path))
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS commands ("
            " phrase TEXT PRIMARY KEY, display TEXT NOT NULL, actions TEXT NOT NULL,"
            " created REAL NOT NULL, use_count INTEGER NOT NULL DEFAULT 0, last_used REAL)")
        self._db.commit()

    def close(self) -> None:
        self._db.close()

    # ---- write -------------------------------------------------------------
    def save(self, phrase: str, display: str, actions) -> bool:
        """Store (or replace) a command. Returns True if it replaced an existing one."""
        acts = [validate_action(a) for a in actions]
        if not acts:
            raise CommandStoreError("a command needs at least one action")
        exists = self._db.execute("SELECT 1 FROM commands WHERE phrase=?", (phrase,)).fetchone() is not None
        if not exists and self.count() >= MAX_COMMANDS:
            raise CommandStoreError(f"I can only remember {MAX_COMMANDS} commands. Forget one first.")
        payload = json.dumps([{"device": a.device, "action": a.action} for a in acts])
        self._db.execute(
            "INSERT INTO commands(phrase, display, actions, created) VALUES(?,?,?,?) "
            "ON CONFLICT(phrase) DO UPDATE SET display=excluded.display, actions=excluded.actions",
            (phrase, display, payload, time.time()))
        self._db.commit()
        return exists

    def forget(self, phrase: str) -> bool:
        cur = self._db.execute("DELETE FROM commands WHERE phrase=?", (phrase,))
        self._db.commit()
        return cur.rowcount > 0

    def mark_used(self, phrase: str) -> None:
        self._db.execute("UPDATE commands SET use_count=use_count+1, last_used=? WHERE phrase=?", (time.time(), phrase))
        self._db.commit()

    # ---- read --------------------------------------------------------------
    def count(self) -> int:
        return self._db.execute("SELECT COUNT(*) FROM commands").fetchone()[0]

    @staticmethod
    def _row(row) -> Optional[LearnedCommand]:
        phrase, display, raw, uses = row
        try:
            acts = tuple(validate_action(a) for a in json.loads(raw))
        except (ValueError, TypeError, ActionValidationError):
            return None          # damaged or no-longer-allowed row: ignored, never executed
        return LearnedCommand(phrase, display, acts, uses) if acts else None

    def get(self, phrase: str) -> Optional[LearnedCommand]:
        row = self._db.execute("SELECT phrase, display, actions, use_count FROM commands WHERE phrase=?", (phrase,)).fetchone()
        return self._row(row) if row else None

    def list(self) -> List[LearnedCommand]:
        rows = self._db.execute("SELECT phrase, display, actions, use_count FROM commands ORDER BY created").fetchall()
        return [c for c in (self._row(r) for r in rows) if c]
