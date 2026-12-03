#!/usr/bin/env node
/**
 * Hey Cole - Patch 21: lock screen. After 3 unrecognised voices the whole dashboard shows ONLY a password box.
 *
 *  - The voice loop writes its lock to pc/data/lock_state.json (next to credentials.db). The dashboard reads it.
 *    The lock survives a restart of `listen`.
 *  - Locked = a full-screen page with one password input. Nothing else is shown: no menu, no bot, no buttons.
 *    It appears within ~1.5 s (also on a page that is not signed in) and goes away when the admin password is right.
 *  - While locked, the dashboard server refuses every other /api request (HTTP 423), so nothing can be changed or
 *    triggered behind the screen.
 *  - Only the password unlocks (or `python -m app.credentials unlock`, or the recovery code). The owner's voice no
 *    longer unlocks by itself, and it does not get commands through while locked.
 *  - "It won't unlock" fixed: the dashboard bot kept showing "Locked" after an unlock (it waited for an owner voice
 *    that never came when no voice is enrolled). An "unlocked" event now clears it, and the password unlocks at once
 *    (the dashboard does not wait for the voice loop to notice).
 *
 * Usage (from the repo root):  node patch_21_pc_lock_screen.mjs   [--dry-run]
 * Needs patches up to 20. Idempotent. Afterwards rebuild the dashboard page once:
 *   cd pc/app/dashboard_frontend ; npm run build
 */
import fs from "node:fs";
import path from "node:path";

const DRY = process.argv.includes("--dry-run");
const ROOT = process.cwd();
const p = (...a) => path.join(ROOT, ...a);
const log = (tag, msg) => console.log("  " + tag.padEnd(9) + " " + msg);

const readText = (f) => fs.readFileSync(f, "utf8").replace(/^﻿/, "");
const eolOf = (s) => (s.includes("\r\n") ? "\r\n" : "\n");
const toEol = (s, eol) => s.replace(/\r\n/g, "\n").replace(/\n/g, eol);
function write(rel, content) {
  const file = p(rel);
  const exists = fs.existsSync(file);
  if (exists && readText(file).replace(/\r\n/g, "\n") === content) return log("same", rel);
  log(exists ? "update" : "create", rel);
  if (DRY) return;
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, content);
}
// Replace text pairs in an existing file (LF or CRLF). All anchors must be found, otherwise nothing is changed.
let warned = false;
function editPairs(rel, marker, pairs) {
  const file = p(rel);
  if (!fs.existsSync(file)) { warned = true; return log("skip", rel + " (missing)"); }
  const cur = readText(file);
  if (cur.includes(marker)) return log("same", rel + " (already patched)");
  const eol = eolOf(cur);
  let next = cur;
  for (const [from, to] of pairs) {
    const a = toEol(from, eol);
    if (!next.includes(a)) { warned = true; return log("WARN", rel + ": expected text not found, nothing changed in this file"); }
    next = next.replace(a, () => toEol(to, eol));
  }
  log("update", rel);
  if (!DRY) fs.writeFileSync(file, next);
}
// Add lines after the first line matching one of the regexes (tried in order).
function addAfterLine(rel, marker, res, makeLines) {
  const file = p(rel);
  if (!fs.existsSync(file)) { warned = true; return log("skip", rel + " (missing)"); }
  const cur = readText(file);
  if (cur.includes(marker)) return log("same", rel + " (already patched)");
  const re = res.find((r) => r.test(cur));
  if (!re) { warned = true; return log("WARN", rel + ": anchor line not found, nothing changed"); }
  const eol = eolOf(cur);
  log("update", rel);
  if (!DRY) fs.writeFileSync(file, cur.replace(re, (line) => [line, ...makeLines()].join(eol)));
}
function appendBlock(rel, marker, lines) {
  const file = p(rel);
  const cur = fs.existsSync(file) ? readText(file) : "";
  if (cur.includes(marker)) return log("same", rel + " (already patched)");
  const eol = cur ? eolOf(cur) : "\n";
  log(cur ? "update" : "create", rel);
  if (!DRY) fs.writeFileSync(file, cur + (cur && !/\n$/.test(cur) ? eol : "") + lines.join(eol) + eol);
}

