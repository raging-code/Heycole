import asyncio
import json

import httpx
import pytest

from app.hardware_client import HardwareClient, LinkState, load_client
from app.hardware_client.client import (
    AUTH_FAILED, PI_FAULT, PI_REJECTED, PI_UNREACHABLE, VALIDATION_REJECTED,
)
from app.validator import ActionValidationError, describe_allowed_actions, validate_action

OK_BODY = {"accepted": True, "state": {"leds": {"led_1": True}, "buzzer_active": False, "tasks": []}}


class Pi:
    """Scriptable fake Pi built on httpx.MockTransport."""

    def __init__(self, handler=None):
        self.requests = []
        self.handler = handler or (lambda req: httpx.Response(200, json=OK_BODY))
        self.transport = httpx.MockTransport(self._h)

    def _h(self, req):
        self.requests.append(req)
        return self.handler(req)


def make(pi, **kw):
    kw.setdefault("backoff_seconds", 0)
    kw.setdefault("retry_attempts", 3)
    return HardwareClient("pi.test", transport=pi.transport, **kw)


# ---------------- validator ----------------
@pytest.mark.parametrize("bad", [
    {"device": "led_9", "action": "on"}, {"device": "led_1", "action": "siren"},
    {"device": "buzzer", "action": "on"}, {"device": "led_1"}, {"action": "on"},
    {"device": "led_1", "action": "on", "extra": 1}, "not json", "[1,2]", 42, None,
    {"device": "os.system('x')", "action": "on"},
])
def test_validator_rejects(bad):
    with pytest.raises(ActionValidationError):
        validate_action(bad)


def test_validator_accepts_and_normalises():
    assert validate_action({"device": " LED_1 ", "action": "ON"}).device == "led_1"
    assert validate_action('{"device":"buzzer","action":"siren"}').action == "siren"
    assert "buzzer: beep, repeated_beep, siren, stop" in describe_allowed_actions()


def test_validator_duration_rules():
    a = validate_action({"device": "buzzer", "action": "siren", "duration_seconds": 3})
    assert a.duration_seconds == 3.0
    assert validate_action({"device": "buzzer", "action": "siren"}).duration_seconds is None
    for bad in (
        {"device": "led_1", "action": "off", "duration_seconds": 3},        # "off" cannot be timed
        {"device": "buzzer", "action": "stop", "duration_seconds": 3},
        {"device": "buzzer", "action": "siren", "duration_seconds": 0},
        {"device": "buzzer", "action": "siren", "duration_seconds": -2},
        {"device": "buzzer", "action": "siren", "duration_seconds": 61},    # above the PC-side maximum
        {"device": "buzzer", "action": "siren", "duration_seconds": float("nan")},
        {"device": "buzzer", "action": "siren", "duration_seconds": True},
        {"device": "buzzer", "action": "siren", "duration_seconds": "abc"},
    ):
        with pytest.raises(ActionValidationError):
            validate_action(bad)


# ---------------- client ----------------
async def test_send_ok():
    pi = Pi()
    async with make(pi) as c:
        r = await c.send({"device": "led_1", "action": "on"})
    assert r.ok and r.link_state == LinkState.CONNECTED
    assert json.loads(pi.requests[0].content) == {"device": "led_1", "action": "on"}


async def test_duration_is_sent_and_clamp_is_reported():
    body = {**OK_BODY, "duration_seconds": 10.0, "clamped": True}
    pi = Pi(lambda req: httpx.Response(200, json=body))
    async with make(pi) as c:
        r = await c.send({"device": "buzzer", "action": "siren", "duration_seconds": 30})
    assert json.loads(pi.requests[0].content) == {"device": "buzzer", "action": "siren", "duration_seconds": 30.0}
    assert r.ok and r.clamped and r.duration_seconds == 10.0


async def test_invalid_action_never_touches_network():
    pi = Pi()
    async with make(pi) as c:
        r = await c.send({"device": "led_1", "action": "explode"})
    assert not r.ok and r.error_code == VALIDATION_REJECTED and pi.requests == []


