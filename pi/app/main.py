"""Hey Cole Pi hardware service (Part 2).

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
