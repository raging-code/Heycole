"""Dashboard endpoint for the hold-to-talk button (Part 18). Needs the login token.

    GET  /api/ptt                  {"ready": true|false}   is the voice loop (listen) running and able to hear the button?
    POST /api/ptt  {"down": true}  the button is held (the page repeats this about every 0.4 s)
    POST /api/ptt  {"down": false} the button was let go

The page only sends the button state. The voice loop does the listening on the PC's own microphone, and an unreleased
button stops by itself about 1.5 s after the last "down" (closed tab, lost network). Nothing is written to the
activity history for a press: the voice loop reports the turn (wake, heard, action ...) as usual.
"""
# NOTE: no `from __future__ import annotations` (FastAPI must read the type hints at runtime; see live.py).
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel, ConfigDict, StrictBool

from ..ptt import PttSignal


class PttBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    down: StrictBool


def register_ptt_routes(app: FastAPI, require_auth, signal: Optional[PttSignal] = None) -> None:
    router = APIRouter(prefix="/api", dependencies=[Depends(require_auth)])
    sig = signal or PttSignal()

    @router.get("/ptt")
    def ptt_state() -> Dict[str, Any]:
        return {"ready": sig.listener_ready()}

    @router.post("/ptt")
    def ptt_set(body: PttBody) -> Dict[str, Any]:
        ok = sig.set_down(body.down)
        return {"ok": ok, "ready": sig.listener_ready()}

    app.include_router(router)
