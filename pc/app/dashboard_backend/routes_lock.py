"""The lock screen's server side (Part 21).

    GET  /api/lock          no login:  {"locked": bool, "since": seconds or null}
    POST /api/lock/unlock   no login:  {"password": "..."}  -> unlocks Cole (same wrong-password limit as the login)

While locked, every other /api request is refused with HTTP 423, except the few listed in OPEN below, so nothing behind the
lock screen can be read, changed or triggered. (The live WebSocket still connects, but the lock screen does not show it.)
"""
# NOTE: no `from __future__ import annotations` (FastAPI must read the type hints at runtime).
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