if (!fs.existsSync(p("pc", "app", "interpreter", "__main__.py"))) {
  console.error("\nERROR: run this from the repo root (the folder that contains pc/ and pi/).");
  process.exit(1);
}
if (!fs.existsSync(p("pc", "app", "verification", "watch.py"))) {
  console.log("  NOTE      patches 19 (voiceprint) and 20 are not applied here; apply them first.");
}

// ================================================================ lock state file (shared by the voice loop and the dashboard)
write("pc/app/credentials/lock.py", `"""Part 21: the lock, as a small file both the voice loop and the dashboard can see.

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
`);

// ================================================================ strict lock: only the password unlocks
editPairs("pc/app/verification/verifier.py", "voice_unlocks", [
  ["    def __init__(self, limit: int, count_not_enrolled: bool = False):\n        self.limit = limit\n",
   "    def __init__(self, limit: int, count_not_enrolled: bool = False, voice_unlocks: bool = True):\n" +
   "        self.limit = limit\n" +
   "        # Part 21: False = once locked, even the owner's voice does not unlock; only reset() (admin password) does.\n" +
   "        self.voice_unlocks = voice_unlocks\n"],
  ["        if result.band is Band.ACCEPTED:\n            self.consecutive_failures = 0\n            self.locked = False\n",
   "        if result.band is Band.ACCEPTED:\n" +
   "            if self.locked and not self.voice_unlocks:\n" +
   "                return True                       # Part 21: stays locked until the admin password\n" +
   "            self.consecutive_failures = 0\n            self.locked = False\n"],
]);

editPairs("pc/app/asr/chain.py", "voice_unlocks", [
  ["        if r.band is Band.NOT_ENROLLED:\n            if locked:",
   "        if locked and not getattr(self.tracker, \"voice_unlocks\", True):     # Part 21: nothing gets through while locked\n" +
   "            return out(Outcome.LOCKED, \"I am locked. Enter the admin password on the dashboard.\")\n" +
   "        if r.band is Band.NOT_ENROLLED:\n            if locked:"],
]);

// ================================================================ dashboard bot: "unlocked" event
editPairs("pc/app/activity/events.py", "\"unlocked\"", [
  ["    \"idle\",        # back to waiting for the wake word\n",
   "    \"idle\",        # back to waiting for the wake word\n    \"unlocked\",    # the admin password unlocked Cole (Part 21)\n"],
]);
editPairs("pc/app/activity/turn_events.py", "def unlocked", [
  ["def heard(rep, text: str) -> None:\n",
   "def unlocked(rep) -> None:\n    rep.emit(\"unlocked\")\n\n\ndef heard(rep, text: str) -> None:\n"],
]);

// ================================================================ voice loop: write / honour the lock file
editPairs("pc/app/interpreter/__main__.py", "LockState", [
  ["    from ..credentials import UnlockWatcher\n",
   "    from ..credentials import UnlockWatcher\n    from ..credentials.lock import LockState                # Part 21\n"],
  ["count_not_enrolled=True)   # Part 20",
   "count_not_enrolled=True, voice_unlocks=False)   # Part 20 + 21: only the admin password unlocks"],
  ["    unlock = UnlockWatcher()     # Part 7: lets the admin password (dashboard or python -m app.credentials) unlock a locked Cole\n",
   "    unlock = UnlockWatcher()     # Part 7: lets the admin password (dashboard or python -m app.credentials) unlock a locked Cole\n" +
   "    lockfile = LockState.beside(unlock.store.path)           # Part 21: the dashboard shows its lock screen from this file\n" +
   "    if tracker is not None and lockfile.is_locked():         # still locked from before this start\n" +
   "        tracker.locked = True\n" +
   "        tracker.consecutive_failures = tracker.limit\n" +
   "        print(\"Cole is LOCKED (from before). Unlock with the admin password on the dashboard, or  python -m app.credentials unlock\")\n" +
   "    elif tracker is None:\n" +
   "        lockfile.set(False)\n"],
  ["                print(\"\\n[unlock] Unlocked with the admin password. Say the wake phrase again.\")\n                ev.idle(rep)\n",
   "                lockfile.set(False)                                  # Part 21\n" +
   "                print(\"\\n[unlock] Unlocked with the admin password. Say the wake phrase again.\")\n" +
   "                ev.unlocked(rep)\n                ev.idle(rep)\n"],
  ["                ev.voice_check(rep, o)\n",
   "                ev.voice_check(rep, o)\n" +
   "                if tracker is not None and tracker.locked:           # Part 21: tell the dashboard (full-screen lock)\n" +
   "                    lockfile.set(True)\n"],
]);

