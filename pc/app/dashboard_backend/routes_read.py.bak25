"""Read-only dashboard endpoints (Part 11C). Every route needs a login token and only reads.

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
            "actions": [{"device": a.device, "action": a.action} for a in c.actions]}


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
