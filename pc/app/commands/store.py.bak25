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
    enabled: bool = True              # a disabled command stays saved but Cole never runs it (dashboard, 11E)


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
            " created REAL NOT NULL, use_count INTEGER NOT NULL DEFAULT 0, last_used REAL,"
            " enabled INTEGER NOT NULL DEFAULT 1)")
        self._migrate()
        self._db.commit()

    def _migrate(self) -> None:
        """Databases made before 11E have no `enabled` column. Add it (every old command stays enabled)."""
        def has_column() -> bool:
            return any(r[1] == "enabled" for r in self._db.execute("PRAGMA table_info(commands)"))
        if has_column():
            return
        try:
            self._db.execute("ALTER TABLE commands ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1")
        except sqlite3.OperationalError:
            if not has_column():            # two programs migrating at once: the other one won, which is fine
                raise

    def close(self) -> None:
        self._db.close()

    # ---- write -------------------------------------------------------------
    def save(self, phrase: str, display: str, actions, enabled: bool = True) -> bool:
        """Store (or replace) a command. Returns True if it replaced an existing one.

        Teaching by voice leaves it enabled; the dashboard passes the current state when editing."""
        acts = [validate_action(a) for a in actions]
        if not acts:
            raise CommandStoreError("a command needs at least one action")
        exists = self._db.execute("SELECT 1 FROM commands WHERE phrase=?", (phrase,)).fetchone() is not None
        if not exists and self.count() >= MAX_COMMANDS:
            raise CommandStoreError(f"I can only remember {MAX_COMMANDS} commands. Forget one first.")
        payload = json.dumps([{"device": a.device, "action": a.action} for a in acts])
        self._db.execute(
            "INSERT INTO commands(phrase, display, actions, created, enabled) VALUES(?,?,?,?,?) "
            "ON CONFLICT(phrase) DO UPDATE SET display=excluded.display, actions=excluded.actions, "
            "enabled=excluded.enabled",
            (phrase, display, payload, time.time(), 1 if enabled else 0))
        self._db.commit()
        return exists

    def forget(self, phrase: str) -> bool:
        cur = self._db.execute("DELETE FROM commands WHERE phrase=?", (phrase,))
        self._db.commit()
        return cur.rowcount > 0

    def set_enabled(self, phrase: str, enabled: bool) -> bool:
        """Turn a command on or off without losing it. False if there is no such command."""
        cur = self._db.execute("UPDATE commands SET enabled=? WHERE phrase=?", (1 if enabled else 0, phrase))
        self._db.commit()
        return cur.rowcount > 0

    def reset(self) -> int:
        """Delete EVERY learned command (and only commands). Returns how many rows were removed."""
        cur = self._db.execute("DELETE FROM commands")
        self._db.commit()
        return cur.rowcount

    def mark_used(self, phrase: str) -> None:
        self._db.execute("UPDATE commands SET use_count=use_count+1, last_used=? WHERE phrase=?", (time.time(), phrase))
        self._db.commit()

    # ---- read --------------------------------------------------------------
    def count(self) -> int:
        return self._db.execute("SELECT COUNT(*) FROM commands").fetchone()[0]

    @staticmethod
    def _row(row) -> Optional[LearnedCommand]:
        phrase, display, raw, uses, enabled = row
        try:
            acts = tuple(validate_action(a) for a in json.loads(raw))
        except (ValueError, TypeError, ActionValidationError):
            return None          # damaged or no-longer-allowed row: ignored, never executed
        return LearnedCommand(phrase, display, acts, uses, bool(enabled)) if acts else None

    _COLS = "phrase, display, actions, use_count, enabled"

    def get(self, phrase: str, include_disabled: bool = False) -> Optional[LearnedCommand]:
        """The command for `phrase`. Disabled ones are hidden unless include_disabled (voice never sees them)."""
        row = self._db.execute(f"SELECT {self._COLS} FROM commands WHERE phrase=?", (phrase,)).fetchone()
        cmd = self._row(row) if row else None
        return cmd if cmd and (cmd.enabled or include_disabled) else None

    def list(self, include_disabled: bool = False) -> List[LearnedCommand]:
        rows = self._db.execute(f"SELECT {self._COLS} FROM commands ORDER BY created").fetchall()
        return [c for c in (self._row(r) for r in rows) if c and (c.enabled or include_disabled)]