// ================================================================ dashboard server: public lock status + unlock, gate everything else
write("pc/app/dashboard_backend/routes_lock.py", `"""The lock screen's server side (Part 21).

    GET  /api/lock          no login:  {"locked": bool, "since": seconds or null}
    POST /api/lock/unlock   no login:  {"password": "..."}  -> unlocks Cole (same wrong-password limit as the login)

While locked, every other /api request is refused with HTTP 423, except the few listed in OPEN below, so nothing behind the
lock screen can be read, changed or triggered. (The live WebSocket still connects, but the lock screen does not show it.)
"""
# NOTE: no \`from __future__ import annotations\` (FastAPI must read the type hints at runtime).
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..credentials.lock import LockState
from .audit import record

OPEN = frozenset({"/api/health", "/api/login", "/api/login/recover", "/api/lock", "/api/lock/unlock",
                  "/api/security/unlock"})


class PasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(max_length=200)


def register_lock_routes(app: FastAPI, creds, password_ok, limiter) -> LockState:
    lock = LockState.beside(creds.path)
    app.state.lock_state = lock

    @app.middleware("http")
    async def locked_gate(request: Request, call_next):
        path = request.url.path.rstrip("/") or "/"
        if path.startswith("/api/") and path not in OPEN and lock.is_locked():
            return JSONResponse({"detail": "Cole is locked. Enter the admin password."}, status_code=423,
                                headers={"Cache-Control": "no-store"})
        return await call_next(request)

    @app.get("/api/lock")
    def lock_status():
        return lock.read()

    @app.post("/api/lock/unlock")
    def lock_unlock(body: PasswordBody, request: Request):
        who = "lock:" + (request.client.host if request.client else "unknown")
        if limiter.blocked(who):
            raise HTTPException(429, "too many attempts, wait a minute")
        if not password_ok(body.password):
            limiter.record_failure(who)
            raise HTTPException(403, "that password is wrong")
        limiter.reset(who)
        try:
            creds.request_unlock()                  # the voice loop picks this up within a second or two
        except Exception:
            raise HTTPException(503, "the unlock could not be saved")
        lock.set(False)                             # the screen opens now, even if the voice loop is not running
        try:
            record(app.state.get_activity, "settings", change="unlock", keys=["unlock"])
        except Exception:
            pass
        return {"locked": False}

    return lock
`);

editPairs("pc/app/dashboard_backend/app.py", "register_lock_routes", [
  ["from .live import register_live_routes\n",
   "from .live import register_live_routes\nfrom .routes_lock import register_lock_routes\n"],
  ["    register_ptt_routes(app, require_auth, ptt_signal)       # Part 18: hold-to-talk button\n",
   "    register_ptt_routes(app, require_auth, ptt_signal)       # Part 18: hold-to-talk button\n" +
   "    register_lock_routes(app, creds, password_ok, limiter)   # Part 21: lock screen + the gate\n"],
  ["    GET/POST /api/ptt  ",
   "    GET  /api/lock, POST /api/lock/unlock    the lock screen (no login); everything else answers 423 while locked (Part 21)\n    GET/POST /api/ptt  "],
]);

