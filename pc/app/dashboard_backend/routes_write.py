"""Dashboard endpoints that CHANGE things (Part 11E). Every route needs the login token.

Learned commands (commands.db only; nothing else is touched):
    POST   /api/commands               add     {"phrase": "party mode", "actions": [{"device": "all_leds", "action": "blink_all"}]}
    PUT    /api/commands/{phrase}      edit    {"actions": [...]}      (the enabled/disabled state is kept)
    PATCH  /api/commands/{phrase}      switch  {"enabled": false}      (a disabled command is kept but never run)
    DELETE /api/commands/{phrase}      delete
    POST   /api/commands/reset         reset   {"confirm": "reset commands"}   deletes ALL learned commands

Hardware (the dashboard never talks to the Pi itself: these go through the PC's validator and Pi client):
    GET    /api/hardware               link state, the Pi's LED/buzzer state, and the allowed actions
    POST   /api/hardware/action        {"device": "led_1", "action": "on"}     one test action
    POST   /api/hardware/safe-off      everything off now (never rate limited)

Every change is also written to the activity history (source "dashboard"), so it shows up live.
"""
# NOTE: no `from __future__ import annotations` (FastAPI must read the type hints at runtime; see live.py).
import threading
import time
from collections import deque
from typing import Any, Callable, Deque, Dict, List, Optional

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ..commands import CommandStore, phrase_problem
from ..commands.store import CommandStoreError
from ..hardware_client import load_client
from ..interpreter.config import InterpreterConfig, load_interpreter_config
from ..interpreter.parser import normalise
from ..validator import ALLOWLIST, ActionValidationError, validate_action
from .audit import record
from .routes_read import _command_item

RESET_PHRASE = "reset commands"
MAX_PHRASE_CHARS = 40           # the voice rules count words only; the dashboard also caps the length
MAX_HARDWARE_CALLS = 20          # hardware test actions allowed ...
HARDWARE_WINDOW_S = 10.0         # ... in this many seconds (stops a stuck button from hammering the Pi)


class ActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device: str = Field(max_length=24)
    action: str = Field(max_length=24)


class CommandCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phrase: str = Field(min_length=1, max_length=80)
    actions: List[ActionIn] = Field(min_length=1, max_length=20)


class CommandEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actions: List[ActionIn] = Field(min_length=1, max_length=20)


class CommandSwitch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


class ResetBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: str = Field(max_length=40)


class HardwareLimiter:
    """At most `limit` calls per `window` seconds."""

    def __init__(self, limit: int = MAX_HARDWARE_CALLS, window: float = HARDWARE_WINDOW_S,
                 clock: Callable[[], float] = time.monotonic):
        self.limit, self.window, self.clock = limit, window, clock
        self._calls: Deque[float] = deque()
        self._lock = threading.Lock()

    def allow(self) -> bool:
        now = self.clock()
        with self._lock:
            while self._calls and now - self._calls[0] >= self.window:
                self._calls.popleft()
            if len(self._calls) >= self.limit:
                return False
            self._calls.append(now)
            return True


def _hw_result(res) -> Dict[str, Any]:
    return {"ok": res.ok, "error_code": res.error_code, "message": res.message, "summary": res.spoken_summary(),
            "link_state": res.link_state.value, "pi_state": res.pi_state, "maybe_executed": res.maybe_executed}


