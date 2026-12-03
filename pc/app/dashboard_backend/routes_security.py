"""Admin password, recovery code and unlock (Part 7).

    GET  /api/security                 what is saved: where the password comes from, whether a recovery code exists
    POST /api/security/password        {"current": "...", "new": "..."}   change the admin password
    POST /api/security/recovery-code   {"password": "..."}                make a new recovery code (shown ONCE)
    POST /api/security/unlock          {"password": "..."}                unlock Cole's voice loop after a lockout
    POST /api/login/recover            {"code": "...", "new_password": "..."}   NO login needed: sign in with the recovery code

The first four need the login token AND the admin password again, so a left-open browser cannot change them.
Wrong passwords count against the same limiter as the login (5 a minute per address). Only hashes are stored.
The code and the passwords are never written to the activity history or returned again; the history only says that a
password or code was changed.
"""
# NOTE: no `from __future__ import annotations` (FastAPI must read the type hints at runtime; see live.py).
from typing import Callable

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from ..credentials import MIN_PASSWORD, CredentialError, CredentialStore
from ..credentials.lock import LockState
from .audit import record

UNLOCK_NOTE = "Cole's voice loop (listen) unlocks within a second or two, if it is running."
CODE_NOTE = "Write this down now. It is shown only once. It works one time and replaces any older code."


class ChangePassword(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current: str = Field(max_length=200)
    new: str = Field(max_length=200)


class PasswordOnly(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(max_length=200)


class Recover(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(max_length=60)
    new_password: str = Field(max_length=200)


def register_security_routes(app: FastAPI, require_auth, store: CredentialStore, password_ok: Callable[[str], bool],
                             limiter, signer, token_ttl_s: int) -> None:
    router = APIRouter(prefix="/api", dependencies=[Depends(require_auth)])

    def audit(**data) -> None:
        record(app.state.get_activity, "settings", **data)

    def who(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    def check_current(request: Request, password: str) -> None:
        key = who(request)
        if limiter.blocked(key):
            raise HTTPException(429, "too many attempts, wait a minute")
        if not password_ok(password):
            limiter.record_failure(key)
            raise HTTPException(403, "that password is wrong")        # 403, not 401: the login itself is still fine
        limiter.reset(key)

    @router.get("/security")
    def security_state():
        saved = store.has_password()
        return {
            "password": {"source": "saved" if saved else "startup", "updated_at": store.password_updated_at() if saved else None},
            "recovery_code": {"set": store.has_recovery_code(), "created_at": store.recovery_code_created_at()},
            "min_password": MIN_PASSWORD,
        }

    @router.post("/security/password")
    def change_password(body: ChangePassword, request: Request):
        check_current(request, body.current)
        if body.new == body.current:
            raise HTTPException(400, "the new password is the same as the old one")
        try:
            store.set_password(body.new)
        except CredentialError as exc:
            raise HTTPException(400, str(exc))
        except Exception:
            raise HTTPException(503, "the password could not be saved")
        audit(change="password", keys=["password"])
        return {"changed": True, "note": "Saved. Browser windows that are already signed in stay signed in until they expire."}

    @router.post("/security/recovery-code")
    def make_recovery_code(body: PasswordOnly, request: Request):
        check_current(request, body.password)
        try:
            code = store.new_recovery_code()
        except Exception:
            raise HTTPException(503, "the recovery code could not be saved")
        audit(change="recovery_code", keys=["recovery_code"])
        return {"code": code, "created_at": store.recovery_code_created_at(), "note": CODE_NOTE}

    @router.post("/security/unlock")
    def unlock(body: PasswordOnly, request: Request):
        check_current(request, body.password)
        try:
            store.request_unlock()
        except Exception:
            raise HTTPException(503, "the unlock could not be saved")
        LockState.beside(store.path).set(False)               # Part 21: opens the lock screen
        audit(change="unlock", keys=["unlock"])
        return {"requested": True, "note": UNLOCK_NOTE}

    app.include_router(router)

    @app.post("/api/login/recover")
    def recover(body: Recover, request: Request):
        key = "recover:" + who(request)
        if limiter.blocked(key):
            raise HTTPException(429, "too many attempts, wait a minute")
        try:
            used = store.use_recovery_code(body.code, body.new_password)
        except CredentialError as exc:
            raise HTTPException(400, str(exc))                # nothing was used up
        except Exception:
            raise HTTPException(503, "the recovery code could not be checked")
        if not used:
            limiter.record_failure(key)
            raise HTTPException(401, "that recovery code is wrong")
        limiter.reset(key)
        try:
            store.request_unlock()                            # the recovery code also unlocks the voice loop
            LockState.beside(store.path).set(False)           # Part 21
        except Exception:
            pass
        audit(change="recovery_used", keys=["password", "recovery_code"])
        return {"token": signer.issue("owner"), "expires_in": token_ttl_s, "recovery_code_used": True}
