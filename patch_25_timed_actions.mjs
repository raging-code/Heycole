#!/usr/bin/env node
/**
 * Hey Cole - Patch 25: timed actions. "Turn on the siren for 3 seconds" and "blink all LEDs for 10 seconds"
 * now run exactly that long.
 *
 * THE BUG
 *   "siren for 3 seconds" ran 10 s and "blink all LEDs for 10 seconds" ran 60 s. Nothing carried a duration:
 *   the interpreter ignored "for 3 seconds", the action was only {device, action}, and the Pi fell back to its
 *   safety limits (buzzer 10 s, blink 60 s). The blink loop could also sleep one whole interval past its deadline.
 *
 * THE FIX  (optional duration_seconds, all the way through)
 *   pc/app/interpreter/parser.py     understands "for 3 seconds", "three seconds", "10-second", "half a minute",
 *                                    "1 minute", "5 segundo". Every action in a sentence gets its OWN time.
 *                                    "in 3 seconds" / "after 3 seconds" are delays and are ignored.
 *   pc/app/validator/actions.py      HardwareAction.duration_seconds (0.5 - 60 s) on on/blink/all_on/blink_all/
 *                                    beep/repeated_beep/siren only.
 *   pc/app/interpreter/runner.py     sends it; if the Pi shortened it Cole says "My safety limit is 10 seconds".
 *   pc/app/hardware_client/*         sends it (python -m app.hardware_client send buzzer siren 3).
 *   pc/app/commands/store.py         learned commands keep their duration (old saved rows still load).
 *   pi/app/controller.py, main.py    honour it exactly, never beyond the safety limits; the reply reports
 *                                    duration_seconds and clamped. Pi service version 0.3.0.
 *   pc/app/activity/turn_events.py   a reply with the safety-limit sentence added still counts as a success.
 *   + tests (pi/tests, pc/tests) and docs/PART25.md.
 *
 * Without a duration everything behaves as before.
 *
 * Usage (from the repo root):  node patch_25_timed_actions.mjs   [--dry-run]
 * Needs patches up to 24. Idempotent. Before a file is replaced, the old one is saved next to it as <name>.bak25
 * (only the first time), so you can always go back.
 *
 * AFTER PATCHING - the Pi needs the new code too:
 *   1. Copy pi/app/controller.py and pi/app/main.py to the Pi (or copy the whole pi/ folder; keep its .env and
 *      config/hardware.yaml).   scp pi/app/controller.py pi/app/main.py <user>@<pi-ip>:<path>/pi/app/
 *   2. On the Pi:   sudo systemctl restart heycole-hardware        (check http://<pi-ip>:8420/health -> "0.3.0")
 *   3. On the PC, restart the voice loop:   python -m app.interpreter listen
 *   Try:   python -m app.hardware_client send buzzer siren 3
 * Note: the buzzer safety limit stays 10 s (pi/config/hardware.yaml: buzzer.max_duration_seconds). Raise it if you want
 * sirens longer than that.
 */
import fs from "node:fs";
import path from "node:path";

const DRY = process.argv.includes("--dry-run");
const ROOT = process.cwd();
const p = (...a) => path.join(ROOT, ...a);
const log = (tag, msg) => console.log("  " + tag.padEnd(9) + " " + msg);

const readText = (f) => fs.readFileSync(f, "utf8").replace(/^\uFEFF/, "");
const eolOf = (s) => (s.includes("\r\n") ? "\r\n" : "\n");
const toEol = (s, eol) => s.replace(/\r\n/g, "\n").replace(/\n/g, eol);

// Write a whole file. Keeps the file's own line endings, saves the old file once as <name>.bak25.
function write(rel, content) {
  const file = p(rel);
  const exists = fs.existsSync(file);
  let eol = "\n";
  if (exists) {
    const cur = readText(file);
    if (cur.replace(/\r\n/g, "\n") === content) return log("same", rel);
    eol = eolOf(cur);
  }
  log(exists ? "update" : "create", rel);
  if (DRY) return;
  fs.mkdirSync(path.dirname(file), { recursive: true });
  if (exists && !fs.existsSync(file + ".bak25")) fs.copyFileSync(file, file + ".bak25");
  fs.writeFileSync(file, toEol(content, eol));
}

if (!fs.existsSync(p("pc", "app", "interpreter", "parser.py")) || !fs.existsSync(p("pi", "app", "controller.py"))) {
  console.error("\nERROR: run this from the repo root (the folder that contains pc/ and pi/), with patches up to 24 applied.");
  process.exit(1);
}

console.log(DRY ? "Patch 25 (dry run - nothing is written)" : "Patch 25: timed actions");

