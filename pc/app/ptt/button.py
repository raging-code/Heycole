"""How the dashboard and the voice loop talk about the hold button (Part 18).

They are separate programs on the same PC, so the button state lives in two tiny files (the same idea as activity.db):

    ptt_down.json    written by the dashboard:    {"down": true,  "ts": <time>}   repeated while the button is held
    ptt_alive.json   written by the voice loop:   {"ts": <time>}                  about once a second, so the dashboard
                                                                                   can tell whether `listen` is running

A button counts as held only while its heartbeat is fresh (hold_timeout_s). If the browser tab is closed, the network
drops or the page crashes while the button is down, the heartbeat stops and recording ends by itself.
Nothing here ever raises: a missing or locked file means "no change" / "not ready".
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Callable, Optional

PC_ROOT = Path(__file__).resolve().parents[2]


def default_dir(path=None) -> Path:
    if path:
        return Path(path)
    if os.environ.get("HEYCOLE_PTT_DIR"):          # the tests use this so they never touch your real pc/data
        return Path(os.environ["HEYCOLE_PTT_DIR"])
    return PC_ROOT / "data" / "ptt"


class PttSignal:
    def __init__(self, directory=None, clock: Callable[[], float] = time.time,
                 hold_timeout_s: float = 1.5, alive_timeout_s: float = 3.0):
        self.dir = default_dir(directory)
        self._clock = clock
        self.hold_timeout_s = hold_timeout_s
        self.alive_timeout_s = alive_timeout_s

    # ---- small file helpers ------------------------------------------------
    def _write(self, name: str, data: dict) -> bool:
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.dir / f".{name}.{os.getpid()}.tmp"
            tmp.write_text(json.dumps(data), encoding="utf-8")
            for _ in range(5):                      # on Windows the other program may be reading at this moment
                try:
                    os.replace(tmp, self.dir / name)
                    return True
                except PermissionError:
                    time.sleep(0.01)
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        return False

    def _read(self, name: str) -> Optional[dict]:
        try:
            data = json.loads((self.dir / name).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except FileNotFoundError:
            return {}                               # never written yet: a real answer ("not held")
        except Exception:
            return None                             # half-written / locked: no answer, try again

    # ---- dashboard side ----------------------------------------------------
    def set_down(self, down: bool) -> bool:
        return self._write("ptt_down.json", {"down": bool(down), "ts": self._clock()})

    # ---- voice-loop side ---------------------------------------------------
    def is_down(self) -> Optional[bool]:
        """True while the button is held, False when it is not, None when the file could not be read just now."""
        d = self._read("ptt_down.json")
        if d is None:
            return None
        if not d.get("down"):
            return False
        try:
            return self._clock() - float(d.get("ts", 0)) <= self.hold_timeout_s
        except (TypeError, ValueError):
            return False

    def beat(self) -> bool:
        return self._write("ptt_alive.json", {"ts": self._clock()})

    # ---- dashboard side ----------------------------------------------------
    def listener_ready(self) -> bool:
        d = self._read("ptt_alive.json")
        if not d:
            return False
        try:
            return self._clock() - float(d.get("ts", 0)) <= self.alive_timeout_s
        except (TypeError, ValueError):
            return False