def register_write_routes(app: FastAPI, require_auth, commands_path=None,
                          interpreter_config: Optional[InterpreterConfig] = None,
                          hardware=None, hardware_loader: Optional[Callable[[], Any]] = None,
                          limiter: Optional[HardwareLimiter] = None) -> Dict[str, Any]:
    """Adds the routes. Returns the holder of the Pi client so the app can close it on shutdown."""
    router = APIRouter(prefix="/api", dependencies=[Depends(require_auth)])
    limiter = limiter or HardwareLimiter()
    holder: Dict[str, Any] = {"client": hardware}
    loader = hardware_loader or load_client

    def audit(type: str, **data: Any) -> None:
        record(app.state.get_activity, type, **data)

    def interp() -> InterpreterConfig:
        if interpreter_config is not None:
            return interpreter_config
        try:
            return load_interpreter_config()
        except Exception as exc:                    # a bad system.yaml must not turn into a crash
            raise HTTPException(503, f"interpreter settings could not be read: {str(exc)[:150]}")

    def checked_actions(items: List[ActionIn], cfg: InterpreterConfig):
        if len(items) > cfg.max_actions:
            raise HTTPException(400, f"a command can have at most {cfg.max_actions} actions")
        out = []
        for a in items:
            try:
                out.append(validate_action({"device": a.device, "action": a.action}))
            except ActionValidationError as exc:
                raise HTTPException(400, f"{a.device} / {a.action}: {exc}")
        return out

    def key_of(phrase: str) -> str:
        key = normalise(phrase)
        if not key:
            raise HTTPException(400, "that name is empty")
        return key

    # ------------------------------------------------------------------ learned commands
    @router.post("/commands", status_code=201)
    def add_command(body: CommandCreate):
        cfg = interp()
        problem = phrase_problem(body.phrase, cfg)     # too short/long, or already a built-in command
        if problem:
            raise HTTPException(400, problem)
        acts = checked_actions(body.actions, cfg)
        key = key_of(body.phrase)
        if len(key) > MAX_PHRASE_CHARS:
            raise HTTPException(400, f"That name is too long. Please use at most {MAX_PHRASE_CHARS} characters.")
        store = CommandStore(commands_path)
        try:
            if store.get(key, include_disabled=True) is not None:
                raise HTTPException(409, f"'{key}' already exists. Edit it instead.")
            try:
                store.save(key, key, acts)
            except CommandStoreError as exc:
                raise HTTPException(409, str(exc))
            item = _command_item(store.get(key, include_disabled=True))
        finally:
            store.close()
        audit("learned", change="added", phrase=key, actions=item["actions"])
        return item

    @router.put("/commands/{phrase}")
    def edit_command(body: CommandEdit, phrase: str = Path(max_length=80)):
        cfg = interp()
        key = key_of(phrase)
        acts = checked_actions(body.actions, cfg)
        store = CommandStore(commands_path)
        try:
            current = store.get(key, include_disabled=True)
            if current is None:
                raise HTTPException(404, f"no command called '{key}'")
            store.save(key, current.display, acts, enabled=current.enabled)
            item = _command_item(store.get(key, include_disabled=True))
        finally:
            store.close()
        audit("learned", change="edited", phrase=key, actions=item["actions"])
        return item

    @router.patch("/commands/{phrase}")
    def switch_command(body: CommandSwitch, phrase: str = Path(max_length=80)):
        key = key_of(phrase)
        store = CommandStore(commands_path)
        try:
            if store.get(key, include_disabled=True) is None:
                raise HTTPException(404, f"no command called '{key}'")
            store.set_enabled(key, body.enabled)
            item = _command_item(store.get(key, include_disabled=True))
        finally:
            store.close()
        audit("learned", change="enabled" if body.enabled else "disabled", phrase=key)
        return item

    @router.delete("/commands/{phrase}")
    def delete_command(phrase: str = Path(max_length=80)):
        key = key_of(phrase)
        store = CommandStore(commands_path)
        try:
            if not store.forget(key):
                raise HTTPException(404, f"no command called '{key}'")
        finally:
            store.close()
        audit("learned", change="deleted", phrase=key)
        return {"deleted": key}

    @router.post("/commands/reset")
    def reset_commands(body: ResetBody):
        if body.confirm.strip().lower() != RESET_PHRASE:
            raise HTTPException(400, f"to delete every learned command, send confirm: \"{RESET_PHRASE}\"")
        store = CommandStore(commands_path)
        try:
            n = store.reset()
        finally:
            store.close()
        audit("learned", change="reset", count=n)
        return {"deleted": n}

    # ------------------------------------------------------------------ hardware
    def client_or_none():
        """The Pi client, built on first use. (None, reason) if the Pi is not set up in system.yaml / PI_HOST."""
        if holder["client"] is not None:
            return holder["client"], None
        try:
            holder["client"] = loader()
        except Exception as exc:
            return None, str(exc)[:200]
        return holder["client"], None

    app.state.pi_client = client_or_none            # the diagnostics route (11F) reuses the same Pi client

    def client_or_503():
        client, why = client_or_none()
        if client is None:
            raise HTTPException(503, f"hardware is not set up: {why}")
        return client

    allowed = {d: sorted(a) for d, a in ALLOWLIST.items()}

    @router.get("/hardware")
    async def hardware_state():
        client, why = client_or_none()
        if client is None:
            return {"configured": False, "ok": False, "message": why, "allowed": allowed}
        res = await client.get_state()
        return {"configured": True, **_hw_result(res), "allowed": allowed}

    @router.post("/hardware/action")
    async def hardware_action(body: ActionIn):
        try:
            action = validate_action({"device": body.device, "action": body.action})
        except ActionValidationError as exc:
            raise HTTPException(400, f"{body.device} / {body.action}: {exc}")
        client = client_or_503()
        if not limiter.allow():
            raise HTTPException(429, "too many hardware actions, wait a few seconds")
        res = await client.send(action)
        text = f"Dashboard test: {action.device} {action.action}"
        if res.ok:
            audit("action", actions=[{"device": action.device, "action": action.action}], text=text)
        else:
            audit("error", message=f"{text} failed: {res.spoken_summary()}")
        return _hw_result(res)

    @router.post("/hardware/safe-off")
    async def hardware_safe_off():
        client = client_or_503()                    # deliberately NOT rate limited: this is the stop button
        res = await client.safe_off()
        if res.ok:
            audit("action", actions=[], text="Dashboard: everything off")
        else:
            audit("error", message=f"Dashboard: everything off failed: {res.spoken_summary()}")
        return _hw_result(res)

    app.include_router(router)
    return holder
