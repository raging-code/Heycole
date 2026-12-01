"""Dashboard endpoints for settings and diagnostics (Part 11F). Every route needs the login token.

    GET  /api/settings          speaking-voice settings (in effect + yaml defaults + what was customised) and
                                read-only wake-word information
    PUT  /api/settings/tts      {"voice": "zira", "rate": 2, "volume": 90, "enabled": true}   any of the four;
                                null puts that one back to the yaml default
    POST /api/settings/reset    {"confirm": "reset settings"}    forgets every saved setting (system.db only)
    GET  /api/tts/voices        the voices installed in Windows, for a picker
    POST /api/tts/test          {"text": "...", "voice": "...", "rate": 0, "volume": 100}   speak once on the PC.
                                Voice/rate/volume are optional and are only tried, never saved
    GET  /api/diagnostics       Pi link check with timing, which databases and models exist, PC details

Nothing here changes commands, the voice profile, the wake word or credentials, and nothing returns a file path.
"""
# NOTE: no `from __future__ import annotations` (FastAPI must read the type hints at runtime; see live.py).
import platform
import sqlite3
import sys
import threading
import time
from dataclasses import replace
from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from ..commands.store import default_db_path as commands_db_path
from ..system_settings import SPECS, SettingsError, SettingsStore, default_db_path as system_db_path
from ..system_settings.service import APPLIES, file_info, tts_view, wakeword_view
from ..tts import Speaker, load_tts_config
from ..tts.voices import list_voices
from ..verification.config import load_verification_config
from ..verification.embedder import model_present
from .audit import record

RESET_PHRASE = "reset settings"
TEST_TEXT = "This is Cole. Can you hear me?"


class TtsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    voice: Optional[str] = Field(default=None, max_length=80)
    rate: Optional[StrictInt] = None
    volume: Optional[StrictInt] = None
    enabled: Optional[StrictBool] = None


class TtsTest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: Optional[str] = Field(default=None, max_length=120)
    voice: Optional[str] = Field(default=None, max_length=80)
    rate: Optional[StrictInt] = None
    volume: Optional[StrictInt] = None


class SettingsReset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: str = Field(max_length=40)


