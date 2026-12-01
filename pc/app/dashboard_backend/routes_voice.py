"""Dashboard endpoints for the owner's voice (Part 11G). Every route needs the login token.

    GET  /api/voice              voice-check state (enrolled? how many samples? the speaker model?) plus the current job
    POST /api/voice/enroll       {"confirm": "re-enroll"}   start recording the enrollment sentences. The confirm is only
                                 needed when a voice is already enrolled (it will be replaced when the new one is saved)
    POST /api/voice/test         {"attempts": 5}            start the recognition test: say things, see score + band
    GET  /api/voice/job          progress of the current or most recent job (poll this about once a second)
    POST /api/voice/job/cancel   stop the running job; nothing is changed
    POST /api/voice/clear        {"confirm": "delete voice"}   delete the saved voiceprint

The jobs use the PC's microphone, one at a time, in the background (see app/voice_jobs). Enrolling touches voice_auth.db
only and replaces the old voiceprint in one step at the very end, so a stopped or failed run changes nothing.
Audio, voiceprints and file paths are never returned. Each job start/finish is written to the activity history (type
"voice"), so it shows live on open dashboards.

The voice loop (listen) reads the voiceprint when it starts: after a new enrolment, stop it and run it again.
Do not run a job while `listen` is running: both would listen to the same microphone.
"""
# NOTE: no `from __future__ import annotations` (FastAPI must read the type hints at runtime; see live.py).
import threading
from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from ..verification.config import VerificationConfig, load_verification_config
from ..verification.store import VoiceAuthStore
from ..voice_jobs import JobBusy, JobRefused, VoiceJobManager
from .audit import record
from .routes_read import _verification_view

REENROLL_PHRASE = "re-enroll"
CLEAR_PHRASE = "delete voice"
RESTART_NOTE = "Restart the voice loop (listen) so it uses the new voice."


class EnrollStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: Optional[str] = Field(default=None, max_length=40)


class VoiceTestStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    attempts: StrictInt = Field(default=5, ge=1, le=10)


class ClearBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: str = Field(max_length=40)


def _finish_event(job: Dict[str, Any]) -> Dict[str, Any]:
    """The small, safe summary of a finished job that goes into the activity history (no scores, no audio)."""
    data: Dict[str, Any] = {"change": job.get("kind"), "status": job.get("status")}
    rep = job.get("report") or {}
    if job.get("kind") == "enroll":
        data["saved"] = bool(job.get("saved"))
    elif rep:
        data["attempts"], data["accepted"] = rep.get("attempts"), rep.get("accepted")
    return data


def register_voice_routes(app: FastAPI, require_auth, verification_config: Optional[VerificationConfig] = None,
                          pipeline_factory: Optional[Callable[[Optional[int]], Any]] = None,
                          embedder_factory: Optional[Callable[[Any], Any]] = None) -> None:
    router = APIRouter(prefix="/api", dependencies=[Depends(require_auth)])
    lock = threading.Lock()
    holder: Dict[str, Any] = {}

    def audit(**data: Any) -> None:
        record(app.state.get_activity, "voice", **data)

    def config():
        if verification_config is not None:
            return verification_config, None
        try:
            return load_verification_config(), None
        except Exception as exc:                  # a bad system.yaml must not crash the dashboard
            return None, str(exc)[:200]

    def manager() -> VoiceJobManager:
        with lock:
            if "mgr" not in holder:
                cfg, err = config()
                if cfg is None:
                    raise HTTPException(503, f"voice settings could not be read: {err}")
                holder["mgr"] = VoiceJobManager(
                    cfg, pipeline_factory=pipeline_factory, embedder_factory=embedder_factory,
                    on_finish=lambda job: audit(**_finish_event(job)))
                app.state.voice_jobs = holder["mgr"]       # the server stops a running job when it shuts down
            return holder["mgr"]

    def start(kind: str, launch: Callable[[VoiceJobManager], Dict[str, Any]]) -> Dict[str, Any]:
        mgr = manager()
        try:
            job = launch(mgr)
        except JobBusy:
            raise HTTPException(409, "a voice job is already running; wait for it or cancel it")
        except JobRefused as exc:
            raise HTTPException(409, str(exc))
        audit(change=kind, status="started")
        return {"job": job}

    @router.get("/voice")
    def voice_state():
        cfg, err = config()
        view = _verification_view(cfg, err)
        job = {"status": "idle"}
        if cfg is not None:
            job = manager().snapshot()
        return {"voice": view, "job": job, "note": RESTART_NOTE}

    @router.post("/voice/enroll")
    def enroll(body: EnrollStart):
        mgr = manager()
        try:
            already = mgr.store.is_enrolled()
        except Exception:
            already = True                              # a damaged voiceprint is replaced only on purpose too
        if already and (body.confirm or "").strip().lower() != REENROLL_PHRASE:
            raise HTTPException(400, f"a voice is already enrolled; to replace it send confirm: \"{REENROLL_PHRASE}\"")
        return start("enroll", lambda m: m.start_enroll())

    @router.post("/voice/test")
    def test(body: VoiceTestStart):
        return start("test", lambda m: m.start_test(body.attempts))

    @router.get("/voice/job")
    def job_state():
        return {"job": manager().snapshot()}

    @router.post("/voice/job/cancel")
    def cancel():
        stopped = manager().cancel()
        if stopped:
            audit(change="job", status="cancel_requested")
        return {"cancelled": stopped, "job": manager().snapshot()}

    @router.post("/voice/clear")
    def clear(body: ClearBody):
        if body.confirm.strip().lower() != CLEAR_PHRASE:
            raise HTTPException(400, f"to delete the saved voiceprint, send confirm: \"{CLEAR_PHRASE}\"")
        mgr = manager()
        if mgr.running():
            raise HTTPException(409, "a voice job is running; cancel it first")
        try:
            store: VoiceAuthStore = mgr.store
            store.clear()                                # voice_auth.db only
        except Exception:
            raise HTTPException(503, "the voiceprint could not be deleted")
        audit(change="clear", status="done")
        return {"cleared": True, "voice": _verification_view(mgr.cfg, None), "note": RESTART_NOTE}

    app.include_router(router)