// the other ways to unlock (password in Voice & Security, recovery code, command line) must open the screen too
editPairs("pc/app/dashboard_backend/routes_security.py", "LockState", [
  ["from ..credentials import MIN_PASSWORD, CredentialError, CredentialStore\n",
   "from ..credentials import MIN_PASSWORD, CredentialError, CredentialStore\nfrom ..credentials.lock import LockState\n"],
  ["            store.request_unlock()\n        except Exception:\n            raise HTTPException(503, \"the unlock could not be saved\")\n",
   "            store.request_unlock()\n        except Exception:\n            raise HTTPException(503, \"the unlock could not be saved\")\n" +
   "        LockState.beside(store.path).set(False)               # Part 21: opens the lock screen\n"],
  ["            store.request_unlock()                            # the recovery code also unlocks the voice loop\n        except Exception:\n            pass\n",
   "            store.request_unlock()                            # the recovery code also unlocks the voice loop\n" +
   "            LockState.beside(store.path).set(False)           # Part 21\n        except Exception:\n            pass\n"],
]);
editPairs("pc/app/credentials/__main__.py", "LockState", [
  ["from .store import CredentialError, CredentialStore\n",
   "from .lock import LockState\nfrom .store import CredentialError, CredentialStore\n"],
  ["            store.use_recovery_code(code, _new_password())\n            store.request_unlock()\n",
   "            store.use_recovery_code(code, _new_password())\n            store.request_unlock()\n            LockState.beside(store.path).set(False)\n"],
  ["            store.request_unlock()\n            print(\"Asked Cole's voice loop to unlock.",
   "            store.request_unlock()\n            LockState.beside(store.path).set(False)\n            print(\"Asked Cole's voice loop to unlock."],
]);

// ================================================================ dashboard page
write("pc/app/dashboard_frontend/src/lockLogic.js", `// Lock screen rules (Part 21). Plain functions, tested in tests/lockLogic.test.mjs.

/** What to tell the person when the unlock request fails. */
export function lockErrorText(err) {
  const s = err && err.status;
  if (s === 403) return "Wrong password.";
  if (s === 429) return "Too many attempts. Wait a minute.";
  if (s === 0) return "Can't reach the dashboard server.";
  return (err && err.message) || "The unlock failed.";
}

/** The next lock state after a poll: a failed poll (null) keeps what we knew. */
export function nextLocked(previous, poll) {
  if (poll && typeof poll.locked === "boolean") return poll.locked;
  return previous;
}
`);

write("pc/app/dashboard_frontend/src/useLock.js", `// Polls GET /api/lock (no login needed) so the lock screen appears by itself, signed in or not.
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import { nextLocked } from "./lockLogic.js";

const POLL_MS = 1500;

export function useLock() {
  const [locked, setLocked] = useState(false);
  const alive = useRef(true);

  const refresh = useCallback(async () => {
    let poll = null;
    try {
      poll = await api.get("/api/lock");
    } catch {
      /* the server is not reachable right now: keep the last known state */
    }
    if (alive.current) setLocked((prev) => nextLocked(prev, poll));
  }, []);

  useEffect(() => {
    alive.current = true;
    refresh();
    const timer = setInterval(refresh, POLL_MS);
    return () => {
      alive.current = false;
      clearInterval(timer);
    };
  }, [refresh]);

  return { locked, refresh };
}
`);

write("pc/app/dashboard_frontend/src/components/LockScreen.jsx", `import { useState } from "react";
import { api } from "../api.js";
import { lockErrorText } from "../lockLogic.js";
import "../lock.css";

// Shown instead of the whole dashboard while Cole is locked: one password box and nothing else.
export default function LockScreen({ onUnlocked }) {
  const [pw, setPw] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    if (!pw || busy) return;
    setBusy(true);
    setError("");
    try {
      await api.post("/api/lock/unlock", { password: pw });
      setPw("");
      onUnlocked();
    } catch (err) {
      setError(lockErrorText(err));
      setPw("");
    }
    setBusy(false);
  }

  return (
    <main className="lockscreen" role="dialog" aria-modal="true" aria-label="Locked">
      <form onSubmit={submit}>
        <h1>Locked</h1>
        <input
          type="password" autoFocus autoComplete="current-password" aria-label="Admin password" placeholder="Admin password"
          value={pw} onChange={(e) => setPw(e.target.value)} disabled={busy}
        />
        <button type="submit" disabled={!pw || busy}>{busy ? "Checking" : "Unlock"}</button>
        {error && <p className="lock-error" role="alert">{error}</p>}
      </form>
    </main>
  );
}
`);