async def test_retries_connect_errors_then_succeeds():
    n = {"i": 0}

    def h(req):
        n["i"] += 1
        if n["i"] < 3:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json=OK_BODY)

    async with make(Pi(h)) as c:
        r = await c.send({"device": "led_1", "action": "on"})
    assert r.ok and n["i"] == 3


async def test_unreachable_after_retries_then_fail_fast_and_recover():
    up = {"v": False}

    def h(req):
        if not up["v"]:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json={"status": "ok"} if req.url.path == "/health" else OK_BODY)

    pi = Pi(h)
    changes = []
    async with make(pi, recovery_probe_interval_seconds=0.05) as c:
        c.on_state_change(lambda o, n: changes.append((o, n)))
        r = await c.send({"device": "led_1", "action": "on"})
        assert r.error_code == PI_UNREACHABLE and c.link_state == LinkState.PI_UNREACHABLE
        assert len(pi.requests) == 3                      # 3 attempts

        calls = len(pi.requests)
        r = await c.send({"device": "led_1", "action": "on"})
        assert r.error_code == PI_UNREACHABLE and len(pi.requests) == calls  # fail fast, no traffic

        up["v"] = True
        await asyncio.sleep(0.06)
        r = await c.send({"device": "led_1", "action": "on"})
        assert r.ok and c.link_state == LinkState.CONNECTED
    assert changes == [(LinkState.UNKNOWN, LinkState.PI_UNREACHABLE),
                       (LinkState.PI_UNREACHABLE, LinkState.CONNECTED)]


async def test_read_timeout_not_retried_and_flagged():
    def h(req):
        raise httpx.ReadTimeout("slow")

    pi = Pi(h)
    async with make(pi) as c:
        r = await c.send({"device": "led_1", "action": "toggle"})
    assert r.error_code == PI_UNREACHABLE and r.maybe_executed and len(pi.requests) == 1


@pytest.mark.parametrize("status,body,code,state", [
    (400, {"detail": {"accepted": False, "reason": "nope"}}, PI_REJECTED, LinkState.CONNECTED),
    (503, {"detail": "Hardware fault: gpio busy"}, PI_FAULT, LinkState.PI_FAULT),
    (401, {"detail": "bad token"}, AUTH_FAILED, LinkState.CONNECTED),
])
async def test_pi_error_responses(status, body, code, state):
    async with make(Pi(lambda r: httpx.Response(status, json=body))) as c:
        r = await c.send({"device": "led_1", "action": "on"})
    assert not r.ok and r.error_code == code and c.link_state == state


async def test_token_header_sent():
    pi = Pi()
    async with make(pi, api_token="s3cret") as c:
        await c.send({"device": "led_1", "action": "on"})
    assert pi.requests[0].headers["x-api-token"] == "s3cret"


async def test_safe_off_and_state():
    pi = Pi()
    async with make(pi) as c:
        assert (await c.safe_off()).ok and (await c.get_state()).ok
    assert [r.url.path for r in pi.requests] == ["/safe-off", "/state"]


async def test_listener_exception_does_not_break_client():
    async with make(Pi()) as c:
        c.on_state_change(lambda o, n: 1 / 0)
        assert (await c.send({"device": "led_1", "action": "on"})).ok


# ---------------- config ----------------
def test_load_client_requires_real_host(tmp_path, monkeypatch):
    monkeypatch.delenv("PI_HOST", raising=False)
    cfg = tmp_path / "s.yaml"
    cfg.write_text("pi_connection:\n  host: '192.168.1.XXX'\n")
    with pytest.raises(ValueError, match="not configured"):
        load_client(cfg)
    monkeypatch.setenv("PI_HOST", "10.0.0.5")
    monkeypatch.setenv("PI_API_TOKEN", "t")
    c = load_client(cfg)
    assert c.base_url == "http://10.0.0.5:8420"