const FILES = [
  ["pi/app/controller.py", String.raw`"""Executes allowlisted hardware actions (Part 2).

Rules enforced here:
  * Only (device, action) pairs in allowlist.ALLOWLIST are executed.
  * Every timed behaviour (blink, beep, siren) runs in a cancellable task.
  * The buzzer ALWAYS auto-stops after buzzer.max_duration_seconds.
  * Blinking auto-stops after blink.max_duration_seconds.
  * A request may carry duration_seconds ("siren for 3 seconds"). It is honoured exactly, but never
    beyond the safety limits above (the result says when it was shortened).
  * safe_off() turns everything off and is called on boot/shutdown/fault.
"""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass

from .allowlist import ALLOWLIST
from .config import LED_NAMES, Settings


class ActionRejected(ValueError):
    pass


# Actions that accept duration_seconds. Anything else with a duration is rejected.
TIMED_ACTIONS = {
    "led_1": frozenset(["on", "blink"]),
    "led_2": frozenset(["on", "blink"]),
    "led_3": frozenset(["on", "blink"]),
    "all_leds": frozenset(["all_on", "blink_all"]),
    "buzzer": frozenset(["beep", "repeated_beep", "siren"]),
}
# These always stop by themselves, so with no duration they run for the safety limit.
_ALWAYS_BOUNDED = frozenset(["blink", "blink_all", "siren"])


@dataclass(frozen=True)
class Outcome:
    state: dict
    duration_seconds: float | None = None   # how long a timed action really runs (None = not timed)
    clamped: bool = False                   # True when the request was longer than the safety limit


class _Task:
    def __init__(self, target):
        self.stop = threading.Event()
        self.thread = threading.Thread(target=target, args=(self.stop,), daemon=True)

    def cancel(self):
        self.stop.set()
        if self.thread is not threading.current_thread():
            self.thread.join(timeout=2)

    @property
    def running(self):
        return self.thread.is_alive()


class HardwareController:
    def __init__(self, driver, settings: Settings):
        self._d = driver
        self._s = settings
        self._lock = threading.Lock()   # serialises execute()
        self._io = threading.Lock()     # guards driver calls only (never held while joining)
        self._tasks = {}
        self.safe_off()

    # ---- validation ----------------------------------------------------
    @staticmethod
    def validate(device, action, duration=None):
        if device not in ALLOWLIST:
            raise ActionRejected(f"Unknown device: {device!r}")
        if action not in ALLOWLIST[device]:
            raise ActionRejected(f"Action {action!r} is not allowed for {device!r}")
        if duration is not None:
            if action not in TIMED_ACTIONS.get(device, ()):
                raise ActionRejected(f"Action {action!r} on {device!r} does not take a duration")
            if (isinstance(duration, bool) or not isinstance(duration, (int, float))
                    or not math.isfinite(duration) or duration <= 0):
                raise ActionRejected("duration_seconds must be a positive number")

    # ---- public API ----------------------------------------------------
    def execute(self, device, action, duration=None):
        return self.execute_ex(device, action, duration).state

    def execute_ex(self, device, action, duration=None) -> Outcome:
        """Like execute(), but also reports how long a timed action will really run."""
        self.validate(device, action, duration)
        with self._lock:
            seconds, clamped = self._effective(device, action, duration)
            if device in LED_NAMES:
                self._led_action(device, action, seconds)
            elif device == "all_leds":
                self._all_led_action(action, seconds)
            else:
                self._buzzer_action(action, seconds)
        return Outcome(self.state(), seconds, clamped)

    def _effective(self, device, action, duration):
        """(seconds the action runs, whether the request was shortened). seconds None = not timed."""
        cap = self._s.buzzer_max_seconds if device == "buzzer" else self._s.max_blink_seconds
        if duration is None:
            return (cap, False) if action in _ALWAYS_BOUNDED else (None, False)
        return min(float(duration), cap), float(duration) > cap

    def safe_off(self):
        with self._lock:
            for key in list(self._tasks):
                self._cancel(key)
            self._all_leds_set(False)
            self._buzzer_set(False)

    def state(self):
        return {
            "leds": {n: self._d.led_state(n) for n in LED_NAMES},
            "buzzer_active": self._d.buzzer_active,
            "tasks": sorted(k for k, t in self._tasks.items() if t.running),
        }

    def close(self):
        self.safe_off()
        self._d.close()

    # ---- helpers -------------------------------------------------------
    def _led_set(self, name, on):
        with self._io:
            self._d.set_led(name, on)

    def _all_leds_set(self, on):
        for n in LED_NAMES:
            self._led_set(n, on)

    def _buzzer_set(self, on, freq=None):
        with self._io:
            (self._d.buzzer_on(freq) if on else self._d.buzzer_off())

    def _cancel(self, key):
        task = self._tasks.pop(key, None)
        if task:
            task.cancel()
            return True
        return False

    def _start(self, key, target):
        self._cancel(key)
        task = _Task(target)
        self._tasks[key] = task
        task.thread.start()

    # ---- LEDs ----------------------------------------------------------
    # Task keys: "<led>" = blinking, "<led>:hold" = lit for a set time, then off.
    #            "all_leds" / "all_leds:hold" = the same for the whole group.
    def _led_action(self, name, action, seconds=None):
        if self._cancel("all_leds"):
            self._all_leds_set(False)  # group blink left LEDs in unknown state
        self._cancel(name)
        self._cancel(f"{name}:hold")
        if action == "on":
            self._led_set(name, True)
            if seconds:
                self._start(f"{name}:hold", lambda stop: self._hold([name], stop, seconds))
        elif action == "off":
            self._led_set(name, False)
        elif action == "toggle":
            self._led_set(name, not self._d.led_state(name))
        elif action == "blink":
            self._start(name, lambda stop: self._blink([name], stop, seconds))

    def _all_led_action(self, action, seconds=None):
        for n in (*LED_NAMES, "all_leds"):
            self._cancel(n)
            self._cancel(f"{n}:hold")
        if action == "all_on":
            self._all_leds_set(True)
            if seconds:
                self._start("all_leds:hold", lambda stop: self._hold(list(LED_NAMES), stop, seconds))
        elif action == "all_off":
            self._all_leds_set(False)
        elif action == "blink_all":
            self._start("all_leds", lambda stop: self._blink(list(LED_NAMES), stop, seconds))

    def _hold(self, names, stop, seconds):
        """LEDs are already on: switch them off after ${"`"}seconds${"`"} unless a newer command cancels this."""
        if not stop.wait(seconds):
            for n in names:
                self._led_set(n, False)

    def _blink(self, names, stop, seconds=None):
        seconds = self._s.max_blink_seconds if seconds is None else seconds
        deadline = time.monotonic() + seconds
        on = True
        while not stop.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            for n in names:
                self._led_set(n, on)
            on = not on
            # never sleep past the deadline: this is what made a 10 s blink run long
            stop.wait(min(self._s.blink_interval_seconds, remaining))
        for n in names:
            self._led_set(n, False)

    # ---- Buzzer --------------------------------------------------------
    def _buzzer_action(self, action, seconds=None):
        if action == "stop":
            self._cancel("buzzer")
            self._buzzer_set(False)
        elif action == "beep":
            if seconds:   # "beep for 3 seconds" = one continuous tone for that long
                self._start("buzzer", lambda stop: self._tone(seconds, stop))
            else:
                self._start("buzzer", lambda stop: self._beeps(1, stop))
        elif action == "repeated_beep":
            if seconds:   # keep beeping until the time is up
                self._start("buzzer", lambda stop: self._beeps(None, stop, seconds=seconds))
            else:
                self._start("buzzer", lambda stop: self._beeps(3, stop))
        elif action == "siren":
            self._start("buzzer", lambda stop: self._siren(stop, seconds))

    def _tone(self, seconds, stop):
        try:
            self._buzzer_set(True, 2000)
            stop.wait(seconds)
        finally:
            self._buzzer_set(False)

    def _beeps(self, count, stop, on_s=0.2, off_s=0.2, seconds=None):
        """${"`"}count${"`"} beeps (None = keep going), never past ${"`"}seconds${"`"} (default: the buzzer safety limit)."""
        deadline = time.monotonic() + (self._s.buzzer_max_seconds if seconds is None else seconds)
        try:
            done = 0
            while (count is None or done < count) and not stop.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._buzzer_set(True, 2000)
                stop.wait(min(on_s, remaining))
                self._buzzer_set(False)
                stop.wait(max(0.0, min(off_s, deadline - time.monotonic())))
                done += 1
        finally:
            self._buzzer_set(False)

    def _siren(self, stop, seconds=None):
        deadline = time.monotonic() + (self._s.buzzer_max_seconds if seconds is None else seconds)
        lo, hi, step = 600, 1400, 100
        freq, direction = lo, step
        try:
            while not stop.is_set() and time.monotonic() < deadline:
                self._buzzer_set(True, freq)
                freq += direction
                if freq >= hi or freq <= lo:
                    direction = -direction
                stop.wait(min(0.03, max(0.0, deadline - time.monotonic())))
        finally:
            self._buzzer_set(False)  # auto-stop guarantee
`],
  ["pi/app/main.py", String.raw`"""Hey Cole Pi hardware service (Part 2).

Run:   uvicorn app.main:app --host 0.0.0.0 --port 8420 --env-file .env
Mock:  HEYCOLE_GPIO_MOCK=1 uvicorn app.main:app   (no hardware needed)

Endpoints
    GET  /health     liveness + fault report (no auth; reveals nothing sensitive)
    GET  /schema     the allowlist this Pi enforces
    GET  /state      current LED/buzzer state          [token if configured]
    POST /action     {"device": ..., "action": ..., "duration_seconds": 3 (optional)}  [token if configured]
    POST /safe-off   turn everything off                [token if configured]

Optional shared secret: set HARDWARE_API_TOKEN on both machines and send it
as the X-API-Token header. Recommended even on a LAN.
"""
from __future__ import annotations

import logging
import os
import secrets
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .allowlist import ALLOWLIST
from .config import Settings, load_settings
from .controller import ActionRejected, HardwareController
from .drivers import make_driver

log = logging.getLogger("heycole.pi")
VERSION = "0.3.0"


class ActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device: str
    action: str
    # Optional: run a timed action (blink, siren, on, ...) for exactly this long. Shortened to the safety limit.
    duration_seconds: float | None = Field(default=None, gt=0, allow_inf_nan=False)


def create_app(settings: Settings | None = None, driver=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.controller = None
        app.state.fault = None
        try:
            cfg = settings or load_settings()
            app.state.controller = HardwareController(driver or make_driver(cfg), cfg)  # outputs OFF on boot
            log.info("Hardware controller ready")
        except Exception as exc:  # report fault, never pretend commands work
            app.state.fault = f"{type(exc).__name__}: {exc}"
            log.error("Hardware init failed: %s", app.state.fault)
        yield
        if app.state.controller:
            app.state.controller.close()  # outputs OFF on shutdown

    app = FastAPI(title="Hey Cole Pi Hardware Service", version=VERSION, lifespan=lifespan)

    def require_token(x_api_token: str | None = Header(default=None)):
        expected = os.environ.get("HARDWARE_API_TOKEN", "")
        if expected and not secrets.compare_digest(x_api_token or "", expected):
            raise HTTPException(status_code=401, detail="Invalid or missing X-API-Token")

    def get_controller() -> HardwareController:
        c = app.state.controller
        if c is None:
            raise HTTPException(status_code=503, detail=f"Hardware fault: {app.state.fault}")
        return c

    @app.get("/health")
    def health():
        if app.state.controller is None:
            raise HTTPException(status_code=503, detail=f"fault: {app.state.fault}")
        return {"status": "ok", "version": VERSION, "mock": app.state.controller._d.is_mock}

    @app.get("/schema")
    def schema():
        return ALLOWLIST

    @app.get("/state", dependencies=[Depends(require_token)])
    def state(c: HardwareController = Depends(get_controller)):
        return c.state()

    @app.post("/action", dependencies=[Depends(require_token)])
    def action(req: ActionRequest, c: HardwareController = Depends(get_controller)):
        try:
            out = c.execute_ex(req.device, req.action, req.duration_seconds)  # re-validates independently of the PC
        except ActionRejected as exc:
            raise HTTPException(status_code=400, detail={"accepted": False, "reason": str(exc)})
        return {"accepted": True, "device": req.device, "action": req.action, "state": out.state,
                "duration_seconds": out.duration_seconds, "clamped": out.clamped}

    @app.post("/safe-off", dependencies=[Depends(require_token)])
    def safe_off(c: HardwareController = Depends(get_controller)):
        c.safe_off()
        return {"accepted": True, "state": c.state()}

    return app


app = create_app()
`],
  ["pc/app/validator/actions.py", String.raw`"""Pydantic model + validator for hardware actions (Part 3).

The AI may only PROPOSE an action. Whatever it produces (a dict, JSON text)
goes through validate_action() before anything is sent to the Pi. The Pi then
re-validates independently (belt and suspenders, plan Section 7.2).
"""
from __future__ import annotations

import json
import math
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator, model_validator

from .allowlist import ALLOWLIST

# Actions that may carry duration_seconds ("siren for 3 seconds"). Keep in step with pi/app/controller.py.
TIMED_ACTIONS = {
    "led_1": frozenset(["on", "blink"]),
    "led_2": frozenset(["on", "blink"]),
    "led_3": frozenset(["on", "blink"]),
    "all_leds": frozenset(["all_on", "blink_all"]),
    "buzzer": frozenset(["beep", "repeated_beep", "siren"]),
}
MIN_DURATION_SECONDS = 0.5
MAX_DURATION_SECONDS = 60.0


class ActionValidationError(ValueError):
    """Raised when a proposed action is not in the allowlist."""


class HardwareAction(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    device: str
    action: str
    duration_seconds: Optional[float] = None   # None = no time limit asked for (the Pi's own safety limits still apply)

    @field_validator("duration_seconds", mode="before")
    @classmethod
    def _no_bool(cls, v):
        if isinstance(v, bool):                 # True would silently become 1.0
            raise ValueError("duration_seconds must be a number")
        return v

    @model_validator(mode="after")
    def _check_allowlist(self):
        if self.device not in ALLOWLIST:
            raise ValueError(f"unknown device {self.device!r}")
        if self.action not in ALLOWLIST[self.device]:
            raise ValueError(f"action {self.action!r} is not allowed for {self.device!r}")
        d = self.duration_seconds
        if d is not None:
            if self.action not in TIMED_ACTIONS.get(self.device, ()):
                raise ValueError(f"action {self.action!r} on {self.device!r} does not take a duration")
            if not (math.isfinite(d) and MIN_DURATION_SECONDS <= d <= MAX_DURATION_SECONDS):
                raise ValueError(
                    f"duration must be between {MIN_DURATION_SECONDS:g} and {MAX_DURATION_SECONDS:g} seconds")
        return self


def validate_action(proposed: Any) -> HardwareAction:
    """Accept a dict, a JSON string, or a HardwareAction; return a validated action.

    Raises ActionValidationError with a short human-readable reason.
    Strings are normalised (strip + lowercase) so "LED_1 " == "led_1".
    """
    if isinstance(proposed, HardwareAction):
        return proposed
    if isinstance(proposed, (str, bytes)):
        try:
            proposed = json.loads(proposed)
        except json.JSONDecodeError as exc:
            raise ActionValidationError(f"not valid JSON: {exc.msg}") from exc
    if not isinstance(proposed, dict):
        raise ActionValidationError("action must be an object with 'device' and 'action'")
    cleaned = {
        k: (v.strip().lower() if isinstance(v, str) else v) for k, v in proposed.items()
    }
    try:
        return HardwareAction(**cleaned)
    except ValidationError as exc:
        first = exc.errors()[0]
        reason = first["msg"].removeprefix("Value error, ")
        if first["type"] == "missing":
            reason = f"missing field {first['loc'][0]!r}"
        elif first["type"] == "extra_forbidden":
            reason = f"unexpected field {first['loc'][0]!r}"
        raise ActionValidationError(reason) from exc


def describe_allowed_actions() -> str:
    """Compact text listing for LLM prompts (used in Part 9)."""
    return "\n".join(f"{d}: {', '.join(sorted(a))}" for d, a in ALLOWLIST.items())
`],
  ["pc/app/validator/__init__.py", String.raw`"""PC-side hardware action validator (Part 3).

Public API:
    HardwareAction, validate_action, ActionValidationError,
    describe_allowed_actions, ALLOWLIST
"""
from .actions import (
    MAX_DURATION_SECONDS,
    MIN_DURATION_SECONDS,
    TIMED_ACTIONS,
    ActionValidationError,
    HardwareAction,
    describe_allowed_actions,
    validate_action,
)
from .allowlist import ALLOWLIST

__all__ = [
    "ALLOWLIST",
    "MAX_DURATION_SECONDS",
    "MIN_DURATION_SECONDS",
    "TIMED_ACTIONS",
    "ActionValidationError",
    "HardwareAction",
    "describe_allowed_actions",
    "validate_action",
]
`],
  ["pc/app/interpreter/parser.py", String.raw`"""Rule-based command interpreter: text -> validated hardware actions (Part 9c).

    "Turn on the red light."          -> [led_1 on]
    "blink the green light and beep"  -> [led_2 blink, buzzer beep]
    "all lights off"                  -> [all_leds all_off]
    "turn on the light"               -> AMBIGUOUS: "Which light? red, green or yellow?"
    "open the door"                   -> UNKNOWN

Rules, not a language model: it is instant, needs nothing installed, behaves the same every time
and can only ever produce actions from the allowlist. Every action is passed through
validate_action() (Part 3) before it is returned, so even a bug here cannot produce an action the
Pi would not accept. When unsure it ASKS (AMBIGUOUS) instead of guessing.

A language-model fallback can later sit behind the same ${"`"}interpret()${"`"} function.
"""
from __future__ import annotations

import enum
import re
import unicodedata
from dataclasses import dataclass
from typing import List, Optional, Tuple

from ..validator import (
    MAX_DURATION_SECONDS, MIN_DURATION_SECONDS, TIMED_ACTIONS,
    ActionValidationError, HardwareAction, validate_action,
)
from .config import InterpreterConfig, load_interpreter_config
from .tagalog import english_colours, to_english


class Kind(str, enum.Enum):
    ACTION = "action"          # one or more validated hardware actions
    STATUS = "status"          # the user asked what is on / the state of the hardware
    AMBIGUOUS = "ambiguous"    # understood part of it; ${"`"}reply${"`"} asks the one thing that is missing
    UNKNOWN = "unknown"        # not a hardware command this system supports
    MEMORY = "memory"          # teach / forget / list learned commands (Part 8): nothing is sent to the Pi


@dataclass(frozen=True)
class Interpretation:
    kind: Kind
    actions: Tuple[HardwareAction, ...]
    reply: str                 # short sentence for the voice layer to speak
    text: str                  # the normalised text that was parsed (for logs)


# ---------------- text normalisation ----------------
FILLER = re.compile(
    r"\b(?:please|kindly|could you|can you|would you|will you|i want you to|i would like you to|i'd like you to|"
    r"i want to|go ahead and|just|now|for me|cole|jarvis|hey|ok|okay)\b")
NUMBER_WORDS = {"one": "1", "first": "1", "two": "2", "second": "2", "three": "3", "third": "3"}


def normalise(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower().replace("’", "'"))
    t = "".join(c for c in t if not unicodedata.combining(c))      # "pulá" -> "pula" (Part 13b)
    t = re.sub(r"[^a-z0-9' ]+", " ", t)
    t = to_english(t)                                              # Tagalog / Taglish words -> English (Part 13b)
    t = FILLER.sub(" ", t)
    t = re.sub(r"\b(" + "|".join(NUMBER_WORDS) + r")\b", lambda m: NUMBER_WORDS[m.group(1)], t)
    return re.sub(r"\s+", " ", t).strip()


# ---------------- durations: "for 3 seconds", "ten seconds", "half a minute" ----------------
# Before anything else is done to the sentence, every duration phrase is swapped for a one-word marker
# (zdur30 = 3.0 s). The marker rides along through the Tagalog/filler clean-up and the clause splitter, so
# "siren for 3 seconds and blink red for 10 seconds" gives each action its OWN time. It is turned back
# into seconds, per clause, in _take_duration().
_ONES = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
         "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
         "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60}
_NUM_WORD = (r"(?:(?:" + "|".join(_TENS) + r")(?:[\s-]+(?:" + "|".join(k for k, v in _ONES.items() if v < 10) + r"))?"
             r"|" + "|".join(sorted(_ONES, key=len, reverse=True)) + r")")
_DURATION_RE = re.compile(
    r"\b(?:(?P<pre>for|during|over|within|next|after|in|every|wait|than)\s+)?"
    r"(?:(?:about|around|exactly|just)\s+)?"
    r"(?:(?P<half>half\s+an?)|(?P<art>an?)|(?P<num>\d+(?:\.\d+)?|" + _NUM_WORD + r"))"
    r"\s*-?\s*(?P<unit>seconds?|secs?|minutes?|mins?|segundos?|minuto)\b")
_DELAY_WORDS = {"after", "in", "every", "wait", "than"}      # "in 3 seconds" is a delay, not a length of time
_MARK_RE = re.compile(r"\bzdur(\d+)\b")


def _words_to_number(num: str) -> float:
    if re.fullmatch(r"\d+(?:\.\d+)?", num):
        return float(num)
    return float(sum(_TENS.get(w, 0) + _ONES.get(w, 0) for w in re.split(r"[\s-]+", num)))


def _mark_durations(text: str) -> str:
    def swap(m: "re.Match") -> str:
        if m.group("pre") in _DELAY_WORDS:
            return m.group(0)
        if m.group("art") and m.group("pre") != "for":          # "a second light" is a light, not a time
            return m.group(0)
        unit = 60.0 if m.group("unit").startswith("min") else 1.0
        n = 0.5 if m.group("half") else 1.0 if m.group("art") else _words_to_number(m.group("num"))
        return f" zdur{int(round(n * unit * 10))} "
    return _DURATION_RE.sub(swap, text.lower().replace("’", "'"))


def _take_duration(clause: str) -> Tuple[str, Optional[float]]:
    """Remove the duration marker from a clause. Returns (clause, seconds or None)."""
    found = _MARK_RE.findall(clause)
    if not found:
        return clause, None
    return re.sub(r"\s+", " ", _MARK_RE.sub(" ", clause)).strip(), int(found[-1]) / 10.0


def _spoken_duration(seconds: float) -> str:
    if seconds >= 60 and seconds % 60 == 0:
        m = int(seconds // 60)
        return f"{m} minute{'' if m == 1 else 's'}"
    n = int(seconds) if float(seconds).is_integer() else round(seconds, 1)
    return f"{n} second{'' if n == 1 else 's'}"


_VERBS = [   # (regex, token) applied in order on the normalised text. Device words are never consumed.
    (r"\b(?:turn|switch|power|put|shut|set)\s+(?:off|out|down)\b|\b(?:deactivate|disable|extinguish|kill)\b"
     r"|\boff\b|(?<=light )out\b|(?<=lights )out\b", " OFF "),
    (r"\b(?:turn|switch|power|put|set)\s+on\b|\b(?:light up|activate|enable)\b|\bon\b", " ON "),
    (r"\b(?:blink|blinking|flash|flashing|flicker|pulse)\b", " BLINK "),
    (r"\b(?:toggle|flip)\b", " TOGGLE "),
    (r"\b(?:siren|alarm)\b", " SIREN "),
    (r"\b(?:twice|thrice|repeatedly|repeat|continuously|(?:[2-9]|\d\d+) times|a few times|several times|few times|"
     r"again and again|keep beeping)\b", " REPEAT "),
    (r"\b(?:beep|beeps|beeping|buzz|buzzing|ring|ringing)\b", " BEEP "),
    (r"\b(?:stop|silence|quiet|mute|cancel|halt|end)\b|\bshut up\b", " STOP "),
]
VERB_TOKENS = {"ON", "OFF", "BLINK", "TOGGLE", "SIREN", "REPEAT", "BEEP", "STOP"}
MAIN = {"ON", "OFF", "BLINK", "TOGGLE"}

STATUS_RE = re.compile(r"\b(?:status|state|what is on|what's on|which (?:lights|leds) are on|what is happening)\b")
ALL_RE_OK = re.compile(r"\b(?:all(?!\s+right\b)|every|each|whole)\b")     # "all right, turn on..." is not "all lights"
ALL_NEAR_VERB = re.compile(r"\ball\s+(?:ON|OFF|BLINK)\b|\b(?:ON|OFF|BLINK)\s+all\b")
EVERYTHING_RE = re.compile(r"\beverything\b")
LIGHT_RE = re.compile(r"\b(?:lights?|leds?|lamps?|bulbs?)\b")
BUZZER_RE = re.compile(r"\b(?:buzzer|buzz|beeper)\b")   # "speaker", "sound", "noise" are NOT the buzzer (09d)
# "is the red light on?", "are the lights off", "does the buzzer work" ask about state; they are not commands (09d)
STATE_QUESTION_RE = re.compile(
    r"^(?:is|are|was|were|does|has|isn't|aren't)\b.*\b(?:on|off|active|running|working|lit|blinking|beeping|ringing)\b")
NUMBERED_RE = re.compile(r"\b(?:lights?|leds?|lamps?|bulbs?)\s*(?:number\s*|no\s*)?([1-3])\b")


def canonicalise(norm: str) -> str:
    t = norm
    for rx, tok in _VERBS:
        t = re.sub(rx, tok, t)
    return re.sub(r"\s+", " ", t).strip()


# ---------------- parsing ----------------
def _split_clauses(canon: str) -> List[str]:
    out: List[str] = []
    for chunk in re.split(r"\b(?:and then|then|after that|afterwards|also)\b", canon):
        chunk = chunk.strip()
        if not chunk:
            continue
        cur = ""
        for part in chunk.split(" and "):
            if cur and _has_verb(cur) and _has_verb(part):
                out.append(cur)
                cur = part
            else:
                cur = f"{cur} and {part}" if cur else part
        if cur:
            out.append(cur)
    return out


def _has_verb(s: str) -> bool:
    return any(w in VERB_TOKENS for w in s.split())


class _Need(Exception):
    """Raised inside a clause when something is missing or unsupported."""

    def __init__(self, kind: Kind, reply: str):
        self.kind, self.reply = kind, reply


def interpret(text: str, cfg: Optional[InterpreterConfig] = None) -> Interpretation:
    cfg = cfg or load_interpreter_config()
    norm = normalise(_mark_durations(text))
    if not norm:
        return Interpretation(Kind.UNKNOWN, (), "Sorry, I didn't catch that.", norm)
    canon = canonicalise(norm)
    if STATE_QUESTION_RE.search(norm):
        return Interpretation(Kind.STATUS, (), "Let me check.", norm)
    if STATUS_RE.search(norm) and not _has_verb(canonicalise(STATUS_RE.sub(" ", norm))):
        return Interpretation(Kind.STATUS, (), "Let me check.", norm)

    actions: List[Tuple[str, str, Optional[float]]] = []
    too_long = False
    try:
        clauses = _split_clauses(canon)
        if not clauses:
            raise _Need(Kind.UNKNOWN, _help(cfg))
        for clause in clauses:
            clause, secs = _take_duration(clause)
            if secs is not None:
                too_long = too_long or secs > MAX_DURATION_SECONDS
                secs = min(max(secs, MIN_DURATION_SECONDS), MAX_DURATION_SECONDS)
            for dev, act in _clause_actions(clause, cfg):
                # a time only means something for actions that run for a while ("turn OFF the light for 5 s" does not)
                triple = (dev, act, secs if act in TIMED_ACTIONS.get(dev, ()) else None)
                if triple not in actions:
                    actions.append(triple)
    except _Need as need:
        return Interpretation(need.kind, (), need.reply, norm)

    if len(actions) > cfg.max_actions:
        return Interpretation(Kind.UNKNOWN, (), f"That is too many things at once. Please give me up to {cfg.max_actions}.", norm)
    try:
        validated = tuple(
            validate_action({"device": d, "action": a, **({"duration_seconds": t} if t is not None else {})})
            for d, a, t in actions)
    except ActionValidationError:
        return Interpretation(Kind.UNKNOWN, (), _help(cfg), norm)
    reply = _confirmation(validated, cfg)
    if too_long and any(a.duration_seconds == MAX_DURATION_SECONDS for a in validated):
        reply += " That is the longest I can do."
    return Interpretation(Kind.ACTION, validated, reply, norm)


def _help(cfg: InterpreterConfig) -> str:
    colours = [names[0] for _, names in sorted(cfg.led_names.items())]
    listed = ", ".join(colours[:-1]) + f" and {colours[-1]}" if len(colours) > 1 else (colours[0] if colours else "")
    return f"Sorry, I can only control the {listed} lights and the buzzer." if listed else \
        "Sorry, I can only control the lights and the buzzer."


def _colour_list(cfg: InterpreterConfig) -> str:
    colours = [names[0] for _, names in sorted(cfg.led_names.items())]
    return ", ".join(colours[:-1]) + f" or {colours[-1]}" if len(colours) > 1 else "".join(colours)


def _leds_in(clause: str, cfg: InterpreterConfig) -> List[str]:
    found: List[str] = []
    words = set(clause.split())
    words |= english_colours(words)                                # "pula" -> red, "berde" -> green (Part 13b)
    for dev, names in cfg.led_names.items():
        if any(n.lower() in words for n in names):
            found.append(dev)
    for m in NUMBERED_RE.finditer(clause):
        dev = f"led_{m.group(1)}"
        if dev in cfg.led_names and dev not in found:
            found.append(dev)
    return sorted(found)


def _clause_actions(clause: str, cfg: InterpreterConfig) -> List[Tuple[str, str]]:
    tokens = [w for w in clause.split() if w in VERB_TOKENS]
    verbs = set(tokens)
    leds = _leds_in(clause, cfg)
    buzzer_word = bool(BUZZER_RE.search(clause))
    wants_all = bool(ALL_RE_OK.search(clause)) and bool(LIGHT_RE.search(clause) or ALL_NEAR_VERB.search(clause))
    everything = bool(EVERYTHING_RE.search(clause))
    generic_light = bool(LIGHT_RE.search(clause))

    # ---- nothing to do / not ours ----
    if not verbs:
        if leds or buzzer_word or generic_light:
            what = "the " + cfg.spoken_name(leds[0]) if leds else "the lights" if generic_light else "the buzzer"
            raise _Need(Kind.AMBIGUOUS, f"What should I do with {what}?")
        raise _Need(Kind.UNKNOWN, _help(cfg))

    # ---- buzzer-only verbs (beep / siren / "turn off the siren" / "stop beeping") ----
    sound = verbs & {"BEEP", "REPEAT", "SIREN"}
    if sound:
        if leds or wants_all or everything or (verbs & {"BLINK", "TOGGLE"}):
            raise _Need(Kind.AMBIGUOUS, "I heard lights and the buzzer in one command. Please ask for them one at a time.")
        if verbs & {"OFF", "STOP"}:
            return [("buzzer", "stop")]
        if "SIREN" in verbs:
            return [("buzzer", "siren")]
        if "REPEAT" in verbs:
            return [("buzzer", "repeated_beep")]
        return [("buzzer", "beep")]

    # ---- stop ----
    if "STOP" in verbs and not (verbs & MAIN):
        if everything:
            return [("all_leds", "all_off"), ("buzzer", "stop")]
        if leds:
            return [(d, "off") for d in leds]
        if wants_all:
            return [("all_leds", "all_off")]
        return [("buzzer", "stop")]
    if "STOP" in verbs and "BLINK" in verbs:            # "stop blinking the red light"
        if leds:
            return [(d, "off") for d in leds]
        if wants_all:
            return [("all_leds", "all_off")]
        raise _Need(Kind.AMBIGUOUS, f"Which light should I stop? {_colour_list(cfg)}?")
    verbs.discard("STOP")

    mains = verbs & MAIN
    if len(mains) != 1:
        raise _Need(Kind.AMBIGUOUS, "I heard more than one thing for the same light. Please say it again.")
    verb = next(iter(mains))

    # ---- everything ----
    if everything:
        if verb == "OFF":
            return [("all_leds", "all_off"), ("buzzer", "stop")]
        raise _Need(Kind.UNKNOWN, "I can only turn everything off at once.")

    # ---- lights and/or the buzzer by name ----
    result: List[Tuple[str, str]] = []
    if leds:
        act = {"ON": "on", "OFF": "off", "BLINK": "blink", "TOGGLE": "toggle"}[verb]
        result += [(d, act) for d in leds]
    elif wants_all:
        table = {"ON": "all_on", "OFF": "all_off", "BLINK": "blink_all"}
        if verb not in table:
            raise _Need(Kind.UNKNOWN, "I can't toggle all the lights at once.")
        result.append(("all_leds", table[verb]))
    elif generic_light:
        raise _Need(Kind.AMBIGUOUS, f"Which light? {_colour_list(cfg)}?")
    if buzzer_word:
        if verb == "OFF":
            result.append(("buzzer", "stop"))
        elif verb == "ON":
            result.append(("buzzer", "beep"))
        else:
            raise _Need(Kind.UNKNOWN, "I can't do that with the buzzer.")
    if not result:
        raise _Need(Kind.AMBIGUOUS, f"Which light? {_colour_list(cfg)}?")
    return result


# ---------------- spoken confirmation ----------------
_ACTION_WORDS = {
    ("on", None): "on", ("off", None): "off", ("toggle", None): "toggled", ("blink", None): "blinking",
    ("all_on", None): "on", ("all_off", None): "off", ("blink_all", None): "blinking",
}


def _confirmation(actions, cfg: InterpreterConfig) -> str:
    parts = []
    for a in actions:
        name = cfg.spoken_name(a.device)
        span = f" for {_spoken_duration(a.duration_seconds)}" if a.duration_seconds else ""
        if a.device == "buzzer":
            if a.duration_seconds:
                parts.append({"beep": "Buzzer on", "repeated_beep": "Beeping", "siren": "Siren on"}[a.action] + span + ".")
            else:
                parts.append({"beep": "Beep.", "repeated_beep": "Beeping.", "siren": "Siren on.", "stop": "Buzzer off."}[a.action])
        else:
            parts.append(f"{name.capitalize()} {_ACTION_WORDS[(a.action, None)]}{span}.")
    return " ".join(parts)
`],
  ["pc/app/interpreter/runner.py", String.raw`"""Carry out an Interpretation: send actions to the Pi, or read its state, and return what to say (patch 09d).

    reply = await run_turn(interpretation, client, cfg)

Rules:
  * ACTION     every action goes through HardwareClient.send() (validated again there). If one fails the
               reply is the failure ("I can't reach the hardware controller right now."), never "Red light on."
               The remaining actions are not sent after a failure.
  * STATUS     asks the Pi (GET /state) and summarises it. If the Pi can't be reached, says so.
  * others     (ambiguous / unknown) nothing is sent; the interpreter's own question or apology is the reply.
"""
from __future__ import annotations

from typing import List

from .config import InterpreterConfig
from .parser import Interpretation, Kind, _spoken_duration


def _join(names: List[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def status_reply(state: dict, cfg: InterpreterConfig) -> str:
    """Spoken summary of the Pi's /state: {'leds': {'led_1': True..}, 'buzzer_active': bool, 'tasks': [...]}."""
    state = state or {}
    leds = state.get("leds") or {}
    tasks = set(state.get("tasks") or [])
    group_blink = "all_leds" in tasks
    blinking = [d for d in sorted(leds) if d in tasks or group_blink]
    solid = [d for d in sorted(leds) if leds[d] and d not in blinking]

    def names(devs):
        return [cfg.spoken_name(d).capitalize() if i == 0 else cfg.spoken_name(d) for i, d in enumerate(devs)]

    parts: List[str] = []
    if solid:
        parts.append(f"{_join(names(solid))} {'is' if len(solid) == 1 else 'are'} on.")
    if blinking:
        parts.append(f"{_join(names(blinking))} {'is' if len(blinking) == 1 else 'are'} blinking.")
    if state.get("buzzer_active") or "buzzer" in tasks:
        parts.append("The buzzer is sounding.")
    if not parts:
        return "Everything is off."
    return " ".join(parts)


async def run_turn(result: Interpretation, client, cfg: InterpreterConfig) -> str:
    if result.kind is Kind.ACTION:
        shortened = None
        for action in result.actions:
            payload = {"device": action.device, "action": action.action}
            if action.duration_seconds is not None:
                payload["duration_seconds"] = action.duration_seconds
            res = await client.send(payload)
            if not res.ok:
                return res.spoken_summary()
            if res.clamped and res.duration_seconds:
                shortened = res.duration_seconds
        if shortened:   # the Pi's safety limit is shorter than what was asked: say so instead of confirming a lie
            return f"{result.reply} My safety limit is {_spoken_duration(shortened)}, so it will stop then."
        return result.reply
    if result.kind is Kind.STATUS:
        res = await client.get_state()
        if not res.ok:
            return res.spoken_summary()
        return status_reply(res.pi_state or {}, cfg)
    return result.reply
`],
  ["pc/app/interpreter/__main__.py", String.raw`"""Command interpreter tool (Part 9c).

    python -m app.interpreter "turn on the red light"    interpret one sentence
    python -m app.interpreter shell                      type sentences, one per line (empty line quits)
    python -m app.interpreter listen                     speak: wake word -> voice check -> text -> Pi -> spoken reply

${"`"}listen${"`"} SENDS the action to the Pi (pi_connection in system.yaml) and speaks the result.
Options for listen: --input N|name   --vad silero|energy   --no-verify (skip the voice check)
                    --no-dashboard (do not publish live events to the dashboard)
                    --no-ptt (switch off the dashboard Hold-to-talk button)   --ptt-verify (voice check for it too)
                    --dry-run (print what would be sent; send nothing)   --mute (print replies, do not speak)
"""
import argparse
import asyncio
import sys
import time

from .config import InterpreterConfigError, load_interpreter_config
from .parser import Interpretation, Kind, interpret
from .runner import run_turn


def show(r: Interpretation) -> None:
    if r.kind is Kind.ACTION:
        for a in r.actions:
            span = f"  for {a.duration_seconds:g} s" if a.duration_seconds else ""
            print(f"  ACTION  {a.device} -> {a.action}{span}")
    else:
        print(f"  {r.kind.value.upper()}")
    print(f'  say     "{r.reply}"')


def cmd_one(cfg, text):
    from ..commands import CommandStore, understand
    store = CommandStore()
    try:
        show(understand(text, cfg, store))
    finally:
        store.close()
    return 0


def cmd_shell(cfg):
    from ..commands import CommandStore, understand
    store = CommandStore()
    print("Type a command (empty line to quit). You can teach one too: when I say party mode, blink all lights.")
    try:
        while True:
            try:
                line = input("> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            if not line:
                return 0
            show(understand(line, cfg, store))
    finally:
        store.close()


def cmd_listen(cfg, a):
    from ..commands import CommandStore, understand
    from ..asr import Outcome, Transcriber, VoiceInput, load_asr_config
    from ..asr.wake_phrase import strip_wake_phrase
    from ..asr.wake_trim import trim_command
    from ..audio.config import load_audio_config
    from ..audio.pipeline import AudioPipeline
    from ..activity import Reporter, turn_events as ev
    from ..verification import (AttemptTracker, EcapaEmbedder, SpeakerVerifier, VoiceAuthStore,
                                load_verification_config)
    from ..hardware_client import load_client
    from ..credentials import UnlockWatcher
    from ..credentials.lock import LockState                # Part 21
    from ..verification.busy import VoiceJobFlag            # Part 22
    from ..verification.watch import VoiceprintWatcher    # Part 19
    from ..ptt import PttSignal, PushToTalk                  # Part 18: hold-to-talk button
    from ..wakeword.detector import WakeEvent
    from ..wakeword.gate import CommandUtterance
    from ..tts import Speaker, load_tts_config
    from ..wakeword import (PhraseGate, WakeGate, WakeWordDetector, effective_mode, load_wakeword_config,
                            phrase_description)

    acfg = load_audio_config()
    if a.input is not None:
        acfg.input_device = a.input
    if a.vad:
        acfg.vad_backend = a.vad
    scfg = load_asr_config()
    try:     # Part 23: load the big models side by side in the background instead of one after the other
        from ..startup import start_preload
        start_preload(scfg, None if a.no_verify else load_verification_config())
    except Exception:
        pass
    transcriber = Transcriber(scfg)
    print("Loading speech model ...")
    print(f"  ready in {transcriber.warmup():.1f} s")
    verifier = tracker = vwatch = None
    if not a.no_verify:
        vcfg = load_verification_config()
        vstore = VoiceAuthStore(vcfg.resolve(vcfg.voice_auth_db))
        vp = vstore.load()
        if vp is None:       # Part 19: stay up, but accept no voice until one is enrolled (no restart needed)
            print("No voiceprint enrolled: Cole will not obey any voice until you enrol one (dashboard, or  python -m app.verification enroll).")
        verifier = SpeakerVerifier(vcfg, EcapaEmbedder(vcfg), vp)
        verifier.embedder._ensure()
        getattr(verifier.embedder, "warmup", lambda: None)()      # Part 23: the first real voice check is not the slow one
        tracker = AttemptTracker(vcfg.consecutive_failures_to_lock, count_not_enrolled=True, voice_unlocks=False)   # Part 20 + 21: only the admin password unlocks
        vwatch = VoiceprintWatcher(vstore, verifier, tracker)     # Part 19: follows enrol / delete on the dashboard
    unlock = UnlockWatcher()     # Part 7: lets the admin password (dashboard or python -m app.credentials) unlock a locked Cole
    lockfile = LockState.beside(unlock.store.path)           # Part 21: the dashboard shows its lock screen from this file
    jobflag = VoiceJobFlag.beside(vcfg.resolve(vcfg.voice_auth_db)) if verifier else None    # Part 22: enrol / test running?
    job_note = False
    if tracker is not None and lockfile.is_locked():         # still locked from before this start
        tracker.locked = True
        tracker.consecutive_failures = tracker.limit
        print("Cole is LOCKED (from before). Unlock with the admin password on the dashboard, or  python -m app.credentials unlock")
    elif tracker is None:
        lockfile.set(False)
    wcfg = load_wakeword_config()
    phrase_mode = effective_mode(wcfg) == "phrase"     # Part 13a: no hey_cole.onnx -> recognise the phrase from the transcript
    det = None if phrase_mode else WakeWordDetector.from_config(wcfg)
    pipe = AudioPipeline(acfg)
    ptt = None                                   # Part 18: hold-to-talk (dashboard button). Off with --no-ptt
    if not a.no_ptt:
        ptt = PushToTalk(PttSignal(), acfg.sample_rate, acfg.frame_ms)
        pipe.add_frame_hook(ptt.feed)
        pipe.add_reset_hook(ptt.clear_pre_roll)
    rep = Reporter.disabled() if a.no_dashboard else Reporter.open()   # live events for the dashboard (11D)

    def on_wake(event):
        print(f"\n[wake] score {event.score:.2f}")
        ev.wake(rep, event)

    wake_tr = transcriber
    if phrase_mode and scfg.wake_model_size and scfg.wake_model_size != scfg.model_size:   # Part 14: a faster model just for "Hey Cole"
        wake_tr = Transcriber(scfg.wake_config())
        print(f"Loading wake-phrase model ({scfg.wake_model_size}) ...")
        print(f"  ready in {wake_tr.warmup():.1f} s")
    if phrase_mode:
        gate = PhraseGate(pipe, wake_tr, acfg, wcfg, scfg.wake_phrase_names, on_wake=on_wake,
                          on_heard=((lambda t, d: print(f'  (heard {d:.1f} s, transcribed in {gate.last_transcribe_s:.1f} s) "{t}"'))
                                    if wcfg.phrase_debug else None))
    else:
        gate = WakeGate(pipe, det, acfg, on_wake=on_wake)
    if phrase_mode:
        gate.reuse_transcript = wake_tr is transcriber      # the small model's text is only good enough to find "Hey Cole"
    fast_tr = None                  # Part 15: the small model also gets the first try at a command
    if scfg.fast_command_path and scfg.wake_model_size and scfg.wake_model_size != scfg.model_size:
        import dataclasses
        fast_tr = Transcriber(dataclasses.replace(scfg.wake_config(), initial_prompt=scfg.fast_command_prompt))   # Part 17: hint for LED words
        print(f"Loading fast command model ({scfg.wake_model_size}) ...")
        print(f"  ready in {fast_tr.warmup():.1f} s")
    vi = (VoiceInput(verifier, tracker, transcriber, scfg.wake_phrase_names, trim=scfg.wake_trim,
                     trim_before_s=scfg.wake_trim_before_s, trim_after_s=scfg.wake_trim_after_s,
                     fast_transcriber=fast_tr,
                     fast_accept=lambda t: understand(t, cfg, store).kind is Kind.ACTION)
          if verifier else None)
    tcfg = load_tts_config()
    if a.mute:
        tcfg.enabled = False
    speaker = Speaker(tcfg, pipeline=pipe)
    if tcfg.enabled:       # Part 23: make the usual replies ahead of time (background), so the first one is not slow
        import threading
        from ..startup import common_replies
        threading.Thread(target=getattr(speaker, "prewarm", lambda texts: None), args=(common_replies(cfg),),
                         name="tts-prewarm", daemon=True).start()
    if tcfg.enabled and sys.platform.startswith("win") and speaker._init_backend() == "powershell":
        print("  Note: spoken replies are slow (the PowerShell fallback adds 1-2 s to each). Fix: pip install pywin32")
    store = CommandStore()                   # learned phrases (commands.db)
    loop = asyncio.new_event_loop()          # one event loop for the whole session
    client = None
    if not a.dry_run:
        client = load_client()               # raises a readable error if pi_connection.host is not set
        ok = loop.run_until_complete(client.health())
        print(f"Pi at {client.base_url}: " + ("connected" if ok else "NOT reachable yet (will keep retrying)"))
    print(phrase_description(wcfg) if phrase_mode else det.description)
    print("Say the wake phrase and a command. "
          + ("DRY RUN: nothing is sent to the Pi. " if a.dry_run else "Commands are sent to the Pi. ") + "Ctrl+C to stop.")
    pipe.start()
    ptt_dirty = False                            # Part 18: a button turn just ran: drop what the mic cut out meanwhile
    ptt_quiet_until = 0.0
    ptt_announced = False
    if ptt is not None:
        ptt.start()
        print("Hold-to-talk: hold the button on the dashboard Overview page and speak (no wake phrase needed).")
    try:
        while True:
            if tracker is not None and tracker.locked and unlock.requested():
                tracker.reset()
                lockfile.set(False)                                  # Part 21
                print("\n[unlock] Unlocked with the admin password. Say the wake phrase again.")
                ev.unlocked(rep)
                ev.idle(rep)
            cmd = None
            via_ptt = False
            if ptt is not None:                          # Part 18: hold-to-talk
                if ptt.holding:
                    if not ptt_announced:
                        ptt_announced = True
                        print("\n[hold-to-talk] listening ...")
                        ev.wake(rep, WakeEvent(1.0, 0, "ptt"))
                    time.sleep(0.03)
                    continue
                ptt_announced = False
                if ptt_dirty or time.monotonic() < ptt_quiet_until:
                    if ptt_dirty:
                        ptt_dirty = False
                        ptt_quiet_until = time.monotonic() + 0.8
                    while pipe.get_utterance(timeout=0) is not None:     # speech from the button turn must not wake Cole again
                        pass
                    gate.reset()
                pu = ptt.take()
                if pu is not None:
                    ptt_dirty = True
                    via_ptt = True
                    print(f"[hold-to-talk] heard {pu.duration_s:.1f} s of audio")
                    cmd = CommandUtterance(pu, WakeEvent(1.0, pu.start_frame, "ptt"), followup=True,
                                           seconds_after_wake=pu.duration_s)
                elif ptt.take_short():
                    print("  (button released too fast: hold it while you speak)")
                    ev.idle(rep)
                    continue
            if cmd is None:
                cmd = gate.get_command(timeout=0.2 if ptt is not None else 0.5)
                if not cmd:
                    continue
            t_cmd = time.perf_counter()
            t_proc = 0.0
            if vi and (not via_ptt or a.ptt_verify):         # Part 18: the button skips the voice check (see --ptt-verify)
                if jobflag is not None and jobflag.active():     # Part 22: enrolling / testing a voice right now
                    if not job_note:
                        job_note = True
                        print("  (enrol / voice test is running: the voice check is paused. Nothing is counted, beeped or sent.)")
                    if tracker is not None and not tracker.locked:
                        tracker.reset()                          # forgive anything counted just before enrolment started
                    ev.idle(rep)
                    continue
                job_note = False
                note = vwatch.sync() if vwatch else None         # Part 19: voice deleted / enrolled since the last command?
                if note:
                    print(f"\n  [voice] {note}")
                o = vi.process(cmd)
                t_proc = time.perf_counter() - t_cmd
                ev.voice_check(rep, o)
                if tracker is not None and tracker.locked:           # Part 21: tell the dashboard (full-screen lock)
                    lockfile.set(True)
                vr = o.verification
                if vr.score is not None:       # Part 13d: the number behind ACCEPTED / REJECTED
                    secs = f", {vr.quality.duration_s:.1f} s of audio" if vr.quality else ""
                    print(f"  voice score {vr.score:.2f} (accepted at {vcfg.acceptance_threshold:.2f} or more{secs})")
                if o.kind is not Outcome.COMMAND:
                    q = o.verification.quality
                    extra = f" [{q.duration_s:.1f} s of audio]" if o.kind is Outcome.RETRY and q else ""
                    label = "UNRECOGNISED" if o.kind in (Outcome.REJECTED, Outcome.NOT_ENROLLED) else o.kind.value.upper()     # Part 24
                    print(f"  {label}: {o.hint}{extra}")
                    if o.kind in (Outcome.REJECTED, Outcome.NOT_ENROLLED, Outcome.LOCKED):
                        # Part 20: beep the Pi buzzer so you can hear that this voice was not recognised
                        beep = "repeated_beep" if o.kind is Outcome.LOCKED else "beep"
                        if client is None:
                            print(f"  (dry run: the buzzer would {beep.replace('_', ' ')})")
                        else:
                            try:
                                bres = loop.run_until_complete(client.send({"device": "buzzer", "action": beep}))
                                if not bres.ok:
                                    print(f"  (buzzer not sounded: {bres.message})")
                            except Exception as exc:
                                print(f"  (buzzer not sounded: {exc})")
                    ev.idle(rep)
                    continue
                text = o.text
            else:
                if via_ptt and tracker is not None and tracker.locked:     # Part 19: the button must not walk around the lock
                    print("  LOCKED: hold-to-talk is off while locked. Unlock with the admin password or the owner's voice.")
                    ev.idle(rep)
                    continue
                ev.voice_check_skipped(rep)
                u = cmd.utterance
                t = trim_command(cmd, scfg.wake_trim_before_s, scfg.wake_trim_after_s) if (scfg.wake_trim and not via_ptt) else None
                tr = None
                if via_ptt and fast_tr is not None:          # Part 18: the small model first, as for spoken commands
                    ft = fast_tr.transcribe(u.audio, u.sample_rate)
                    if ft.ok and understand(ft.text, cfg, store).kind is Kind.ACTION:
                        tr = ft
                if tr is None:
                    tr = transcriber.transcribe(t.audio if t else u.audio, u.sample_rate)
                if not tr.ok:
                    print(f"  (nothing usable: {tr.reason})")
                    ev.nothing_usable(rep, tr.reason)
                    ev.idle(rep)
                    continue
                text = tr.text if cmd.followup else strip_wake_phrase(tr.text, scfg.wake_phrase_names)
            if via_ptt:                                      # Part 18: "Hey Cole, ..." said while holding: drop the phrase
                text = strip_wake_phrase(text, scfg.wake_phrase_names) or text
            print(f'  HEARD   "{text}"')
            ev.heard(rep, text)
            t_act0 = time.perf_counter()
            result = understand(text, cfg, store)
            show(result)
            if client is None:
                reply = result.reply
            else:
                reply = loop.run_until_complete(run_turn(result, client, cfg))
                if reply != result.reply:
                    print(f'  RESULT  "{reply}"')
            t_act = time.perf_counter() - t_act0
            ev.result(rep, result, reply, client is None)
            ev.speaking(rep, reply)
            t_say = time.perf_counter()
            speaker.say(reply)
            if wcfg.phrase_debug:
                path = getattr(vi, "last_path", "-") if vi else "no voice check"
                if vi and getattr(vi, "last_fast_text", ""):
                    print(f'  fast model heard "{vi.last_fast_text}" (not a clear action, so the full model ran)')
                print(f"  timing  listen+check+text {t_proc:.1f} s ({path}), act {t_act:.1f} s, speak {time.perf_counter() - t_say:.1f} s")
            ev.idle(rep)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        if ptt is not None:
            ptt.stop()
        pipe.stop()
        store.close()
        rep.close()
        if client is not None:
            loop.run_until_complete(client.aclose())
        loop.close()
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m app.interpreter", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", help='"shell", "listen", or the sentence to interpret')
    ap.add_argument("--input")
    ap.add_argument("--vad", choices=["silero", "energy"])
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="listen: print actions, send nothing to the Pi")
    ap.add_argument("--mute", action="store_true", help="listen: print replies instead of speaking them")
    ap.add_argument("--no-dashboard", action="store_true", help="listen: do not publish live events to the dashboard")
    ap.add_argument("--no-ptt", action="store_true", help="listen: switch off the dashboard hold-to-talk button")
    ap.add_argument("--ptt-verify", action="store_true", help="listen: also run the voice check on hold-to-talk commands")
    a = ap.parse_args(argv)
    try:
        cfg = load_interpreter_config()
        if a.what == "shell":
            return cmd_shell(cfg)
        if a.what == "listen":
            return cmd_listen(cfg, a)
        return cmd_one(cfg, a.what)
    except InterpreterConfigError as exc:
        print(f"\nERROR: {exc}")
        return 1
    except Exception as exc:   # audio / model errors from ${"`"}listen${"`"} get a readable message
        from ..asr import ASRModelMissing
        from ..audio.devices import AudioUnavailable, DeviceNotFound
        if isinstance(exc, (ASRModelMissing, AudioUnavailable, DeviceNotFound, RuntimeError, ValueError, FileNotFoundError)):
            print(f"\nERROR: {exc}")
            return 1
        raise


if __name__ == "__main__":
    sys.exit(main())
`],
  ["pc/app/hardware_client/client.py", String.raw`"""Async client that sends validated actions to the Pi (Part 3).

Behaviour (plan Sections 6.5 / 7.2 / 11):
  * Every action is validated on the PC first; invalid ones never touch the network.
  * Connection failures are retried (retry_attempts total tries, short backoff).
    Only connect-phase failures are retried: a read timeout means the Pi may
    have executed the action, and re-sending a 'toggle' would flip it back.
  * After the retries fail the link enters PI_UNREACHABLE: further hardware
    commands are rejected immediately (no waiting on timeouts) while the
    voice/AI side carries on. The client re-probes /health at most every
    recovery_probe_interval_seconds and returns to CONNECTED when the Pi answers.
  * Result objects never raise for link problems; callers check .ok / .error_code.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import httpx
import yaml

from ..validator import ActionValidationError, validate_action
from .state import LinkState

log = logging.getLogger("heycole.hardware_client")

PC_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PC_ROOT / "config" / "system.yaml"

# error_code values
VALIDATION_REJECTED = "VALIDATION_REJECTED"  # blocked on the PC, nothing sent
PI_UNREACHABLE = "PI_UNREACHABLE"            # cannot reach the Pi
PI_REJECTED = "PI_REJECTED"                  # Pi's own allowlist refused it
PI_FAULT = "PI_FAULT"                        # Pi reachable, GPIO fault
AUTH_FAILED = "AUTH_FAILED"                  # token missing/wrong
UNEXPECTED = "UNEXPECTED_RESPONSE"


@dataclass
class ActionResult:
    ok: bool
    error_code: Optional[str] = None
    message: str = ""
    pi_state: Optional[dict] = None
    link_state: LinkState = LinkState.UNKNOWN
    maybe_executed: bool = False  # True only for read timeouts (outcome unknown)
    duration_seconds: Optional[float] = None  # how long the Pi will really run a timed action
    clamped: bool = False                     # True when the Pi shortened the request to its safety limit

    def spoken_summary(self) -> str:
        """Short text the voice layer can speak/log."""
        if self.ok:
            return "Done."
        return {
            VALIDATION_REJECTED: "That isn't an action I'm allowed to perform.",
            PI_UNREACHABLE: "I can't reach the hardware controller right now.",
            PI_FAULT: "The hardware controller reports a fault.",
            PI_REJECTED: "The hardware controller refused that action.",
            AUTH_FAILED: "The hardware controller rejected my credentials.",
        }.get(self.error_code, "Something went wrong with the hardware.")


class HardwareClient:
    def __init__(
        self,
        host: str,
        port: int = 8420,
        timeout_seconds: float = 2.0,
        retry_attempts: int = 3,
        recovery_probe_interval_seconds: float = 5.0,
        api_token: str = "",
        backoff_seconds: float = 0.2,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        probe_timeout_seconds: Optional[float] = None,   # Part 20: /health may wait longer than a command
        probe_attempts: int = 1,                         # Part 20: tries per /health probe
        probe_failures_before_down: int = 1,             # Part 20: failed probes in a row before CONNECTED drops
    ):
        self.base_url = f"http://{host}:{port}"
        self._retries = max(1, int(retry_attempts))
        self._probe_interval = recovery_probe_interval_seconds
        self._backoff = backoff_seconds
        headers = {"X-API-Token": api_token} if api_token else {}
        self._http = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(timeout_seconds),
            headers=headers,
            transport=transport,
            limits=httpx.Limits(max_keepalive_connections=0),   # Part 20: never reuse a connection the Pi may have just closed
        )
        self._probe_kw = {"timeout": probe_timeout_seconds} if probe_timeout_seconds else {}
        self._probe_attempts = max(1, int(probe_attempts))
        self._down_after = max(1, int(probe_failures_before_down))
        self._probe_failures = 0
        self._state = LinkState.UNKNOWN
        self._last_probe = 0.0
        self._listeners: list[Callable[[LinkState, LinkState], Any]] = []
        self._monitor_task: Optional[asyncio.Task] = None

    # ---- state ----------------------------------------------------------
    @property
    def link_state(self) -> LinkState:
        return self._state

    def on_state_change(self, callback: Callable[[LinkState, LinkState], Any]) -> None:
        """callback(old, new) - used later by the dashboard / mini-bot."""
        self._listeners.append(callback)

    def _set_state(self, new: LinkState) -> None:
        old, self._state = self._state, new
        if new == LinkState.CONNECTED:
            self._probe_failures = 0
        if old != new:
            log.warning("Pi link: %s -> %s", old.value, new.value)
            for cb in self._listeners:
                try:
                    cb(old, new)
                except Exception:  # listener bugs must not break hardware control
                    log.exception("state listener failed")

    # ---- low-level request with retry ------------------------------------
    async def _request(self, method: str, path: str, **kw) -> httpx.Response:
        """Retries connect-phase failures only. Raises httpx errors if all fail."""
        last: Optional[Exception] = None
        for attempt in range(1, self._retries + 1):
            try:
                return await self._http.request(method, path, **kw)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                last = exc
                if attempt < self._retries:
                    await asyncio.sleep(self._backoff * attempt)
        assert last is not None
        raise last

    def _fail_unreachable(self, why: str, maybe_executed: bool = False) -> ActionResult:
        self._set_state(LinkState.PI_UNREACHABLE)
        self._last_probe = time.monotonic()  # start the recovery-probe interval from this failure
        return ActionResult(
            ok=False, error_code=PI_UNREACHABLE, message=why,
            link_state=self._state, maybe_executed=maybe_executed,
        )

    def _from_response(self, resp: httpx.Response) -> ActionResult:
        code = resp.status_code
        if code == 200:
            self._set_state(LinkState.CONNECTED)
            body = resp.json()
            return ActionResult(ok=True, pi_state=body.get("state", body), link_state=self._state,
                                duration_seconds=body.get("duration_seconds"), clamped=bool(body.get("clamped")))
        if code == 401:
            self._set_state(LinkState.CONNECTED)  # reachable; credentials are the problem
            return ActionResult(False, AUTH_FAILED, "Pi rejected X-API-Token", link_state=self._state)
        if code == 503:
            self._set_state(LinkState.PI_FAULT)
            return ActionResult(False, PI_FAULT, _detail(resp), link_state=self._state)
        if code in (400, 422):
            self._set_state(LinkState.CONNECTED)
            return ActionResult(False, PI_REJECTED, _detail(resp), link_state=self._state)
        return ActionResult(False, UNEXPECTED, f"HTTP {code}: {resp.text[:200]}", link_state=self._state)

    async def _call(self, method: str, path: str, **kw) -> ActionResult:
        try:
            resp = await self._request(method, path, **kw)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            return self._fail_unreachable(f"cannot connect to {self.base_url}: {type(exc).__name__}")
        except httpx.ReadTimeout:
            return self._fail_unreachable(
                f"{self.base_url} accepted the connection but did not answer in time; "
                "the action may or may not have run", maybe_executed=True)
        except httpx.HTTPError as exc:
            return self._fail_unreachable(f"network error: {type(exc).__name__}")
        return self._from_response(resp)

    # ---- recovery probing -------------------------------------------------
    async def health(self) -> bool:
        """Probe /health; updates link state. True if the Pi is healthy."""
        self._last_probe = time.monotonic()
        resp = None
        for attempt in range(1, self._probe_attempts + 1):
            try:
                resp = await self._http.get("/health", **self._probe_kw)
                break
            except httpx.HTTPError:
                if attempt < self._probe_attempts:
                    await asyncio.sleep(self._backoff)
        if resp is None:
            # A CONNECTED link only drops after several failed probes in a row; one lost packet is not an outage.
            self._probe_failures += 1
            if self._state != LinkState.CONNECTED or self._probe_failures >= self._down_after:
                self._set_state(LinkState.PI_UNREACHABLE)
            return False
        if resp.status_code == 200:
            self._set_state(LinkState.CONNECTED)
            return True
        self._set_state(LinkState.PI_FAULT if resp.status_code == 503 else LinkState.PI_UNREACHABLE)
        return False

    async def _recover_if_due(self) -> bool:
        """While UNREACHABLE: True if the Pi is back. Rate-limited."""
        if time.monotonic() - self._last_probe < self._probe_interval:
            return False
        return await self.health()

    def start_monitor(self, interval_seconds: Optional[float] = None) -> None:
        """Optional background task that keeps link_state fresh (dashboard use)."""
        if self._monitor_task and not self._monitor_task.done():
            return
        period = interval_seconds or self._probe_interval

        async def loop():
            while True:
                await self.health()
                await asyncio.sleep(period)

        self._monitor_task = asyncio.create_task(loop())

    # ---- public API ---------------------------------------------------------
    async def send(self, proposed: Any) -> ActionResult:
        """Validate on the PC, then execute on the Pi."""
        try:
            action = validate_action(proposed)
        except ActionValidationError as exc:
            return ActionResult(False, VALIDATION_REJECTED, str(exc), link_state=self._state)

        if self._state == LinkState.PI_UNREACHABLE and not await self._recover_if_due():
            return ActionResult(
                False, PI_UNREACHABLE,
                "Pi is unreachable; hardware commands are rejected until it responds",
                link_state=self._state)

        return await self._call("POST", "/action", json=action.model_dump(exclude_none=True))

    async def safe_off(self) -> ActionResult:
        return await self._call("POST", "/safe-off")

    async def get_state(self) -> ActionResult:
        return await self._call("GET", "/state")

    async def aclose(self) -> None:
        if self._monitor_task:
            self._monitor_task.cancel()
        await self._http.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.aclose()


def _detail(resp: httpx.Response) -> str:
    try:
        d = resp.json().get("detail", "")
        return d.get("reason", str(d)) if isinstance(d, dict) else str(d)
    except Exception:
        return resp.text[:200]


def load_client(config_path=None, **overrides) -> HardwareClient:
    """Build a client from pc/config/system.yaml; PI_HOST / PI_PORT / PI_API_TOKEN env vars win."""
    path = Path(config_path or os.environ.get("HEYCOLE_SYSTEM_CONFIG") or DEFAULT_CONFIG)
    cfg = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("pi_connection", {})
    host = os.environ.get("PI_HOST") or cfg.get("host", "")
    if not host or "XXX" in host:
        raise ValueError(
            "Pi host is not configured. Set pi_connection.host in pc/config/system.yaml "
            "or PI_HOST in pc/.env to the Pi's LAN IP address (run ${"`"}hostname -I${"`"} on the Pi)."
        )
    kwargs = dict(
        host=host,
        port=int(os.environ.get("PI_PORT") or cfg.get("port", 8420)),
        timeout_seconds=float(cfg.get("timeout_seconds", 2.0)),
        retry_attempts=int(cfg.get("retry_attempts", 3)),
        recovery_probe_interval_seconds=float(cfg.get("recovery_probe_interval_seconds", 5.0)),
        api_token=os.environ.get("PI_API_TOKEN", ""),
        probe_timeout_seconds=float(cfg.get("probe_timeout_seconds", 4.0)),
        probe_attempts=int(cfg.get("probe_attempts", 2)),
        probe_failures_before_down=int(cfg.get("probe_failures_before_down", 2)),
    )
    kwargs.update(overrides)
    return HardwareClient(**kwargs)
`],
  ["pc/app/hardware_client/__main__.py", String.raw`"""Command-line tester for the PC<->Pi link (Part 3).

    python -m app.hardware_client health
    python -m app.hardware_client state
    python -m app.hardware_client send led_1 on
    python -m app.hardware_client send buzzer beep
    python -m app.hardware_client send buzzer siren 3        (optional 3rd value = seconds)
    python -m app.hardware_client safe-off

Reads PI_HOST / PI_PORT / PI_API_TOKEN from the environment (or pc/.env if
you ${"`"}export $(grep -v '^#' .env | xargs)${"`"} first) and pc/config/system.yaml.
"""
import asyncio
import sys

from . import load_client

USAGE = __doc__


async def main(argv):
    if not argv or argv[0] not in ("health", "state", "send", "safe-off"):
        print(USAGE)
        return 2
    try:
        client = load_client()
    except ValueError as exc:
        print(f"CONFIG ERROR: {exc}")
        return 2
    async with client:
        cmd = argv[0]
        if cmd == "health":
            ok = await client.health()
            print(f"{client.base_url}  ->  {client.link_state.value}")
            return 0 if ok else 1
        if cmd == "send":
            if len(argv) not in (3, 4):
                print("usage: send <device> <action> [seconds]")
                return 2
            proposed = {"device": argv[1], "action": argv[2]}
            if len(argv) == 4:
                try:
                    proposed["duration_seconds"] = float(argv[3])
                except ValueError:
                    print("seconds must be a number")
                    return 2
            res = await client.send(proposed)
        elif cmd == "state":
            res = await client.get_state()
        else:
            res = await client.safe_off()
        print(f"ok={res.ok}  link={res.link_state.value}")
        if res.ok:
            print(f"pi_state={res.pi_state}")
        else:
            print(f"error={res.error_code}: {res.message}")
        return 0 if res.ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
`],
  ["pc/app/commands/store.py", String.raw`"""Learned phrase -> actions database (commands.db, Part 8).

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
        """Databases made before 11E have no ${"`"}enabled${"`"} column. Add it (every old command stays enabled)."""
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
        payload = json.dumps([a.model_dump(exclude_none=True) for a in acts])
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
        """The command for ${"`"}phrase${"`"}. Disabled ones are hidden unless include_disabled (voice never sees them)."""
        row = self._db.execute(f"SELECT {self._COLS} FROM commands WHERE phrase=?", (phrase,)).fetchone()
        cmd = self._row(row) if row else None
        return cmd if cmd and (cmd.enabled or include_disabled) else None

    def list(self, include_disabled: bool = False) -> List[LearnedCommand]:
        rows = self._db.execute(f"SELECT {self._COLS} FROM commands ORDER BY created").fetchall()
        return [c for c in (self._row(r) for r in rows) if c and (c.enabled or include_disabled)]
`],
  ["pc/app/commands/__main__.py", String.raw`"""python -m app.commands list | say "<sentence>" | forget "<phrase>"   (nothing is sent to the Pi)"""
import argparse
import sys

from ..interpreter.__main__ import show
from ..interpreter.config import load_interpreter_config
from ..interpreter.parser import normalise
from .learner import understand
from .store import CommandStore


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m app.commands", description=__doc__)
    ap.add_argument("what", choices=["list", "say", "forget"])
    ap.add_argument("text", nargs="*")
    a = ap.parse_args(argv)
    store = CommandStore()
    try:
        if a.what == "list":
            cmds = store.list()
            if not cmds:
                print("No learned commands yet.")
            for c in cmds:
                acts = ", ".join(f"{x.device}:{x.action}" + (f" ({x.duration_seconds:g}s)" if x.duration_seconds else "") for x in c.actions)
                print(f"  {c.display:<24} {acts}   (used {c.use_count}x)")
            return 0
        text = " ".join(a.text)
        if not text:
            ap.error(f"'{a.what}' needs some text")
        if a.what == "forget":
            print("Forgot it." if store.forget(normalise(text)) else "No such command.")
            return 0
        show(understand(text, load_interpreter_config(), store))
        return 0
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())
`],
  ["pc/app/activity/turn_events.py", String.raw`"""Turn the voice loop's moments into dashboard events (Part 11D).

Small helpers called from ${"`"}python -m app.interpreter listen${"`"}. They only read what they are given and call
${"`"}Reporter.emit${"`"}, which never raises, so none of this can stop Cole from answering.

Event order for one spoken command:
    wake -> verified -> heard -> thinking -> action (or error) -> speaking -> idle
A rejected voice or an unusable recording ends early:  wake -> verified -> idle
"""
from __future__ import annotations

from typing import Any


def _kind(result: Any) -> str:
    k = getattr(result, "kind", None)
    return str(getattr(k, "value", k) or "")


def wake(rep, event: Any) -> None:
    try:
        score = round(float(getattr(event, "score", 0.0)), 3)
    except (TypeError, ValueError):
        score = 0.0
    rep.emit("wake", score=score)


def voice_check(rep, outcome: Any) -> None:
    v = getattr(outcome, "verification", None)
    band = getattr(getattr(v, "band", None), "value", None)
    rep.emit("verified", band=band, outcome=_kind(outcome))


def voice_check_skipped(rep) -> None:
    rep.emit("verified", band="skipped", outcome="command")


def unlocked(rep) -> None:
    rep.emit("unlocked")


def heard(rep, text: str) -> None:
    rep.emit("heard", text=text)
    rep.emit("thinking")


def nothing_usable(rep, reason: Any) -> None:
    rep.emit("error", message=f"nothing usable heard: {reason}")


def result(rep, interpretation: Any, reply: str, dry_run: bool) -> None:
    """Report what happened with the actions. ${"`"}reply${"`"} is what run_turn returned.

    run_turn returns the interpreter's own reply when every action was sent and a different sentence
    (the failure) when one was not, which is how a failure is told apart here.
    """
    if _kind(interpretation) != "action":
        return
    said = getattr(interpretation, "reply", None)
    # run_turn may add a sentence after the interpreter's own reply (e.g. "My safety limit is 10 seconds"): still a success
    if dry_run or reply == said or (said and reply.startswith(said)):
        actions = [{"device": a.device, "action": a.action,
                    **({"duration_seconds": a.duration_seconds} if getattr(a, "duration_seconds", None) else {})}
                   for a in getattr(interpretation, "actions", ())]
        rep.emit("action", actions=actions, text=reply, dry_run=bool(dry_run))
    else:
        rep.emit("error", message=reply)


def speaking(rep, reply: str) -> None:
    rep.emit("speaking", text=reply)


def idle(rep) -> None:
    rep.emit("idle")
`],
  ["pc/app/dashboard_backend/routes_read.py", String.raw`"""Read-only dashboard endpoints (Part 11C). Every route needs a login token and only reads.

    GET /api/status        one-page summary for the status screen
    GET /api/commands      learned commands (phrase, what it does, how often used)
    GET /api/verification  voice-check state and settings (never the voiceprint itself)
    GET /api/activity      event history, newest first: ?limit=50&before_id=123&type=heard
"""
from __future__ import annotations

import threading
import time
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query

from ..activity import EVENT_TYPES, ActivityLog
from ..commands import CommandStore
from ..verification.config import VerificationConfig, load_verification_config
from ..verification.embedder import model_present
from ..verification.store import VoiceAuthStore


def _command_item(c) -> Dict[str, Any]:
    return {"phrase": c.phrase, "display": c.display, "use_count": c.use_count, "enabled": c.enabled,
            "actions": [a.model_dump(exclude_none=True) for a in c.actions]}


def _commands_view(path) -> Dict[str, Any]:
    store = CommandStore(path)
    try:
        items = [_command_item(c) for c in store.list(include_disabled=True)]   # the dashboard shows disabled ones too
    finally:
        store.close()
    return {"count": len(items), "items": items}


def _verification_view(cfg: Optional[VerificationConfig], error: Optional[str]) -> Dict[str, Any]:
    if cfg is None:
        return {"configured": False, "error": error or "verification settings could not be read"}
    out: Dict[str, Any] = {
        "configured": True,
        "model_downloaded": False, "enrolled": False, "samples": 0, "enrolled_at": None, "error": None,
        "acceptance_threshold": cfg.acceptance_threshold,
        "consecutive_failures_to_lock": cfg.consecutive_failures_to_lock,
        "min_audio_seconds": cfg.min_audio_seconds,
        "min_rms": cfg.min_rms,
        "max_clipping_fraction": cfg.max_clipping_fraction,
        "enrollment_samples": cfg.enrollment_samples,
    }
    try:
        out["model_downloaded"] = bool(model_present(cfg.resolve(cfg.model_dir)))
    except Exception:
        out["error"] = "could not check the speaker model"
    try:
        vp = VoiceAuthStore(cfg.resolve(cfg.voice_auth_db)).load()
        if vp:
            out.update(enrolled=True, samples=vp.n_samples, enrolled_at=vp.enrolled_at)
    except Exception:
        out["error"] = "voiceprint could not be read (it may need re-enrolling)"
    return out


def register_read_routes(app: FastAPI, require_auth, commands_path=None,
                         verification_config: Optional[VerificationConfig] = None) -> None:
    router = APIRouter(prefix="/api", dependencies=[Depends(require_auth)])
    lock = threading.Lock()

    def activity() -> ActivityLog:
        with lock:
            if app.state.activity is None:
                app.state.activity = ActivityLog()
            return app.state.activity

    app.state.get_activity = activity            # the live WebSocket (11D) shares this one connection

    def verification():
        if verification_config is not None:
            return verification_config, None
        try:
            return load_verification_config(), None
        except Exception as exc:                 # a bad system.yaml must not break the whole dashboard
            return None, str(exc)[:200]

    @router.get("/status")
    def status():
        log = activity()
        last = log.recent(1)
        cfg, err = verification()
        v = _verification_view(cfg, err)
        return {
            "ok": True,
            "time": time.time(),
            "commands": _commands_view(commands_path)["count"],
            "activity_events": log.count(),
            "last_event": last[0] if last else None,
            "verification": {k: v.get(k) for k in ("configured", "model_downloaded", "enrolled", "error")},
            "live": app.state.bus is not None,
        }

    @router.get("/commands")
    def commands():
        return _commands_view(commands_path)

    @router.get("/verification")
    def verification_info():
        cfg, err = verification()
        return _verification_view(cfg, err)

    @router.get("/activity")
    def activity_history(limit: int = Query(50, ge=1, le=200),
                         before_id: Optional[int] = Query(None, ge=1),
                         type: Optional[str] = Query(None, max_length=32)):
        if type is not None and type not in EVENT_TYPES:
            raise HTTPException(400, "unknown event type")
        items = activity().recent(limit, before_id, type)
        return {"items": items, "next_before_id": items[-1]["id"] if len(items) == limit else None}

    app.include_router(router)
`],
  ["pi/tests/test_hardware.py", String.raw`import os
import time

import pytest

os.environ["HEYCOLE_GPIO_MOCK"] = "1"

from fastapi.testclient import TestClient  # noqa: E402

from app.allowlist import ALLOWLIST  # noqa: E402
from app.config import Settings  # noqa: E402
from app.controller import ActionRejected, HardwareController  # noqa: E402
from app.drivers import MockDriver  # noqa: E402
from app.main import create_app  # noqa: E402

S = Settings(
    led_pins={"led_1": 17, "led_2": 27, "led_3": 22},
    buzzer_pin=23,
    buzzer_max_seconds=0.5,
    blink_interval_seconds=0.02,
    max_blink_seconds=0.3,
)


@pytest.fixture
def ctl():
    c = HardwareController(MockDriver(S), S)
    yield c
    c.close()


@pytest.fixture
def client():
    with TestClient(create_app(settings=S, driver=MockDriver(S))) as c:
        yield c


def test_boot_state_all_off(ctl):
    st = ctl.state()
    assert not any(st["leds"].values()) and not st["buzzer_active"]


def test_led_on_off_toggle(ctl):
    ctl.execute("led_1", "on")
    assert ctl.state()["leds"]["led_1"]
    ctl.execute("led_1", "toggle")
    assert not ctl.state()["leds"]["led_1"]
    ctl.execute("led_2", "on")
    ctl.execute("led_2", "off")
    assert not ctl.state()["leds"]["led_2"]


def test_all_leds(ctl):
    ctl.execute("all_leds", "all_on")
    assert all(ctl.state()["leds"].values())
    ctl.execute("all_leds", "all_off")
    assert not any(ctl.state()["leds"].values())


def test_blink_stops_on_off_and_self_expires(ctl):
    ctl.execute("led_1", "blink")
    time.sleep(0.1)
    assert "led_1" in ctl.state()["tasks"]
    ctl.execute("led_1", "off")
    assert ctl.state()["tasks"] == [] and not ctl.state()["leds"]["led_1"]
    ctl.execute("all_leds", "blink_all")
    time.sleep(S.max_blink_seconds + 0.2)
    assert ctl.state()["tasks"] == [] and not any(ctl.state()["leds"].values())


def test_buzzer_beep_and_stop(ctl):
    ctl.execute("buzzer", "siren")
    time.sleep(0.1)
    assert ctl.state()["buzzer_active"]
    ctl.execute("buzzer", "stop")
    assert not ctl.state()["buzzer_active"]


def test_siren_auto_stops(ctl):
    ctl.execute("buzzer", "siren")
    time.sleep(S.buzzer_max_seconds + 0.3)
    assert not ctl.state()["buzzer_active"] and ctl.state()["tasks"] == []


def test_repeated_beep_finishes_silent(ctl):
    ctl.execute("buzzer", "repeated_beep")
    time.sleep(1.5)
    assert not ctl.state()["buzzer_active"]


def test_safe_off_kills_everything(ctl):
    ctl.execute("all_leds", "blink_all")
    ctl.execute("buzzer", "siren")
    ctl.safe_off()
    st = ctl.state()
    assert not any(st["leds"].values()) and not st["buzzer_active"] and st["tasks"] == []


@pytest.mark.parametrize(
    "device,action",
    [("led_4", "on"), ("led_1", "siren"), ("buzzer", "on"), ("all_leds", "on"), ("; rm -rf /", "on"), ("", "")],
)
def test_rejects_anything_outside_allowlist(ctl, device, action):
    with pytest.raises(ActionRejected):
        ctl.execute(device, action)


# ---------------- timed actions: "siren for 3 seconds", "blink all for 10 seconds" ----------------
# S has buzzer_max_seconds=0.5, max_blink_seconds=0.3, so 0.2 / 0.1 are "shorter than the safety limit".
def test_siren_duration_is_honoured_not_the_full_limit(ctl):
    out = ctl.execute_ex("buzzer", "siren", 0.2)
    assert out.duration_seconds == 0.2 and not out.clamped
    time.sleep(0.1)
    assert ctl.state()["buzzer_active"]
    time.sleep(0.25)                     # 0.35 s in: past the 0.2 s asked for, well before the 0.5 s limit
    assert not ctl.state()["buzzer_active"] and ctl.state()["tasks"] == []


def test_blink_all_duration_stops_on_time(ctl):
    ctl.execute("all_leds", "blink_all", 0.1)
    time.sleep(0.2)                      # past 0.1 s, before the 0.3 s limit
    assert ctl.state()["tasks"] == [] and not any(ctl.state()["leds"].values())


def test_blink_never_sleeps_past_its_deadline():
    slow = Settings(led_pins=S.led_pins, buzzer_pin=23, blink_interval_seconds=0.5, max_blink_seconds=60)
    c = HardwareController(MockDriver(slow), slow)
    try:
        c.execute("led_1", "blink", 0.2)     # one whole 0.5 s interval would have overshot this
        time.sleep(0.35)
        assert c.state()["tasks"] == [] and not c.state()["leds"]["led_1"]
    finally:
        c.close()


def test_duration_longer_than_the_safety_limit_is_shortened_and_reported(ctl):
    out = ctl.execute_ex("buzzer", "siren", 30)
    assert out.clamped and out.duration_seconds == S.buzzer_max_seconds
    out = ctl.execute_ex("all_leds", "blink_all", 30)
    assert out.clamped and out.duration_seconds == S.max_blink_seconds


def test_timed_on_switches_off_by_itself(ctl):
    ctl.execute("led_1", "on", 0.1)
    assert ctl.state()["leds"]["led_1"]
    assert "led_1" not in ctl.state()["tasks"]       # a timed-on light is not "blinking"
    time.sleep(0.2)
    assert not ctl.state()["leds"]["led_1"]


def test_newer_command_cancels_the_timer(ctl):
    ctl.execute("led_1", "on", 0.1)
    ctl.execute("led_1", "on")                       # plain "on": stays on, the old timer must not turn it off
    time.sleep(0.2)
    assert ctl.state()["leds"]["led_1"]


def test_buzzer_beep_and_repeated_beep_with_duration(ctl):
    ctl.execute("buzzer", "beep", 0.2)
    time.sleep(0.1)
    assert ctl.state()["buzzer_active"]              # one steady tone for the whole time
    time.sleep(0.2)
    assert not ctl.state()["buzzer_active"]
    ctl.execute("buzzer", "repeated_beep", 0.3)
    time.sleep(0.45)
    assert not ctl.state()["buzzer_active"] and ctl.state()["tasks"] == []


def test_no_duration_behaves_as_before(ctl):
    assert ctl.execute_ex("led_1", "on").duration_seconds is None
    assert ctl.execute_ex("buzzer", "siren").duration_seconds == S.buzzer_max_seconds


@pytest.mark.parametrize("device,action,duration", [
    ("led_1", "off", 3), ("led_1", "toggle", 3), ("buzzer", "stop", 3), ("all_leds", "all_off", 3),
    ("buzzer", "siren", 0), ("buzzer", "siren", -1), ("buzzer", "siren", float("nan")),
    ("buzzer", "siren", float("inf")), ("buzzer", "siren", "3"), ("buzzer", "siren", True),
])
def test_rejects_bad_durations(ctl, device, action, duration):
    with pytest.raises(ActionRejected):
        ctl.execute(device, action, duration)


def test_allowlist_matches_schema_expectations():
    assert set(ALLOWLIST) == {"led_1", "led_2", "led_3", "all_leds", "buzzer"}


def test_api_health_schema_action(client):
    assert client.get("/health").json()["status"] == "ok"
    assert "buzzer" in client.get("/schema").json()
    r = client.post("/action", json={"device": "led_1", "action": "on"})
    assert r.status_code == 200 and r.json()["state"]["leds"]["led_1"] is True
    assert client.post("/safe-off").json()["state"]["leds"]["led_1"] is False


def test_api_duration(client):
    r = client.post("/action", json={"device": "buzzer", "action": "siren", "duration_seconds": 0.2})
    assert r.status_code == 200 and r.json()["duration_seconds"] == 0.2 and r.json()["clamped"] is False
    r = client.post("/action", json={"device": "buzzer", "action": "siren", "duration_seconds": 30})
    assert r.json()["clamped"] is True and r.json()["duration_seconds"] == S.buzzer_max_seconds
    assert client.post("/action", json={"device": "led_1", "action": "off", "duration_seconds": 3}).status_code == 400
    assert client.post("/action", json={"device": "buzzer", "action": "siren", "duration_seconds": -1}).status_code == 422
    assert client.post("/action", json={"device": "buzzer", "action": "siren", "duration_seconds": 0}).status_code == 422


def test_api_rejects_bad_requests(client):
    r = client.post("/action", json={"device": "led_1", "action": "explode"})
    assert r.status_code == 400 and r.json()["detail"]["accepted"] is False
    assert client.post("/action", json={"device": "led_1", "action": "on", "cmd": "x"}).status_code == 422
    assert client.post("/action", json={"device": "led_1"}).status_code == 422


def test_api_token(monkeypatch, client):
    monkeypatch.setenv("HARDWARE_API_TOKEN", "s3cret")
    body = {"device": "led_1", "action": "on"}
    assert client.post("/action", json=body).status_code == 401
    assert client.post("/action", json=body, headers={"X-API-Token": "bad"}).status_code == 401
    assert client.post("/action", json=body, headers={"X-API-Token": "s3cret"}).status_code == 200
    assert client.get("/health").status_code == 200  # health stays open


def test_fault_mode_reports_503():
    class Boom:
        def __init__(self, *_):
            raise RuntimeError("gpio busy")

    import app.main as m

    orig = m.make_driver
    m.make_driver = Boom
    try:
        with TestClient(create_app(settings=S)) as c:
            assert c.get("/health").status_code == 503
            assert c.post("/action", json={"device": "led_1", "action": "on"}).status_code == 503
    finally:
        m.make_driver = orig
`],
  ["pc/tests/test_interpreter.py", String.raw`"""Part 9c: rule-based command interpreter."""
import random

import pytest

from app.interpreter import InterpreterConfig, InterpreterConfigError, Kind, interpret, load_interpreter_config
from app.interpreter.__main__ import main as cli_main
from app.validator import ALLOWLIST, HardwareAction

CFG = InterpreterConfig()


def acts(text, cfg=CFG):
    r = interpret(text, cfg)
    return r.kind, [(a.device, a.action) for a in r.actions]


# ---------------- single actions ----------------
@pytest.mark.parametrize("text,expected", [
    ("turn on the red light", [("led_1", "on")]),
    ("Turn on the red light.", [("led_1", "on")]),
    ("turn the red light off", [("led_1", "off")]),
    ("switch off the green light please", [("led_2", "off")]),
    ("could you blink the yellow light", [("led_3", "blink")]),
    ("red light on", [("led_1", "on")]),
    ("turn on the read light", [("led_1", "on")]),
    ("light 2 off", [("led_2", "off")]),
    ("turn on light number 3", [("led_3", "on")]),
    ("toggle the red light", [("led_1", "toggle")]),
    ("stop blinking the red light", [("led_1", "off")]),
    ("hey cole turn on the red light", [("led_1", "on")]),
    ("turn on all the lights", [("all_leds", "all_on")]),
    ("all lights off", [("all_leds", "all_off")]),
    ("blink all the lights", [("all_leds", "blink_all")]),
    ("turn off all the LEDs", [("all_leds", "all_off")]),
    ("beep", [("buzzer", "beep")]),
    ("make the buzzer beep twice", [("buzzer", "repeated_beep")]),
    ("beep three times", [("buzzer", "repeated_beep")]),
    ("turn on the siren", [("buzzer", "siren")]),
    ("sound the alarm", [("buzzer", "siren")]),
    ("turn off the siren", [("buzzer", "stop")]),
    ("stop", [("buzzer", "stop")]),
    ("stop beeping", [("buzzer", "stop")]),
    ("turn off the buzzer", [("buzzer", "stop")]),
])
def test_single_commands(text, expected):
    assert acts(text) == (Kind.ACTION, expected)


# ---------------- several actions in one sentence ----------------
@pytest.mark.parametrize("text,expected", [
    ("turn on the red and green lights", [("led_1", "on"), ("led_2", "on")]),
    ("turn on the red light and the green light", [("led_1", "on"), ("led_2", "on")]),
    ("turn on the red light and turn off the green light", [("led_1", "on"), ("led_2", "off")]),
    ("red light on and green light off", [("led_1", "on"), ("led_2", "off")]),
    ("turn on the red light and the buzzer", [("led_1", "on"), ("buzzer", "beep")]),
    ("turn off all lights and the buzzer", [("all_leds", "all_off"), ("buzzer", "stop")]),
    ("blink the green light then beep", [("led_2", "blink"), ("buzzer", "beep")]),
    ("stop everything", [("all_leds", "all_off"), ("buzzer", "stop")]),
    ("turn everything off", [("all_leds", "all_off"), ("buzzer", "stop")]),
])
def test_multiple_actions(text, expected):
    assert acts(text) == (Kind.ACTION, expected)


def test_too_many_actions_is_refused():
    kind, a = acts("turn on the red light and the green light and the yellow light and the buzzer and siren")
    assert kind is Kind.UNKNOWN and a == []


# ---------------- it asks instead of guessing ----------------
@pytest.mark.parametrize("text", [
    "turn on the light", "blink", "turn on", "turn on and off the red light", "the red light",
    "all right turn on the light", "beep the red light", "turn on the red light and turn it off",
])
def test_ambiguous_asks_and_does_nothing(text):
    r = interpret(text, CFG)
    assert r.kind is Kind.AMBIGUOUS, (text, r.kind, r.reply)
    assert r.actions == () and r.reply


def test_which_light_question_lists_the_colours():
    assert interpret("turn on the light", CFG).reply == "Which light? red, green or yellow?"


@pytest.mark.parametrize("text", [
    "open the door", "Thank you.", "what time is it", "play some music", "delete everything",
    "toggle all the lights", "blink the buzzer", "", "   ",
])
def test_unsupported_things_do_nothing(text):
    r = interpret(text, CFG)
    assert r.kind is Kind.UNKNOWN and r.actions == () and r.reply


def test_all_right_is_not_all_lights():
    assert acts("all right turn on the red light") == (Kind.ACTION, [("led_1", "on")])


@pytest.mark.parametrize("text", ["what is the status of the hardware", "which lights are on", "status"])
def test_status_questions(text):
    r = interpret(text, CFG)
    assert r.kind is Kind.STATUS and r.actions == ()


def test_status_word_with_a_command_is_still_a_command():
    assert acts("turn off the red light") == (Kind.ACTION, [("led_1", "off")])


# ---------------- replies ----------------
def test_confirmations_are_short_sentences():
    assert interpret("turn on the red light", CFG).reply == "Red light on."
    assert interpret("blink the green light and beep", CFG).reply == "Green light blinking. Beep."
    assert interpret("turn off all lights", CFG).reply == "All lights off."


# ---------------- safety: nothing outside the allowlist, ever ----------------
def test_fuzz_only_allowlisted_actions_come_out():
    words = ("turn on off the red green yellow light lights led all every beep siren stop blink toggle "
             "buzzer and then please light 1 2 3 everything twice quiet open door music hey cole").split()
    rng = random.Random(7)
    produced = 0
    for _ in range(4000):
        text = " ".join(rng.choice(words) for _ in range(rng.randint(1, 9)))
        r = interpret(text, CFG)
        if r.kind is Kind.ACTION:
            produced += 1
            assert 1 <= len(r.actions) <= CFG.max_actions
            for a in r.actions:
                assert isinstance(a, HardwareAction)
                assert a.device in ALLOWLIST and a.action in ALLOWLIST[a.device]
        else:
            assert r.actions == () and r.reply
    assert produced > 200          # the fuzz really exercised the success path


# ---------------- config ----------------
def test_default_and_repo_config_load():
    assert load_interpreter_config().led_names["led_1"][0] == "red"


def test_custom_colours_from_yaml(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("interpreter:\n  led_names:\n    led_1: [blue]\n    led_2: [white]\n    led_3: [orange]\n", encoding="utf-8-sig")
    cfg = load_interpreter_config(p)
    assert acts("turn on the blue light", cfg) == (Kind.ACTION, [("led_1", "on")])
    assert acts("turn on the white light", cfg) == (Kind.ACTION, [("led_2", "on")])
    assert acts("turn on the red light", cfg)[0] is Kind.AMBIGUOUS      # red is no longer a known colour
    assert interpret("turn on the light", cfg).reply == "Which light? blue, white or orange?"


@pytest.mark.parametrize("body", [
    "interpreter:\n  led_name: {}\n",
    "interpreter:\n  led_names:\n    led_9: [red]\n",
    "interpreter:\n  led_names:\n    led_1: [red]\n    led_2: [red]\n",
    "interpreter:\n  led_names:\n    led_1: []\n",
    "interpreter:\n  led_names:\n    led_1: [two words]\n",
    "interpreter:\n  max_actions: 0\n",
])
def test_config_rejects_bad(tmp_path, body):
    p = tmp_path / "s.yaml"
    p.write_text(body)
    with pytest.raises(InterpreterConfigError):
        load_interpreter_config(p)


# ---------------- cli ----------------
def test_cli_one_sentence(capsys):
    assert cli_main(["turn on the red light"]) == 0
    out = capsys.readouterr().out
    assert "led_1 -> on" in out and "Red light on." in out


# ---------------- patch 09d: questions about state are never commands ----------------
@pytest.mark.parametrize("text", [
    "is the red light on", "is the buzzer on", "are the lights off", "is the speaker on",
    "are all the lights on", "was the green light blinking", "is the red light on please",
])
def test_state_questions_are_status_not_actions(text):
    r = interpret(text, CFG)
    assert r.kind is Kind.STATUS and r.actions == ()


@pytest.mark.parametrize("text", ["turn on the speaker", "turn the sound down", "what is that noise"])
def test_speaker_sound_noise_are_not_the_buzzer(text):
    r = interpret(text, CFG)
    assert r.actions == () and not any(a.device == "buzzer" for a in r.actions)


@pytest.mark.parametrize("text,expected", [
    ("please buzz the buzzer", [("buzzer", "beep")]),
    ("turn on the buzzer", [("buzzer", "beep")]),
    ("turn the buzzer off", [("buzzer", "stop")]),
    ("sound the alarm", [("buzzer", "siren")]),
])
def test_buzzer_commands_still_work(text, expected):
    assert acts(text) == (Kind.ACTION, expected)


# ---------------- durations: "siren for 3 seconds", "blink all led for 10 seconds" ----------------
def timed(text, cfg=CFG):
    r = interpret(text, cfg)
    return r.kind, [(a.device, a.action, a.duration_seconds) for a in r.actions]


@pytest.mark.parametrize("text,expected", [
    ("turn on the siren for 3 seconds", [("buzzer", "siren", 3.0)]),                  # reported by the user
    ("please blink all led for 10 seconds", [("all_leds", "blink_all", 10.0)]),       # reported by the user
    ("Hey Cole, turn on the siren for three seconds.", [("buzzer", "siren", 3.0)]),
    ("sound the alarm for 5 secs", [("buzzer", "siren", 5.0)]),
    ("siren for a second", [("buzzer", "siren", 1.0)]),
    ("blink the red light for ten seconds", [("led_1", "blink", 10.0)]),
    ("blink all the lights for half a minute", [("all_leds", "blink_all", 30.0)]),
    ("blink all the lights for 1 minute", [("all_leds", "blink_all", 60.0)]),
    ("turn on the red light for 5 seconds", [("led_1", "on", 5.0)]),
    ("turn on all the lights for twenty five seconds", [("all_leds", "all_on", 25.0)]),
    ("turn on the buzzer for 2 seconds", [("buzzer", "beep", 2.0)]),
    ("keep beeping for 4 seconds", [("buzzer", "repeated_beep", 4.0)]),
    ("blink the red and green light for 2.5 seconds", [("led_1", "blink", 2.5), ("led_2", "blink", 2.5)]),
    ("for 5 seconds blink the red light", [("led_1", "blink", 5.0)]),
    ("pakislap ang pula ng 5 segundo", [("led_1", "blink", 5.0)]),
    ("blink the red light for 0 seconds", [("led_1", "blink", 0.5)]),                 # never shorter than the minimum
])
def test_durations(text, expected):
    assert timed(text) == (Kind.ACTION, expected)


def test_each_action_gets_its_own_duration():
    assert timed("turn on the siren for 3 seconds and blink all the lights for 10 seconds") == (
        Kind.ACTION, [("buzzer", "siren", 3.0), ("all_leds", "blink_all", 10.0)])
    assert timed("blink the red light for 5 seconds then beep") == (
        Kind.ACTION, [("led_1", "blink", 5.0), ("buzzer", "beep", None)])


def test_duration_is_spoken_back():
    assert interpret("turn on the siren for 3 seconds", CFG).reply == "Siren on for 3 seconds."
    assert interpret("please blink all led for 10 seconds", CFG).reply == "All lights blinking for 10 seconds."
    assert interpret("blink the red light for 1 second", CFG).reply == "Red light blinking for 1 second."


def test_too_long_is_capped_and_said():
    kind, acts = timed("blink all lights for 5 minutes")
    assert acts == [("all_leds", "blink_all", 60.0)]
    assert "longest I can do" in interpret("blink all lights for 5 minutes", CFG).reply


@pytest.mark.parametrize("text,expected", [
    ("turn on the siren", [("buzzer", "siren", None)]),
    ("blink all the lights", [("all_leds", "blink_all", None)]),
    ("turn on the red light", [("led_1", "on", None)]),
    ("beep", [("buzzer", "beep", None)]),
    ("turn off the red light for 5 seconds", [("led_1", "off", None)]),   # a time means nothing for "off"
    ("turn on the red light in 3 seconds", [("led_1", "on", None)]),      # "in 3 seconds" is a delay, not a length
    ("stop", [("buzzer", "stop", None)]),
])
def test_no_duration_when_none_was_asked_for(text, expected):
    assert timed(text) == (Kind.ACTION, expected)
`],
  ["pc/tests/test_runner.py", String.raw`import asyncio
import json

import httpx

from app.hardware_client import HardwareClient
from app.interpreter import interpret
from app.interpreter.config import InterpreterConfig
from app.interpreter.runner import run_turn, status_reply

CFG = InterpreterConfig()
STATE = {"leds": {"led_1": True, "led_2": True, "led_3": False}, "buzzer_active": False, "tasks": []}


class Pi:
    def __init__(self, handler=None):
        self.requests = []
        self.handler = handler or self._default
        self.transport = httpx.MockTransport(self._h)

    def _default(self, req):
        if req.method == "GET" and req.url.path == "/state":
            return httpx.Response(200, json=STATE)
        body = json.loads(req.content)
        return httpx.Response(200, json={"accepted": True, "device": body["device"], "action": body["action"], "state": STATE})

    def _h(self, req):
        self.requests.append(req)
        return self.handler(req)

    def client(self):
        return HardwareClient("pi.test", backoff_seconds=0, retry_attempts=1, transport=self.transport)


def run(text, pi):
    async def go():
        async with pi.client() as c:
            return await run_turn(interpret(text, CFG), c, CFG)
    return asyncio.run(go())


def test_action_is_sent_and_confirmed():
    pi = Pi()
    assert run("turn on the red light", pi) == "Red light on."
    assert [json.loads(r.content) for r in pi.requests] == [{"device": "led_1", "action": "on"}]


def test_several_actions_are_all_sent():
    pi = Pi()
    run("turn on the red light and beep", pi)
    assert [json.loads(r.content)["device"] for r in pi.requests] == ["led_1", "buzzer"]


def test_duration_is_sent_to_the_pi():
    pi = Pi()
    assert run("turn on the siren for 3 seconds", pi) == "Siren on for 3 seconds."
    assert run("please blink all led for 10 seconds", pi) == "All lights blinking for 10 seconds."
    assert [json.loads(r.content) for r in pi.requests] == [
        {"device": "buzzer", "action": "siren", "duration_seconds": 3.0},
        {"device": "all_leds", "action": "blink_all", "duration_seconds": 10.0},
    ]


def test_pi_safety_limit_is_spoken_not_hidden():
    def limited(req):
        return httpx.Response(200, json={"accepted": True, "state": STATE, "duration_seconds": 10.0, "clamped": True})
    reply = run("turn on the siren for 30 seconds", Pi(limited))
    assert reply.startswith("Siren on for 30 seconds.") and "safety limit is 10 seconds" in reply


def test_status_question_reads_state_and_sends_no_action():
    pi = Pi()
    assert run("is the red light on", pi) == "Red light and green light are on."
    assert [(r.method, r.url.path) for r in pi.requests] == [("GET", "/state")]


def test_ambiguous_and_unknown_send_nothing():
    pi = Pi()
    assert run("turn on the light", pi) == "Which light? red, green or yellow?"
    assert "Sorry" in run("open the door", pi)
    assert pi.requests == []


def test_unreachable_pi_is_spoken_not_confirmed():
    def down(req):
        raise httpx.ConnectError("down")
    assert run("turn on the red light", Pi(down)) == "I can't reach the hardware controller right now."
    assert run("which lights are on", Pi(down)) == "I can't reach the hardware controller right now."


def test_failure_stops_remaining_actions():
    pi = Pi(lambda req: httpx.Response(503, json={"detail": "fault"}))
    reply = run("turn on the red light and beep", pi)
    assert "fault" in reply and len(pi.requests) == 1


def test_status_wording():
    off = {"leds": {"led_1": False, "led_2": False, "led_3": False}, "buzzer_active": False, "tasks": []}
    assert status_reply(off, CFG) == "Everything is off."
    blink = {"leds": {"led_1": False, "led_2": True, "led_3": False}, "buzzer_active": True, "tasks": ["led_2", "buzzer"]}
    assert status_reply(blink, CFG) == "Green light is blinking. The buzzer is sounding."
`],
  ["pc/tests/test_hardware_client.py", String.raw`import asyncio
import json

import httpx
import pytest

from app.hardware_client import HardwareClient, LinkState, load_client
from app.hardware_client.client import (
    AUTH_FAILED, PI_FAULT, PI_REJECTED, PI_UNREACHABLE, VALIDATION_REJECTED,
)
from app.validator import ActionValidationError, describe_allowed_actions, validate_action

OK_BODY = {"accepted": True, "state": {"leds": {"led_1": True}, "buzzer_active": False, "tasks": []}}


class Pi:
    """Scriptable fake Pi built on httpx.MockTransport."""

    def __init__(self, handler=None):
        self.requests = []
        self.handler = handler or (lambda req: httpx.Response(200, json=OK_BODY))
        self.transport = httpx.MockTransport(self._h)

    def _h(self, req):
        self.requests.append(req)
        return self.handler(req)


def make(pi, **kw):
    kw.setdefault("backoff_seconds", 0)
    kw.setdefault("retry_attempts", 3)
    return HardwareClient("pi.test", transport=pi.transport, **kw)


# ---------------- validator ----------------
@pytest.mark.parametrize("bad", [
    {"device": "led_9", "action": "on"}, {"device": "led_1", "action": "siren"},
    {"device": "buzzer", "action": "on"}, {"device": "led_1"}, {"action": "on"},
    {"device": "led_1", "action": "on", "extra": 1}, "not json", "[1,2]", 42, None,
    {"device": "os.system('x')", "action": "on"},
])
def test_validator_rejects(bad):
    with pytest.raises(ActionValidationError):
        validate_action(bad)


def test_validator_accepts_and_normalises():
    assert validate_action({"device": " LED_1 ", "action": "ON"}).device == "led_1"
    assert validate_action('{"device":"buzzer","action":"siren"}').action == "siren"
    assert "buzzer: beep, repeated_beep, siren, stop" in describe_allowed_actions()


def test_validator_duration_rules():
    a = validate_action({"device": "buzzer", "action": "siren", "duration_seconds": 3})
    assert a.duration_seconds == 3.0
    assert validate_action({"device": "buzzer", "action": "siren"}).duration_seconds is None
    for bad in (
        {"device": "led_1", "action": "off", "duration_seconds": 3},        # "off" cannot be timed
        {"device": "buzzer", "action": "stop", "duration_seconds": 3},
        {"device": "buzzer", "action": "siren", "duration_seconds": 0},
        {"device": "buzzer", "action": "siren", "duration_seconds": -2},
        {"device": "buzzer", "action": "siren", "duration_seconds": 61},    # above the PC-side maximum
        {"device": "buzzer", "action": "siren", "duration_seconds": float("nan")},
        {"device": "buzzer", "action": "siren", "duration_seconds": True},
        {"device": "buzzer", "action": "siren", "duration_seconds": "abc"},
    ):
        with pytest.raises(ActionValidationError):
            validate_action(bad)


# ---------------- client ----------------
async def test_send_ok():
    pi = Pi()
    async with make(pi) as c:
        r = await c.send({"device": "led_1", "action": "on"})
    assert r.ok and r.link_state == LinkState.CONNECTED
    assert json.loads(pi.requests[0].content) == {"device": "led_1", "action": "on"}


async def test_duration_is_sent_and_clamp_is_reported():
    body = {**OK_BODY, "duration_seconds": 10.0, "clamped": True}
    pi = Pi(lambda req: httpx.Response(200, json=body))
    async with make(pi) as c:
        r = await c.send({"device": "buzzer", "action": "siren", "duration_seconds": 30})
    assert json.loads(pi.requests[0].content) == {"device": "buzzer", "action": "siren", "duration_seconds": 30.0}
    assert r.ok and r.clamped and r.duration_seconds == 10.0


async def test_invalid_action_never_touches_network():
    pi = Pi()
    async with make(pi) as c:
        r = await c.send({"device": "led_1", "action": "explode"})
    assert not r.ok and r.error_code == VALIDATION_REJECTED and pi.requests == []


async def test_retries_connect_errors_then_succeeds():
    n = {"i": 0}

    def h(req):
        n["i"] += 1
        if n["i"] < 3:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json=OK_BODY)

    async with make(Pi(h)) as c:
        r = await c.send({"device": "led_1", "action": "on"})
    assert r.ok and n["i"] == 3


async def test_unreachable_after_retries_then_fail_fast_and_recover():
    up = {"v": False}

    def h(req):
        if not up["v"]:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json={"status": "ok"} if req.url.path == "/health" else OK_BODY)

    pi = Pi(h)
    changes = []
    async with make(pi, recovery_probe_interval_seconds=0.05) as c:
        c.on_state_change(lambda o, n: changes.append((o, n)))
        r = await c.send({"device": "led_1", "action": "on"})
        assert r.error_code == PI_UNREACHABLE and c.link_state == LinkState.PI_UNREACHABLE
        assert len(pi.requests) == 3                      # 3 attempts

        calls = len(pi.requests)
        r = await c.send({"device": "led_1", "action": "on"})
        assert r.error_code == PI_UNREACHABLE and len(pi.requests) == calls  # fail fast, no traffic

        up["v"] = True
        await asyncio.sleep(0.06)
        r = await c.send({"device": "led_1", "action": "on"})
        assert r.ok and c.link_state == LinkState.CONNECTED
    assert changes == [(LinkState.UNKNOWN, LinkState.PI_UNREACHABLE),
                       (LinkState.PI_UNREACHABLE, LinkState.CONNECTED)]


async def test_read_timeout_not_retried_and_flagged():
    def h(req):
        raise httpx.ReadTimeout("slow")

    pi = Pi(h)
    async with make(pi) as c:
        r = await c.send({"device": "led_1", "action": "toggle"})
    assert r.error_code == PI_UNREACHABLE and r.maybe_executed and len(pi.requests) == 1


@pytest.mark.parametrize("status,body,code,state", [
    (400, {"detail": {"accepted": False, "reason": "nope"}}, PI_REJECTED, LinkState.CONNECTED),
    (503, {"detail": "Hardware fault: gpio busy"}, PI_FAULT, LinkState.PI_FAULT),
    (401, {"detail": "bad token"}, AUTH_FAILED, LinkState.CONNECTED),
])
async def test_pi_error_responses(status, body, code, state):
    async with make(Pi(lambda r: httpx.Response(status, json=body))) as c:
        r = await c.send({"device": "led_1", "action": "on"})
    assert not r.ok and r.error_code == code and c.link_state == state


async def test_token_header_sent():
    pi = Pi()
    async with make(pi, api_token="s3cret") as c:
        await c.send({"device": "led_1", "action": "on"})
    assert pi.requests[0].headers["x-api-token"] == "s3cret"


async def test_safe_off_and_state():
    pi = Pi()
    async with make(pi) as c:
        assert (await c.safe_off()).ok and (await c.get_state()).ok
    assert [r.url.path for r in pi.requests] == ["/safe-off", "/state"]


async def test_listener_exception_does_not_break_client():
    async with make(Pi()) as c:
        c.on_state_change(lambda o, n: 1 / 0)
        assert (await c.send({"device": "led_1", "action": "on"})).ok


# ---------------- config ----------------
def test_load_client_requires_real_host(tmp_path, monkeypatch):
    monkeypatch.delenv("PI_HOST", raising=False)
    cfg = tmp_path / "s.yaml"
    cfg.write_text("pi_connection:\n  host: '192.168.1.XXX'\n")
    with pytest.raises(ValueError, match="not configured"):
        load_client(cfg)
    monkeypatch.setenv("PI_HOST", "10.0.0.5")
    monkeypatch.setenv("PI_API_TOKEN", "t")
    c = load_client(cfg)
    assert c.base_url == "http://10.0.0.5:8420"
`],
  ["docs/PART25.md", String.raw`# Part 25 - Timed actions (siren / blink / on for N seconds)

## The bug
"Turn on the siren for 3 seconds" ran 10 s, and "blink all LEDs for 10 seconds" ran 60 s.
Nothing in the pipeline carried a duration: the interpreter ignored "for 3 seconds", the action was just
${"`"}{device, action}${"`"}, and the Pi fell back to its safety limits (buzzer 10 s, blink 60 s).

## The fix
${"`"}duration_seconds${"`"} is now an optional field all the way through:

| Layer | Change |
|-------|--------|
| ${"`"}pc/app/interpreter/parser.py${"`"} | Understands "for 3 seconds", "three seconds", "10-second", "half a minute", "1 minute", "5 segundo". Each action in a sentence gets its OWN time. "in 3 seconds" / "after 3 seconds" are delays and are ignored. |
| ${"`"}pc/app/validator/actions.py${"`"} | ${"`"}HardwareAction.duration_seconds${"`"} (0.5 - 60 s). Only allowed on: on, blink, all_on, blink_all, beep, repeated_beep, siren. |
| ${"`"}pc/app/interpreter/runner.py${"`"}, ${"`"}hardware_client/client.py${"`"} | Send it to the Pi. If the Pi shortened it, Cole says so ("My safety limit is 10 seconds"). |
| ${"`"}pi/app/controller.py${"`"}, ${"`"}main.py${"`"} | Honours it exactly, never beyond the safety limits. Reply now includes ${"`"}duration_seconds${"`"} and ${"`"}clamped${"`"}. |
| ${"`"}pc/app/commands/store.py${"`"} | Learned commands keep their duration ("when I say party mode, blink all lights for 10 seconds"). Old rows still load. |

Also fixed: the blink loop could sleep one whole interval past its deadline.

## Behaviour
- ${"`"}beep for 3 seconds${"`"} / ${"`"}turn on the buzzer for 3 seconds${"`"} = one steady tone for 3 s. ${"`"}keep beeping for 4 seconds${"`"} = repeated beeps for 4 s.
- ${"`"}turn on the red light for 5 seconds${"`"} = on, then off by itself. A newer command for that light cancels the timer.
- No duration = exactly as before (siren/blink still stop at the safety limits in ${"`"}pi/config/hardware.yaml${"`"}).
- Asking for more than 60 s is capped at 60 and Cole says so. The buzzer limit on the Pi (10 s by default) still applies:
  raise ${"`"}buzzer.max_duration_seconds${"`"} in ${"`"}pi/config/hardware.yaml${"`"} if you want longer sirens.

## Deploy
Copy BOTH ${"`"}pi/${"`"} and ${"`"}pc/${"`"}, then restart the Pi service. A new PC talking to an old Pi gets
"The hardware controller refused that action" for timed commands (the old Pi rejects the extra field);
it never runs them too long.
Do not re-run ${"`"}patch_02_pi_fastapi.mjs${"`"} or ${"`"}patch_03_*${"`"}: they would overwrite these files.
`],
];

