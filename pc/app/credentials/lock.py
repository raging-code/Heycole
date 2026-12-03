"""Part 21: the lock, as a small file both the voice loop and the dashboard can see.

    lock = LockState.beside(store.path)      # pc/data/lock_state.json, next to credentials.db
    lock.set(True)                           # the voice loop locked Cole
    lock.is_locked()                         # the dashboard asks
    lock.set(False)                          # the admin password was entered

Written atomically (temp file, then replace). A missing or damaged file means "not locked".
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict


class LockState:
    def __init__(self, path):
        self.path = Path(path)

    @classmethod
    def beside(cls, db_path) -> "LockState":
        return cls(Path(db_path).with_name("lock_state.json"))

    def read(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {"locked": bool(data.get("locked")), "since": data.get("since")}
        except Exception:
            pass
        return {"locked": False, "since": None}

    def is_locked(self) -> bool:
        return bool(self.read()["locked"])

    def set(self, locked: bool) -> None:
        """Does nothing when the state is already right (and never creates the file just to say "not locked")."""
        if self.is_locked() == bool(locked):
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps({"locked": bool(locked), "since": time.time() if locked else None}), encoding="utf-8")
        os.replace(tmp, self.path)
