"""credentials.db: the admin password and the offline recovery code (Part 7).

Only hashes are stored: the password and the recovery code can never be read back, only checked. This database
belongs to this service alone (docs/TECHNICAL_PLAN.md, data isolation): nothing else reads or writes it, and
nothing here touches another database.

Reading never raises and never creates the file: if credentials.db is missing or damaged you get "nothing saved".
The recovery code is single use. Using it forces a new password in the same step (it is only accepted together
with the new password), and the code is then gone: make a new one afterwards.

An "unlock request" is a small note that the voice loop (listen) looks for while it is locked. It is written after
the admin password (or the recovery code) was checked, never before.
"""
from __future__ import annotations

import os
import re
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Optional

import yaml

from .hashing import check_secret, hash_secret

PC_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PC_ROOT / "config" / "system.yaml"
DEFAULT_DB = PC_ROOT / "data" / "credentials.db"

MIN_PASSWORD = 8
MAX_PASSWORD = 200
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"      # no I, O, 0 or 1: easy to read out and copy by hand
CODE_LENGTH = 20                                         # 20 characters of 32 = 100 bits
_PASSWORD, _RECOVERY = "admin_password", "recovery_code"
_KEEP_UNLOCKS = 20


class CredentialError(ValueError):
    """A password that is not allowed."""


def check_new_password(password: str) -> str:
    if not isinstance(password, str):
        raise CredentialError("the password must be text")
    if len(password) < MIN_PASSWORD:
        raise CredentialError(f"the password must be at least {MIN_PASSWORD} characters")
    if len(password) > MAX_PASSWORD:
        raise CredentialError(f"the password can be at most {MAX_PASSWORD} characters")
    if not password.strip():
        raise CredentialError("the password cannot be only spaces")
    return password


def normalize_code(code: str) -> str:
    """Letters and digits only, upper case: 'abcd efgh-...' and 'ABCDEFGH...' are the same code."""
    return re.sub(r"[^A-Za-z0-9]", "", code or "").upper()


def format_code(raw: str) -> str:
    return "-".join(raw[i:i + 4] for i in range(0, len(raw), 4))


def new_code_text() -> str:
    return format_code("".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH)))


def default_path(config_path=None, env=None) -> Path:
    env = os.environ if env is None else env
    override = (env.get("HEYCOLE_CREDENTIALS_DB") or "").strip()
    if override:
        return Path(override)
    cfg = Path(config_path or env.get("HEYCOLE_SYSTEM_CONFIG") or DEFAULT_CONFIG)
    try:
        if cfg.exists():
            raw = ((yaml.safe_load(cfg.read_text(encoding="utf-8-sig")) or {}).get("security") or {}).get("credentials_db")
            if isinstance(raw, str) and raw.strip():
                p = Path(raw.strip())
                return p if p.is_absolute() else (PC_ROOT / p).resolve()
    except Exception:
        pass
    return DEFAULT_DB


class CredentialStore:
    def __init__(self, path=None, clock=time.time):
        self.path = Path(path) if path else default_path()
        self._clock = clock

    # ---- plumbing -----------------------------------------------------------------------------------------
    def _connect(self, create: bool) -> Optional[sqlite3.Connection]:
        if not create and not self.path.is_file():
            return None
        if create:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(self.path), timeout=5)
        con.execute("CREATE TABLE IF NOT EXISTS secrets (name TEXT PRIMARY KEY, hash TEXT NOT NULL, updated_at REAL NOT NULL)")
        con.execute("CREATE TABLE IF NOT EXISTS unlock_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL)")
        return con

    def _row(self, name: str):
        try:
            con = self._connect(False)
            if con is None:
                return None
            try:
                return con.execute("SELECT hash, updated_at FROM secrets WHERE name = ?", (name,)).fetchone()
            finally:
                con.close()
        except Exception:
            return None

    # ---- admin password -----------------------------------------------------------------------------------
    def has_password(self) -> bool:
        return self._row(_PASSWORD) is not None

    def password_updated_at(self) -> Optional[float]:
        row = self._row(_PASSWORD)
        return float(row[1]) if row else None

    def check_password(self, password: str) -> bool:
        row = self._row(_PASSWORD)
        return bool(row) and isinstance(password, str) and check_secret(password, row[0])

    def set_password(self, password: str) -> None:
        check_new_password(password)
        self._put(_PASSWORD, hash_secret(password))

    def _put(self, name: str, hashed: str) -> None:
        con = self._connect(True)
        try:
            with con:
                con.execute("INSERT OR REPLACE INTO secrets (name, hash, updated_at) VALUES (?, ?, ?)",
                            (name, hashed, self._clock()))
        finally:
            con.close()

    # ---- recovery code ------------------------------------------------------------------------------------
    def has_recovery_code(self) -> bool:
        return self._row(_RECOVERY) is not None

    def recovery_code_created_at(self) -> Optional[float]:
        row = self._row(_RECOVERY)
        return float(row[1]) if row else None

    def new_recovery_code(self) -> str:
        """Make a new code (the old one stops working). Returns it ONCE; only its hash is kept."""
        code = new_code_text()
        self._put(_RECOVERY, hash_secret(normalize_code(code)))
        return code

    def check_recovery_code(self, code: str) -> bool:
        row = self._row(_RECOVERY)
        norm = normalize_code(code)
        return bool(row) and len(norm) == CODE_LENGTH and check_secret(norm, row[0])

    def use_recovery_code(self, code: str, new_password: str) -> bool:
        """Right code + a valid new password: set the password and use up the code, in one step.

        False for a wrong code. Raises CredentialError for a bad new password BEFORE the code is checked or used,
        so a typo in the new password never costs the owner the code.
        """
        check_new_password(new_password)
        if not self.check_recovery_code(code):
            return False
        con = self._connect(True)
        try:
            with con:
                con.execute("INSERT OR REPLACE INTO secrets (name, hash, updated_at) VALUES (?, ?, ?)",
                            (_PASSWORD, hash_secret(new_password), self._clock()))
                con.execute("DELETE FROM secrets WHERE name = ?", (_RECOVERY,))
        finally:
            con.close()
        return True

    # ---- unlock requests ----------------------------------------------------------------------------------
    def request_unlock(self) -> None:
        con = self._connect(True)
        try:
            with con:
                con.execute("INSERT INTO unlock_requests (ts) VALUES (?)", (self._clock(),))
                con.execute("DELETE FROM unlock_requests WHERE id <= (SELECT MAX(id) FROM unlock_requests) - ?", (_KEEP_UNLOCKS,))
        finally:
            con.close()

    def latest_unlock_id(self) -> int:
        try:
            con = self._connect(False)
            if con is None:
                return 0
            try:
                row = con.execute("SELECT MAX(id) FROM unlock_requests").fetchone()
                return int(row[0] or 0)
            finally:
                con.close()
        except Exception:
            return 0


class UnlockWatcher:
    """For the voice loop: True once for each unlock request made after the loop started."""

    def __init__(self, store: Optional[CredentialStore] = None):
        self.store = store or CredentialStore()
        self._seen = self.store.latest_unlock_id()

    def requested(self) -> bool:
        cur = self.store.latest_unlock_id()
        if cur > self._seen:
            self._seen = cur
            return True
        return False