write("pc/app/dashboard_frontend/src/lock.css", `/* Lock screen (Part 21): covers everything, one password box */
.lockscreen {
  position: fixed;
  inset: 0;
  z-index: 2147483647;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  background: var(--screen, #0d1331);
  color: #e8ecf8;
}
.lockscreen form {
  width: min(340px, 100%);
  display: grid;
  gap: 12px;
  text-align: center;
}
.lockscreen h1 { font-size: 1.5rem; color: #e8ecf8; }
.lockscreen input {
  width: 100%;
  padding: 12px 14px;
  font: inherit;
  color: #17202c;
  background: #fff;
  border: 2px solid transparent;
  border-radius: 10px;
}
.lockscreen input:focus { outline: none; border-color: var(--c-idle, #9bd3ff); }
.lockscreen button {
  padding: 12px 14px;
  font: inherit;
  font-weight: 600;
  color: #0d1331;
  background: var(--c-idle, #9bd3ff);
  border: 0;
  border-radius: 10px;
  cursor: pointer;
}
.lockscreen button:disabled { opacity: 0.5; cursor: default; }
.lockscreen .lock-error { margin: 0; color: #ff9d94; }
`);

editPairs("pc/app/dashboard_frontend/src/App.jsx", "useLock", [
  ["import Login from \"./components/Login.jsx\";\n",
   "import LockScreen from \"./components/LockScreen.jsx\";\nimport Login from \"./components/Login.jsx\";\n"],
  ["import \"./pages.css\";\n",
   "import { useLock } from \"./useLock.js\";\nimport \"./pages.css\";\n"],
  ["  if (!token) return <Login notice={notice} onLoggedIn={() => setTokenState(getToken())} />;\n",
   "  const lock = useLock();                      // Part 21: while locked the page is ONLY a password box\n" +
   "  if (lock.locked) return <LockScreen onUnlocked={lock.refresh} />;\n" +
   "  if (!token) return <Login notice={notice} onLoggedIn={() => setTokenState(getToken())} />;\n"],
]);

editPairs("pc/app/dashboard_frontend/src/botState.js", "case \"unlocked\"", [
  ["    case \"idle\":\n      go(\"idle\");\n      break;\n",
   "    case \"idle\":\n      go(\"idle\");\n      break;\n" +
   "    case \"unlocked\":                 // Part 21: the admin password unlocked Cole\n      next.locked = false;\n      go(\"idle\");\n      break;\n"],
  ["  locked: { label: \"Locked\", hint: \"Too many failed attempts. Speak as the owner to unlock\" },",
   "  locked: { label: \"Locked\", hint: \"Too many failed attempts. Enter the admin password to unlock\" },"],
]);

write("pc/app/dashboard_frontend/tests/lockLogic.test.mjs", `import assert from "node:assert/strict";
import test from "node:test";
import { applyEvent, initialState } from "../src/botState.js";
import { lockErrorText, nextLocked } from "../src/lockLogic.js";

test("error wording", () => {
  assert.equal(lockErrorText({ status: 403 }), "Wrong password.");
  assert.match(lockErrorText({ status: 429 }), /Too many/);
  assert.match(lockErrorText({ status: 0 }), /Can't reach/);
  assert.equal(lockErrorText({ status: 500, message: "boom" }), "boom");
});

test("a failed poll keeps the last known state", () => {
  assert.equal(nextLocked(true, null), true);
  assert.equal(nextLocked(false, null), false);
  assert.equal(nextLocked(false, { locked: true }), true);
  assert.equal(nextLocked(true, { locked: false }), false);
});

test("the bot stays locked until the password unlock event", () => {
  let s = applyEvent(initialState(), { type: "verified", data: { outcome: "locked" }, ts: 1 }, 1000);
  assert.equal(s.locked, true);
  s = applyEvent(s, { type: "idle", data: {}, ts: 2 }, 2000);
  assert.equal(s.locked, true);
  s = applyEvent(s, { type: "unlocked", data: {}, ts: 3 }, 3000);
  assert.equal(s.locked, false);
});
`);