for (const [rel, content] of FILES) write(rel, content);

// Progress log: add the Part 25 row after the Part 24 row (only if it is not there yet).
{
  const rel = "docs/PROGRESS.md";
  const file = p(rel);
  if (fs.existsSync(file)) {
    const cur = readText(file);
    const row = '| 25   | Timed actions: "siren for 3 seconds" / "blink all for 10 seconds" now run exactly that long (Pi + PC) | Applied (docs/PART25.md; copy BOTH pi/ and pc/ and restart the Pi service) |';
    const after = cur.match(/^\| 24 .*$/m);
    if (/^\| 25 /m.test(cur)) log("same", rel);
    else if (!after) log("WARN", rel + ": Part 24 row not found, add the Part 25 row by hand");
    else {
      log("update", rel);
      if (!DRY) {
        const eol = eolOf(cur);
        const line = after[0].replace(/\r$/, "");
        fs.writeFileSync(file, cur.replace(line, () => line + eol + row));
      }
    }
  }
}

// A quick sanity check that the important pieces really are in place.
if (!DRY) {
  const must = [
    ["pi/app/controller.py", "execute_ex"],
    ["pi/app/main.py", "duration_seconds"],
    ["pc/app/validator/actions.py", "duration_seconds"],
    ["pc/app/interpreter/parser.py", "_mark_durations"],
    ["pc/app/interpreter/runner.py", "safety limit"],
    ["pc/app/hardware_client/client.py", "exclude_none"],
  ];
  const bad = must.filter(([rel, text]) => !readText(p(rel)).includes(text));
  if (bad.length) { console.error("\nWARN: patch looks incomplete: " + bad.map((b) => b[0]).join(", ")); process.exit(1); }
}

console.log(`
Done. Next:
  1. Copy pi/app/controller.py and pi/app/main.py to the Pi, then on the Pi:  sudo systemctl restart heycole-hardware
  2. On the PC restart the voice loop:  python -m app.interpreter listen
  3. Try:  python -m app.hardware_client send buzzer siren 3     (should stop after 3 seconds)
`);
