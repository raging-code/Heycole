"""Persistent activity history (activity.db, Part 11A).

Only this module touches activity.db. It stores the same small events the bus carries, keeps the newest
MAX_ROWS, and can be filled automatically by attaching it to an EventBus.

The voice loop and the dashboard are separate programs, so this file is also how they talk: the voice loop
writes events, the dashboard server reads them (`since()`) and pushes them to the browser (Part 11D).
The database runs in WAL mode so one program can read while the other writes.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from .events import Event, EventBus

PC_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PC_ROOT / "config" / "system.yaml"
MAX_ROWS = 1000
MAX_PAGE = 200


def default_db_path(path=None) -> Path:
    if path:
        return Path(path)
    if os.environ.get("HEYCOLE_ACTIVITY_DB"):      # used by the tests so they never touch your real database
        return Path(os.environ["HEYCOLE_ACTIVITY_DB"])
    cfg = Path(os.environ.get("HEYCOLE_SYSTEM_CONFIG") or DEFAULT_CONFIG)
    rel = "./data/activity.db"
    if cfg.exists():
        rel = ((yaml.safe_load(cfg.read_text(encoding="utf-8-sig")) or {}).get("databases") or {}).get("activity", rel)
    p = Path(rel)
    return p if p.is_absolute() else PC_ROOT / p


class ActivityLog:
    def __init__(self, path=None, max_rows: int = MAX_ROWS):
        self.path = default_db_path(path)
        self.max_rows = max(10, int(max_rows))
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        # events arrive from the voice thread, reads from the web server: allow both
        self._db = sqlite3.connect(str(self.path), check_same_thread=False, timeout=3.0)
        if str(self.path) != ":memory:":
            try:                                    # lets the dashboard read while the voice loop writes
                self._db.execute("PRAGMA journal_mode=WAL")
                self._db.execute("PRAGMA synchronous=NORMAL")
            except sqlite3.DatabaseError:
                pass                                # keep the default mode rather than refuse to start
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS activity ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL,"
            " type TEXT NOT NULL, data TEXT NOT NULL)")
        self._db.commit()
        self._detach = None

    def close(self) -> None:
        self.detach()
        with self._lock:
            self._db.close()

    # ---- write -------------------------------------------------------------
    def add(self, event: Event) -> None:
        payload = json.dumps(event.data, ensure_ascii=False)
        with self._lock:
            self._db.execute("INSERT INTO activity(ts, type, data) VALUES(?,?,?)",
                             (event.ts, event.type, payload))
            self._db.execute(
                "DELETE FROM activity WHERE id <= (SELECT MAX(id) FROM activity) - ?", (self.max_rows,))
            self._db.commit()

    def clear(self) -> int:
        with self._lock:
            n = self._db.execute("SELECT COUNT(*) FROM activity").fetchone()[0]
            self._db.execute("DELETE FROM activity")
            self._db.commit()
        return n

    def attach(self, bus: EventBus) -> None:
        """Record every event published on the bus."""
        self.detach()
        self._detach = bus.subscribe(self.add)

    def detach(self) -> None:
        if self._detach:
            self._detach()
            self._detach = None

    # ---- read --------------------------------------------------------------
    def last_id(self) -> int:
        """Id of the newest saved event, or 0 when there are none."""
        with self._lock:
            return int(self._db.execute("SELECT COALESCE(MAX(id), 0) FROM activity").fetchone()[0])

    def since(self, after_id: int, limit: int = 100) -> List[Dict[str, Any]]:
        """Events newer than `after_id`, OLDEST first (so a live feed can send them in order)."""
        limit = max(1, min(int(limit), MAX_PAGE))
        with self._lock:
            rows = self._db.execute(
                "SELECT id, ts, type, data FROM activity WHERE id > ? ORDER BY id ASC LIMIT ?",
                (int(after_id), limit)).fetchall()
        return [_row(r) for r in rows]

    def count(self) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM activity").fetchone()[0]

    def recent(self, limit: int = 50, before_id: Optional[int] = None,
               type: Optional[str] = None) -> List[Dict[str, Any]]:
        """Newest first. Use before_id (the last id you got) to page further back."""
        limit = max(1, min(int(limit), MAX_PAGE))
        sql, args = "SELECT id, ts, type, data FROM activity", []
        where = []
        if before_id is not None:
            where.append("id < ?"); args.append(int(before_id))
        if type:
            where.append("type = ?"); args.append(type)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [_row(r) for r in rows]


def _row(r) -> Dict[str, Any]:
    i, ts, t, data = r
    try:
        d = json.loads(data)
    except ValueError:
        d = {}                              # a damaged row is shown empty, never crashes the page
    return {"id": i, "ts": ts, "type": t, "data": d if isinstance(d, dict) else {}}