// ================================================================ python tests
write("pc/tests/test_lock_screen.py", `import json

import pytest

from app.asr.chain import Outcome, VoiceInput
from app.credentials import CredentialStore, UnlockWatcher
from app.credentials.lock import LockState
from app.verification import AttemptTracker, Band, VerificationResult


# ---------------------------------------------------------------- the lock file
def test_lock_file_roundtrip_and_no_file_for_not_locked(tmp_path):
    lock = LockState.beside(tmp_path / "credentials.db")
    assert lock.path.name == "lock_state.json"
    lock.set(False)
    assert not lock.path.exists() and not lock.is_locked()
    lock.set(True)
    assert lock.is_locked() and lock.read()["since"] is not None
    lock.set(False)
    assert not lock.is_locked() and json.loads(lock.path.read_text())["locked"] is False


def test_damaged_lock_file_means_not_locked(tmp_path):
    lock = LockState(tmp_path / "lock_state.json")
    lock.path.write_text("{ not json")
    assert not lock.is_locked()


# ---------------------------------------------------------------- strict lock: only the password unlocks
def test_default_tracker_still_unlocks_with_the_owner_voice():
    t = AttemptTracker(3)
    for _ in range(3):
        t.record(VerificationResult(Band.FAILED, 0.1, None))
    assert t.locked
    t.record(VerificationResult(Band.ACCEPTED, 0.9, None))
    assert not t.locked


def test_strict_tracker_ignores_the_owner_voice_until_reset():
    t = AttemptTracker(3, voice_unlocks=False)
    for _ in range(3):
        t.record(VerificationResult(Band.FAILED, 0.1, None))
    assert t.locked
    assert t.record(VerificationResult(Band.ACCEPTED, 0.9, None)) is True
    assert t.locked
    t.reset()
    assert not t.locked


class _Cmd:
    class utterance:
        audio = None
        sample_rate = 16000


class _Verifier:
    def __init__(self, bands):
        self.bands = list(bands)

    def verify_utterance(self, utt):
        b = self.bands.pop(0)
        return VerificationResult(b, 0.9 if b is Band.ACCEPTED else 0.1, None)


def test_owner_voice_gets_no_command_through_while_locked():
    bands = [Band.FAILED] * 3 + [Band.ACCEPTED]
    vi = VoiceInput(_Verifier(bands), AttemptTracker(3, voice_unlocks=False), None, [])
    kinds = [vi.process(_Cmd()).kind for _ in range(4)]
    assert kinds == [Outcome.REJECTED, Outcome.REJECTED, Outcome.LOCKED, Outcome.LOCKED]


# ---------------------------------------------------------------- dashboard server
pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from app.activity import ActivityLog  # noqa: E402
from app.dashboard_backend.app import create_app  # noqa: E402
from app.dashboard_backend.settings import load_settings  # noqa: E402

PW = "open sesame 1"


def make(tmp_path):
    s = load_settings(tmp_path / "none.yaml", env={"HEYCOLE_DASHBOARD_PASSWORD": PW, "HEYCOLE_DASHBOARD_SECRET": "s" * 32})
    creds = CredentialStore(tmp_path / "cred.db")
    app = create_app(s, activity=ActivityLog(tmp_path / "act.db"), commands_path=tmp_path / "c.db", credentials=creds)
    c = TestClient(app)
    token = c.post("/api/login", json={"password": PW}).json()["token"]
    return c, {"Authorization": f"Bearer {token}"}, creds, LockState.beside(creds.path)


def test_not_locked_everything_works_and_lock_status_is_public(tmp_path):
    c, h, creds, lock = make(tmp_path)
    assert c.get("/api/lock").json()["locked"] is False
    assert c.get("/api/commands", headers=h).status_code == 200


def test_locked_blocks_the_api_but_not_the_lock_screen_or_login(tmp_path):
    c, h, creds, lock = make(tmp_path)
    lock.set(True)
    assert c.get("/api/lock").json()["locked"] is True                      # no login needed
    for path in ("/api/commands", "/api/status", "/api/security", "/api/hardware", "/api/ptt"):
        r = c.get(path, headers=h)
        assert r.status_code == 423, path
    assert c.post("/api/hardware/safe-off", headers=h).status_code == 423
    assert c.get("/api/health").status_code == 200
    assert c.post("/api/login", json={"password": PW}).status_code == 200
    assert c.get("/").status_code != 423                                     # the page itself still loads


def test_wrong_password_does_not_unlock_right_password_does(tmp_path):
    c, h, creds, lock = make(tmp_path)
    lock.set(True)
    watcher = UnlockWatcher(creds)
    assert c.post("/api/lock/unlock", json={"password": "nope nope nope"}).status_code == 403
    assert lock.is_locked() and not watcher.requested()
    r = c.post("/api/lock/unlock", json={"password": PW})                    # no login token needed
    assert r.status_code == 200 and r.json() == {"locked": False}
    assert not lock.is_locked()
    assert watcher.requested()                                               # the voice loop is told too
    assert c.get("/api/commands", headers=h).status_code == 200


def test_the_old_unlock_card_and_recovery_open_the_screen_too(tmp_path):
    c, h, creds, lock = make(tmp_path)
    lock.set(True)
    assert c.post("/api/security/unlock", headers=h, json={"password": PW}).status_code == 200
    assert not lock.is_locked()


def test_too_many_wrong_passwords_are_limited(tmp_path):
    c, h, creds, lock = make(tmp_path)
    lock.set(True)
    codes = [c.post("/api/lock/unlock", json={"password": "wrong wrong"}).status_code for _ in range(8)]
    assert codes[0] == 403 and codes[-1] == 429
    assert lock.is_locked()
`);

