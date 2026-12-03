"""FastAPI skeleton for the dashboard (Part 11B).

Endpoints (more arrive in 11D-11E):
    GET  /api/health   no login needed: {"ok": true}
    POST /api/login    {"password": "..."} -> {"token": "...", "expires_in": seconds}
    GET  /api/me       needs  Authorization: Bearer <token>
    GET  /api/status, /api/commands, /api/verification, /api/activity   read-only, see routes_read.py (11C)
    POST/PUT/PATCH/DELETE /api/commands...   add, edit, enable/disable, delete, reset (11E, routes_write.py)
    GET/POST /api/hardware...                test actions through the PC's validator and Pi client (11E)
    GET/PUT/POST /api/settings, /api/tts, GET /api/diagnostics   speaking voice, wake-word info, Pi check (11F, routes_settings.py)
    GET/POST /api/security..., POST /api/login/recover   admin password, recovery code, unlock (Part 7, routes_security.py)
    GET/POST /api/voice...                   enrol / re-enrol the owner voice, recognition test, as background jobs (11G, routes_voice.py)
    GET  /api/lock, POST /api/lock/unlock    the lock screen (no login); everything else answers 423 while locked (Part 21)
    GET/POST /api/ptt                        the Hold-to-talk button: is the voice loop ready, button down / up (Part 18)
    WS   /api/ws       live events; send {"type":"auth","token":...} first (11D, see live.py)
    GET  /, /assets/...  the built dashboard page; any other non-API path gives the page too (12A, static.py)
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

from ..activity import ActivityLog, EventBus
from ..credentials import CredentialStore
from .auth import AuthError, LoginLimiter, TokenSigner, verify_password
from .live import register_live_routes
from .routes_lock import register_lock_routes
from .routes_ptt import register_ptt_routes
from .routes_read import register_read_routes
from .routes_security import register_security_routes
from .routes_settings import register_settings_routes
from .routes_voice import register_voice_routes
from .routes_write import register_write_routes
from .static import register_static
from .settings import DashboardSettings, load_settings


class LoginBody(BaseModel):
    password: str = Field(max_length=200)


def create_app(settings: Optional[DashboardSettings] = None, bus: Optional[EventBus] = None,
               activity: Optional[ActivityLog] = None, limiter: Optional[LoginLimiter] = None,
               commands_path=None, verification_config=None, interpreter_config=None,
               hardware=None, hardware_loader=None, hardware_limiter=None,
               settings_options: Optional[dict] = None, voice_options: Optional[dict] = None,
               frontend_dist=None, credentials=None, ptt_signal=None) -> FastAPI:
    settings = settings or load_settings()
    creds = credentials if isinstance(credentials, CredentialStore) else CredentialStore(credentials)   # Part 7: credentials.db
    holder = {}

    @asynccontextmanager
    async def lifespan(_app):
        yield
        jobs = getattr(_app.state, "voice_jobs", None)    # stop a running voice job (and release the microphone)
        if jobs is not None:
            try:
                jobs.shutdown()
            except Exception:
                pass
        client = holder.get("client")                # close the Pi connection when the server stops
        if client is not None:
            try:
                await client.aclose()
            except Exception:
                pass

    app = FastAPI(title="Hey Cole dashboard", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    signer = TokenSigner(settings.secret, settings.token_ttl_s)
    limiter = limiter or LoginLimiter()
    app.state.settings, app.state.bus, app.state.activity = settings, bus, activity

    def require_auth(authorization: Optional[str] = Header(default=None)) -> dict:
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(401, "login required", headers={"WWW-Authenticate": "Bearer"})
        try:
            return signer.verify(token.strip())
        except AuthError:
            raise HTTPException(401, "login required", headers={"WWW-Authenticate": "Bearer"})

    app.state.require_auth = require_auth       # 11C+ routers reuse this
    app.state.signer = signer                   # the live WebSocket checks its first message with this

    @app.middleware("http")
    async def no_cache(request: Request, call_next):
        resp = await call_next(request)
        if request.url.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"      # live data and tokens must never be cached
        return resp

    def password_ok(password: str) -> bool:
        """A password saved in credentials.db wins; until one is saved, the start-up password (env or generated) is used."""
        try:
            if creds.has_password():
                return creds.check_password(password)
        except Exception:
            pass
        return verify_password(password, settings.password_hash)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.post("/api/login")
    def login(body: LoginBody, request: Request):
        who = request.client.host if request.client else "unknown"
        if limiter.blocked(who):
            raise HTTPException(429, "too many attempts, wait a minute")
        if not password_ok(body.password):
            limiter.record_failure(who)
            raise HTTPException(401, "wrong password")
        limiter.reset(who)
        return {"token": signer.issue("owner"), "expires_in": settings.token_ttl_s}

    @app.get("/api/me")
    def me(user: dict = Depends(require_auth)):
        return {"ok": True, "user": user.get("sub")}

    register_read_routes(app, require_auth, commands_path, verification_config)
    holder = register_write_routes(app, require_auth, commands_path, interpreter_config,
                                   hardware, hardware_loader, hardware_limiter)
    register_settings_routes(app, require_auth, commands_path=commands_path,
                             verification_config=verification_config, **(settings_options or {}))
    register_voice_routes(app, require_auth, verification_config=verification_config, **(voice_options or {}))
    register_security_routes(app, require_auth, creds, password_ok, limiter, signer, settings.token_ttl_s)
    register_ptt_routes(app, require_auth, ptt_signal)       # Part 18: hold-to-talk button
    register_lock_routes(app, creds, password_ok, limiter)   # Part 21: lock screen + the gate
    register_live_routes(app)
    register_static(app, frontend_dist)       # last: the catch-all page route must never shadow an /api route
    return app