def register_settings_routes(app: FastAPI, require_auth, system_db=None, tts_config_path=None,
                             wakeword_config=None, verification_config=None, commands_path=None,
                             voice_lister: Optional[Callable[[], Any]] = None,
                             speaker_factory: Optional[Callable[[Any], Any]] = None) -> None:
    router = APIRouter(prefix="/api", dependencies=[Depends(require_auth)])
    say_lock = threading.Lock()
    voices_cache: Dict[str, Any] = {"names": None}
    lister = voice_lister or list_voices
    make_speaker = speaker_factory or (lambda cfg: Speaker(cfg))

    def audit(type: str, **data: Any) -> None:
        record(app.state.get_activity, type, **data)

    def open_store() -> SettingsStore:
        try:
            return SettingsStore(system_db)
        except Exception:
            raise HTTPException(503, "the settings database could not be opened")

    def tts_state() -> Dict[str, Any]:
        try:
            return tts_view(tts_config_path, system_db)
        except Exception as exc:                    # a bad system.yaml must not turn into a crash
            raise HTTPException(503, f"speech settings could not be read: {str(exc)[:150]}")

    # ------------------------------------------------------------------ settings
    @router.get("/settings")
    def get_settings():
        return {"tts": tts_state(), "wakeword": wakeword_view(wakeword_config), "applies": APPLIES}

    @router.put("/settings/tts")
    def put_tts(body: TtsUpdate):
        changes = {f"tts.{name}": getattr(body, name) for name in body.model_fields_set}
        if not changes:
            raise HTTPException(400, "send at least one of: voice, rate, volume, enabled")
        store = open_store()
        try:
            store.set_many(changes)
        except SettingsError as exc:
            raise HTTPException(400, str(exc))
        except sqlite3.Error:
            raise HTTPException(503, "the settings could not be saved")
        finally:
            store.close()
        audit("settings", change="tts", keys=sorted(k[4:] for k in changes))
        return {"tts": tts_state(), "applies": APPLIES}

    @router.post("/settings/reset")
    def reset_settings(body: SettingsReset):
        if body.confirm.strip().lower() != RESET_PHRASE:
            raise HTTPException(400, f"to forget every saved setting, send confirm: \"{RESET_PHRASE}\"")
        store = open_store()
        try:
            n = store.reset()
        except sqlite3.Error:
            raise HTTPException(503, "the settings could not be reset")
        finally:
            store.close()
        audit("settings", change="reset", count=n)
        return {"reset": n, "tts": tts_state(), "applies": APPLIES}

    # ------------------------------------------------------------------ speaking voice
    @router.get("/tts/voices")
    def voices():
        names = voices_cache["names"]
        if names is None:
            try:
                names = [str(n)[:80] for n in list(lister())][:50]
            except Exception:
                names = []
            if names:
                voices_cache["names"] = names          # a failed lookup is not remembered: try again next time
        return {"voices": names, "supported": sys.platform.startswith("win")}

    @router.post("/tts/test")
    def tts_test(body: TtsTest):
        text = (body.text or "").strip() or TEST_TEXT
        try:
            cfg = load_tts_config(tts_config_path, overrides=_saved(system_db))
        except Exception as exc:
            raise HTTPException(503, f"speech settings could not be read: {str(exc)[:150]}")
        trial = {f"tts.{n}": getattr(body, n) for n in ("voice", "rate", "volume")
                 if n in body.model_fields_set and getattr(body, n) is not None}
        try:
            cfg = replace(cfg, **{k[4:]: SPECS[k](v) for k, v in trial.items()})
        except SettingsError as exc:
            raise HTTPException(400, str(exc))
        cfg = replace(cfg, enabled=True)               # a test should be heard even if speech is switched off
        if not say_lock.acquire(blocking=False):
            raise HTTPException(409, "Cole is already speaking, wait a moment")
        try:
            speaker = make_speaker(cfg)
            speaker.say(text)
            backend = getattr(speaker, "_backend", None)
        except Exception:
            raise HTTPException(500, "the speech test failed")
        finally:
            say_lock.release()
        return {"ok": True, "spoke": backend in ("pywin32", "powershell"), "backend": backend, "text": text}

    # ------------------------------------------------------------------ diagnostics
    def verification_cfg():
        if verification_config is not None:
            return verification_config
        try:
            return load_verification_config()
        except Exception:
            return None

    @router.get("/diagnostics")
    async def diagnostics():
        pi: Dict[str, Any] = {"configured": False, "healthy": False, "link_state": None, "latency_ms": None,
                              "error": "the Pi connection is not available"}
        getter = getattr(app.state, "pi_client", None)
        if getter is not None:
            client, why = getter()
            if client is None:
                pi["error"] = why or "the Pi is not set up in system.yaml"
            else:
                t0 = time.perf_counter()
                healthy = await client.health()
                took = round((time.perf_counter() - t0) * 1000, 1)
                pi = {"configured": True, "healthy": bool(healthy), "link_state": client.link_state.value,
                      "latency_ms": took if healthy else None, "error": None}
        vcfg = verification_cfg()
        voice_auth = file_info(vcfg.resolve(vcfg.voice_auth_db) if vcfg else None)
        speaker_model: Optional[bool] = None
        if vcfg:
            try:
                speaker_model = bool(model_present(vcfg.resolve(vcfg.model_dir)))
            except Exception:
                speaker_model = None
        try:
            activity_path = app.state.get_activity().path
        except Exception:
            activity_path = None
        return {
            "time": time.time(),
            "pc": {"python": platform.python_version(), "os": platform.system()},
            "pi": pi,
            "databases": {
                "commands": file_info(commands_db_path(commands_path)),
                "activity": file_info(activity_path),
                "voice_auth": voice_auth,
                "system": file_info(system_db_path(system_db)),
            },
            "models": {"speaker_model_downloaded": speaker_model, "wakeword": wakeword_view(wakeword_config)},
        }

    app.include_router(router)


def _saved(system_db) -> Dict[str, Any]:
    from ..system_settings import read_overrides
    return read_overrides(system_db)