// ================================================================ .gitignore + docs
appendBlock(".gitignore", "lock_state", ["", "# Lock state shared by the voice loop and the dashboard (Part 21)", "pc/data/lock_state.json", "pc/data/lock_state.json.tmp"]);

write("docs/PART21.md", `# Part 21 - lock screen

After **3 unrecognised voices in a row** Cole locks and the dashboard turns into **one password box**: no menu, no bot, no buttons.

## How it works

- The voice loop (\`python -m app.interpreter listen\`) writes the lock to \`pc/data/lock_state.json\`; the dashboard reads it
  (it appears within about 1.5 s, also on a page that is not signed in). The lock survives a restart of \`listen\`.
- While locked, the dashboard server answers every other \`/api\` request with **423**, so nothing can be read, changed or
  triggered behind the screen. Only the lock status, the unlock, the login and the recovery code stay open.
- **Only the admin password unlocks.** Type it in the box. (Also: \`python -m app.credentials unlock\`, the Unlock card under Voice &
  Security, or the recovery code.) The owner's voice no longer unlocks by itself and no command gets through while locked.
- The box opens at once; the voice loop notices within a second or two and prints \`[unlock] Unlocked with the admin password\`.
- Wrong passwords count against the same limit as the login (5 a minute); the box says "Wrong password." or "Too many attempts".

## Why it "would not unlock" before

Unlocking asked the voice loop to unlock, but the dashboard's mini-bot only cleared its "Locked" face when an owner voice was
accepted. With no voice enrolled that never happens, so it stayed "Locked" for ever. Now an \`unlocked\` event clears it.

## After applying

\`\`\`
cd pc/app/dashboard_frontend
npm run build
\`\`\`
Then restart the dashboard and \`listen\`. To test: say "Hey Cole" three times with a voice that is not enrolled (or with nobody enrolled).
The dashboard page switches to the password box and the buzzer beeps. Enter the admin password: the page returns.
If \`listen\` is not running and the lock is stuck, the password box (or \`python -m app.credentials unlock\`) clears it.
`);
addAfterLine("docs/PROGRESS.md", "| 21 ", [/^\| 20 .*$/m, /^\| 19 .*$/m, /^\| 18 .*$/m], () =>
  ["| 21   | PC: lock screen (only a password box after 3 unrecognised voices; only the password unlocks) | Applied (docs/PART21.md; rebuild the page: npm run build) |"]);

console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warned ? "\nSome edits were skipped: see the WARN lines above." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n  cd pc\n  pytest -q tests/test_lock_screen.py\n  cd app\\dashboard_frontend\n  npm run build\n  cd ..\\..\n" +
  "  (restart BOTH:  python -m app.dashboard_backend   and   python -m app.interpreter listen)\n");
