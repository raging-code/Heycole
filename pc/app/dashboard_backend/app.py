"""FastAPI skeleton for the dashboard (Part 11B).

Endpoints (more arrive in 11C-11E):
    GET  /api/health   no login needed: {"ok": true}
    POST /api/login    {"password": "..."} -> {"token": "...", "expires_in": seconds}
    GET  /api/me       needs  Authorization: Bearer <token>
"""
from __future__ import annotations

from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

from ..activity import ActivityLog, EventBus
from .auth import AuthError, LoginLimiter, TokenSigner, verify_password
from .settings import DashboardSettings, load_settings


class LoginBody(BaseModel):
    password: str = Field(max_length=200)


def create_app(settings: Optional[DashboardSettings] = None, bus: Optional[EventBus] = None,
               activity: Optional[ActivityLog] = None, limiter: Optional[LoginLimiter] = None) -> FastAPI:
    settings = settings or load_settings()
    app = FastAPI(title="Hey Cole dashboard", docs_url=None, redoc_url=None, openapi_url=None)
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

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.post("/api/login")
    def login(body: LoginBody, request: Request):
        who = request.client.host if request.client else "unknown"
        if limiter.blocked(who):
            raise HTTPException(429, "too many attempts, wait a minute")
        if not verify_password(body.password, settings.password_hash):
            limiter.record_failure(who)
            raise HTTPException(401, "wrong password")
        limiter.reset(who)
        return {"token": signer.issue("owner"), "expires_in": settings.token_ttl_s}

    @app.get("/api/me")
    def me(user: dict = Depends(require_auth)):
        return {"ok": True, "user": user.get("sub")}

    return app
