"""Async client that sends validated actions to the Pi (Part 3).

Behaviour (plan Sections 6.5 / 7.2 / 11):
  * Every action is validated on the PC first; invalid ones never touch the network.
  * Connection failures are retried (retry_attempts total tries, short backoff).
    Only connect-phase failures are retried: a read timeout means the Pi may
    have executed the action, and re-sending a 'toggle' would flip it back.
  * After the retries fail the link enters PI_UNREACHABLE: further hardware
    commands are rejected immediately (no waiting on timeouts) while the
    voice/AI side carries on. The client re-probes /health at most every
    recovery_probe_interval_seconds and returns to CONNECTED when the Pi answers.
  * Result objects never raise for link problems; callers check .ok / .error_code.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import httpx
import yaml

from ..validator import ActionValidationError, validate_action
from .state import LinkState

log = logging.getLogger("heycole.hardware_client")

PC_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PC_ROOT / "config" / "system.yaml"

# error_code values
VALIDATION_REJECTED = "VALIDATION_REJECTED"  # blocked on the PC, nothing sent
PI_UNREACHABLE = "PI_UNREACHABLE"            # cannot reach the Pi
PI_REJECTED = "PI_REJECTED"                  # Pi's own allowlist refused it
PI_FAULT = "PI_FAULT"                        # Pi reachable, GPIO fault
AUTH_FAILED = "AUTH_FAILED"                  # token missing/wrong
UNEXPECTED = "UNEXPECTED_RESPONSE"


@dataclass
class ActionResult:
    ok: bool
    error_code: Optional[str] = None
    message: str = ""
    pi_state: Optional[dict] = None
    link_state: LinkState = LinkState.UNKNOWN
    maybe_executed: bool = False  # True only for read timeouts (outcome unknown)
    duration_seconds: Optional[float] = None  # how long the Pi will really run a timed action
    clamped: bool = False                     # True when the Pi shortened the request to its safety limit

    def spoken_summary(self) -> str:
        """Short text the voice layer can speak/log."""
        if self.ok:
            return "Done."
        return {
            VALIDATION_REJECTED: "That isn't an action I'm allowed to perform.",
            PI_UNREACHABLE: "I can't reach the hardware controller right now.",
            PI_FAULT: "The hardware controller reports a fault.",
            PI_REJECTED: "The hardware controller refused that action.",
            AUTH_FAILED: "The hardware controller rejected my credentials.",
        }.get(self.error_code, "Something went wrong with the hardware.")


class HardwareClient:
    def __init__(
        self,
        host: str,
        port: int = 8420,
        timeout_seconds: float = 2.0,
        retry_attempts: int = 3,
        recovery_probe_interval_seconds: float = 5.0,
        api_token: str = "",
        backoff_seconds: float = 0.2,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        probe_timeout_seconds: Optional[float] = None,   # Part 20: /health may wait longer than a command
        probe_attempts: int = 1,                         # Part 20: tries per /health probe
        probe_failures_before_down: int = 1,             # Part 20: failed probes in a row before CONNECTED drops
    ):
        self.base_url = f"http://{host}:{port}"
        self._retries = max(1, int(retry_attempts))
        self._probe_interval = recovery_probe_interval_seconds
        self._backoff = backoff_seconds
        headers = {"X-API-Token": api_token} if api_token else {}
        self._http = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(timeout_seconds),
            headers=headers,
            transport=transport,
            limits=httpx.Limits(max_keepalive_connections=0),   # Part 20: never reuse a connection the Pi may have just closed
        )
        self._probe_kw = {"timeout": probe_timeout_seconds} if probe_timeout_seconds else {}
        self._probe_attempts = max(1, int(probe_attempts))
        self._down_after = max(1, int(probe_failures_before_down))
        self._probe_failures = 0
        self._state = LinkState.UNKNOWN
        self._last_probe = 0.0
        self._listeners: list[Callable[[LinkState, LinkState], Any]] = []
        self._monitor_task: Optional[asyncio.Task] = None

    # ---- state ----------------------------------------------------------
    @property
    def link_state(self) -> LinkState:
        return self._state

    def on_state_change(self, callback: Callable[[LinkState, LinkState], Any]) -> None:
        """callback(old, new) - used later by the dashboard / mini-bot."""
        self._listeners.append(callback)

    def _set_state(self, new: LinkState) -> None:
        old, self._state = self._state, new
        if new == LinkState.CONNECTED:
            self._probe_failures = 0
        if old != new:
            log.warning("Pi link: %s -> %s", old.value, new.value)
            for cb in self._listeners:
                try:
                    cb(old, new)
                except Exception:  # listener bugs must not break hardware control
                    log.exception("state listener failed")

    # ---- low-level request with retry ------------------------------------
    async def _request(self, method: str, path: str, **kw) -> httpx.Response:
        """Retries connect-phase failures only. Raises httpx errors if all fail."""
        last: Optional[Exception] = None
        for attempt in range(1, self._retries + 1):
            try:
                return await self._http.request(method, path, **kw)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                last = exc
                if attempt < self._retries:
                    await asyncio.sleep(self._backoff * attempt)
        assert last is not None
        raise last

    def _fail_unreachable(self, why: str, maybe_executed: bool = False) -> ActionResult:
        self._set_state(LinkState.PI_UNREACHABLE)
        self._last_probe = time.monotonic()  # start the recovery-probe interval from this failure
        return ActionResult(
            ok=False, error_code=PI_UNREACHABLE, message=why,
            link_state=self._state, maybe_executed=maybe_executed,
        )

    def _from_response(self, resp: httpx.Response) -> ActionResult:
        code = resp.status_code
        if code == 200:
            self._set_state(LinkState.CONNECTED)
            body = resp.json()
            return ActionResult(ok=True, pi_state=body.get("state", body), link_state=self._state,
                                duration_seconds=body.get("duration_seconds"), clamped=bool(body.get("clamped")))
        if code == 401:
            self._set_state(LinkState.CONNECTED)  # reachable; credentials are the problem
            return ActionResult(False, AUTH_FAILED, "Pi rejected X-API-Token", link_state=self._state)
        if code == 503:
            self._set_state(LinkState.PI_FAULT)
            return ActionResult(False, PI_FAULT, _detail(resp), link_state=self._state)
        if code in (400, 422):
            self._set_state(LinkState.CONNECTED)
            return ActionResult(False, PI_REJECTED, _detail(resp), link_state=self._state)
        return ActionResult(False, UNEXPECTED, f"HTTP {code}: {resp.text[:200]}", link_state=self._state)

    async def _call(self, method: str, path: str, **kw) -> ActionResult:
        try:
            resp = await self._request(method, path, **kw)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            return self._fail_unreachable(f"cannot connect to {self.base_url}: {type(exc).__name__}")
        except httpx.ReadTimeout:
            return self._fail_unreachable(
                f"{self.base_url} accepted the connection but did not answer in time; "
                "the action may or may not have run", maybe_executed=True)
        except httpx.HTTPError as exc:
            return self._fail_unreachable(f"network error: {type(exc).__name__}")
        return self._from_response(resp)

    # ---- recovery probing -------------------------------------------------
    async def health(self) -> bool:
        """Probe /health; updates link state. True if the Pi is healthy."""
        self._last_probe = time.monotonic()
        resp = None
        for attempt in range(1, self._probe_attempts + 1):
            try:
                resp = await self._http.get("/health", **self._probe_kw)
                break
            except httpx.HTTPError:
                if attempt < self._probe_attempts:
                    await asyncio.sleep(self._backoff)
        if resp is None:
            # A CONNECTED link only drops after several failed probes in a row; one lost packet is not an outage.
            self._probe_failures += 1
            if self._state != LinkState.CONNECTED or self._probe_failures >= self._down_after:
                self._set_state(LinkState.PI_UNREACHABLE)
            return False
        if resp.status_code == 200:
            self._set_state(LinkState.CONNECTED)
            return True
        self._set_state(LinkState.PI_FAULT if resp.status_code == 503 else LinkState.PI_UNREACHABLE)
        return False

    async def _recover_if_due(self) -> bool:
        """While UNREACHABLE: True if the Pi is back. Rate-limited."""
        if time.monotonic() - self._last_probe < self._probe_interval:
            return False
        return await self.health()

    def start_monitor(self, interval_seconds: Optional[float] = None) -> None:
        """Optional background task that keeps link_state fresh (dashboard use)."""
        if self._monitor_task and not self._monitor_task.done():
            return
        period = interval_seconds or self._probe_interval

        async def loop():
            while True:
                await self.health()
                await asyncio.sleep(period)

        self._monitor_task = asyncio.create_task(loop())

    # ---- public API ---------------------------------------------------------
    async def send(self, proposed: Any) -> ActionResult:
        """Validate on the PC, then execute on the Pi."""
        try:
            action = validate_action(proposed)
        except ActionValidationError as exc:
            return ActionResult(False, VALIDATION_REJECTED, str(exc), link_state=self._state)

        if self._state == LinkState.PI_UNREACHABLE and not await self._recover_if_due():
            return ActionResult(
                False, PI_UNREACHABLE,
                "Pi is unreachable; hardware commands are rejected until it responds",
                link_state=self._state)

        return await self._call("POST", "/action", json=action.model_dump(exclude_none=True))

    async def safe_off(self) -> ActionResult:
        return await self._call("POST", "/safe-off")

    async def get_state(self) -> ActionResult:
        return await self._call("GET", "/state")

    async def aclose(self) -> None:
        if self._monitor_task:
            self._monitor_task.cancel()
        await self._http.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.aclose()


def _detail(resp: httpx.Response) -> str:
    try:
        d = resp.json().get("detail", "")
        return d.get("reason", str(d)) if isinstance(d, dict) else str(d)
    except Exception:
        return resp.text[:200]


def load_client(config_path=None, **overrides) -> HardwareClient:
    """Build a client from pc/config/system.yaml; PI_HOST / PI_PORT / PI_API_TOKEN env vars win."""
    path = Path(config_path or os.environ.get("HEYCOLE_SYSTEM_CONFIG") or DEFAULT_CONFIG)
    cfg = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("pi_connection", {})
    host = os.environ.get("PI_HOST") or cfg.get("host", "")
    if not host or "XXX" in host:
        raise ValueError(
            "Pi host is not configured. Set pi_connection.host in pc/config/system.yaml "
            "or PI_HOST in pc/.env to the Pi's LAN IP address (run `hostname -I` on the Pi)."
        )
    kwargs = dict(
        host=host,
        port=int(os.environ.get("PI_PORT") or cfg.get("port", 8420)),
        timeout_seconds=float(cfg.get("timeout_seconds", 2.0)),
        retry_attempts=int(cfg.get("retry_attempts", 3)),
        recovery_probe_interval_seconds=float(cfg.get("recovery_probe_interval_seconds", 5.0)),
        api_token=os.environ.get("PI_API_TOKEN", ""),
        probe_timeout_seconds=float(cfg.get("probe_timeout_seconds", 4.0)),
        probe_attempts=int(cfg.get("probe_attempts", 2)),
        probe_failures_before_down=int(cfg.get("probe_failures_before_down", 2)),
    )
    kwargs.update(overrides)
    return HardwareClient(**kwargs)
