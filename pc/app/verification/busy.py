"""Part 22: tells the running voice loop that a voice job (enrol / recognition test) is in progress.

Every enrolment sentence starts with "Hey Cole,", so the voice loop (python -m app.interpreter listen) wakes on it and
would count each one as an unrecognised voice. The job marks itself with a small file next to voice_auth.db; the voice
loop checks it before every voice check and, while it is active, neither checks, counts, beeps nor runs a command.

    flag = VoiceJobFlag.beside(cfg.resolve(cfg.voice_auth_db))     # pc/data/voice_job_active.json
    flag.begin("enroll")      # job starts: the file is kept fresh by a small background thread
    flag.end()                # job ends: a short grace period follows (the tail of the last sentence)
    flag.active()             # the voice loop asks

If the job dies without calling end(), the flag expires by itself after RUNNING_TTL_S seconds. Every file problem is
swallowed: a flag that cannot be written must never break enrolment.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

RUNNING_TTL_S = 15.0     # a "running" flag that has not been refreshed for this long is stale (crashed job)
GRACE_S = 5.0            # after the job ends, keep ignoring voices this long
BEAT_S = 2.0             # how often a running job refreshes the file


class VoiceJobFlag:
    def __init__(self, path, clock=time.time, beat_s: float = BEAT_S):
        self.path = Path(path)
        self._clock = clock
        self._beat_s = beat_s
        self._stop = None
        self._thread = None

    @classmethod
    def beside(cls, voice_auth_db) -> "VoiceJobFlag":
        return cls(Path(voice_auth_db).with_name("voice_job_active.json"))

    # ------------------------------------------------------------------ the voice loop asks
    def active(self) -> bool:
        try:
            age = self._clock() - os.path.getmtime(self.path)
        except OSError:
            return False
        age = max(age, 0.0)
        try:
            state = json.loads(self.path.read_text(encoding="utf-8")).get("state")
        except Exception:
            state = "running"          # being rewritten at this very moment: treat as running
        return age < (RUNNING_TTL_S if state == "running" else GRACE_S)

    # ------------------------------------------------------------------ the job tells
    def _write(self, state: str, kind: str) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps({"state": state, "kind": kind}), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass

    def begin(self, kind: str = "enroll") -> None:
        self._stop_beat()
        self._write("running", kind)
        stop = threading.Event()
        self._stop = stop

        def beat() -> None:
            while not stop.wait(self._beat_s):
                try:
                    os.utime(self.path, None)
                except OSError:
                    pass

        self._thread = threading.Thread(target=beat, name="voice-job-flag", daemon=True)
        self._thread.start()

    def _stop_beat(self) -> None:
        if self._stop is not None:
            self._stop.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(1.0)
        self._stop = None
        self._thread = None

    def end(self) -> None:
        """The job is over (done, failed or cancelled). The voice loop keeps ignoring voices for GRACE_S seconds."""
        self._stop_beat()
        if self.path.exists():
            self._write("ended", "")
