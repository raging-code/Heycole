"""Part 11D: the live WebSocket  /api/ws  (needs FastAPI + httpx, skipped if they are not installed)."""
import dataclasses
import time

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

from app.activity import ActivityLog, EventBus  # noqa: E402
from app.dashboard_backend import live  # noqa: E402
from app.dashboard_backend.app import create_app  # noqa: E402
from app.dashboard_backend.settings import load_settings  # noqa: E402
from app.verification.config import VerificationConfig  # noqa: E402

PW = "open sesame 1"


@pytest.fixture
def env(tmp_path):
    log = ActivityLog(tmp_path / "act.db")
    bus = EventBus(); log.attach(bus)
    s = load_settings(tmp_path / "none.yaml", env={"HEYCOLE_DASHBOARD_PASSWORD": PW,
                                                   "HEYCOLE_DASHBOARD_SECRET": "s" * 32})
    cfg = VerificationConfig(model_dir=str(tmp_path / "m"), voice_auth_db=str(tmp_path / "va.db"))
    app = create_app(s, activity=log, commands_path=tmp_path / "c.db", verification_config=cfg)
    app.state.ws_poll_interval = 0.02
    c = TestClient(app)
    token = c.post("/api/login", json={"password": PW}).json()["token"]
    yield app, c, token, bus, log, s
    log.close()


def connect(c, token, **extra):
    ws = c.websocket_connect("/api/ws")
    sock = ws.__enter__()
    sock.send_json({"type": "auth", "token": token, **extra})
    return ws, sock


def shutdown(app, ws, sock):
    """Close the way a browser does, then wait for the server to finish cleaning up before the test client
    shuts down. Without the wait the client can cancel the handler mid-cleanup, which raised CancelledError
    in the full test run (a test-harness race, not a server fault)."""
    try:
        sock.close(1000)
    except Exception:
        pass
    for _ in range(300):
        if app.state.ws_viewers == 0:
            break
        time.sleep(0.01)
    ws.__exit__(None, None, None)


def test_good_login_gets_ready_then_live_events(env):
    app, c, token, bus, log, _ = env
    bus.publish("wake")                                      # before connecting: not replayed by default
    ws, sock = connect(c, token)
    try:
        ready = sock.receive_json()
        assert ready["type"] == "ready" and ready["last_id"] == 1 and ready["replay"] == 0
        bus.publish("heard", text="party mode")
        msg = sock.receive_json()
        assert msg["type"] == "event"
        assert msg["event"]["type"] == "heard" and msg["event"]["data"] == {"text": "party mode"}
        bus.publish("action", actions=[{"device": "led_1", "action": "on"}], text="Red light on.")
        assert sock.receive_json()["event"]["type"] == "action"
    finally:
        shutdown(app, ws, sock)


def test_replay_sends_recent_history_first_oldest_first(env):
    app, c, token, bus, log, _ = env
    for i in range(5):
        bus.publish("heard", text=str(i))
    ws, sock = connect(c, token, replay=3)
    try:
        assert sock.receive_json()["replay"] == 3
        assert [sock.receive_json()["event"]["data"]["text"] for _ in range(3)] == ["2", "3", "4"]
    finally:
        shutdown(app, ws, sock)


@pytest.mark.parametrize("first", [
    {"type": "auth", "token": "junk"},
    {"type": "auth"},
    {"type": "hello"},
])
def test_bad_first_message_is_refused_and_closed(env, first):
    app, c, token, bus, log, _ = env
    with c.websocket_connect("/api/ws") as sock:
        sock.send_json(first)
        assert sock.receive_json() == {"type": "error", "message": "login required"}
        with pytest.raises(WebSocketDisconnect) as e:
            sock.receive_json()
        assert e.value.code == 4401


def test_expired_token_is_refused(env, tmp_path):
    app, c, token, bus, log, s = env
    old = TestClient(create_app(dataclasses.replace(s, token_ttl_s=-10), activity=log,
                                commands_path=tmp_path / "c.db"))
    expired = old.post("/api/login", json={"password": PW}).json()["token"]
    with c.websocket_connect("/api/ws") as sock:
        sock.send_json({"type": "auth", "token": expired})
        assert sock.receive_json()["type"] == "error"
        with pytest.raises(WebSocketDisconnect) as e:
            sock.receive_json()
        assert e.value.code == 4401


def test_no_login_message_in_time_closes_the_socket(env, monkeypatch):
    app, c, token, bus, log, _ = env
    monkeypatch.setattr(live, "AUTH_TIMEOUT_S", 0.2)
    with c.websocket_connect("/api/ws") as sock:
        assert sock.receive_json()["type"] == "error"
        with pytest.raises(WebSocketDisconnect) as e:
            sock.receive_json()
        assert e.value.code == 4401


def test_ping_gets_pong(env):
    app, c, token, bus, log, _ = env
    ws, sock = connect(c, token)
    try:
        sock.receive_json()
        sock.send_json({"type": "ping"})
        assert sock.receive_json() == {"type": "pong"}
    finally:
        shutdown(app, ws, sock)


def test_nothing_the_browser_sends_can_trigger_anything(env):
    app, c, token, bus, log, _ = env
    ws, sock = connect(c, token)
    try:
        sock.receive_json()
        sock.send_json({"type": "action", "device": "led_1", "action": "on"})
        sock.send_text("garbage")
        sock.send_json({"type": "ping"})
        assert sock.receive_json() == {"type": "pong"}      # still alive, and nothing else came back
        assert log.count() == 0                              # and nothing was written
    finally:
        shutdown(app, ws, sock)


def test_too_many_viewers_is_refused(env, monkeypatch):
    app, c, token, bus, log, _ = env
    monkeypatch.setattr(live, "MAX_VIEWERS", 1)
    ws, sock = connect(c, token)
    try:
        assert sock.receive_json()["type"] == "ready"
        with c.websocket_connect("/api/ws") as second:
            with pytest.raises(WebSocketDisconnect) as e:
                second.receive_json()
            assert e.value.code == 4429
    finally:
        shutdown(app, ws, sock)


def test_heartbeat_arrives_when_idle(env):
    app, c, token, bus, log, _ = env
    app.state.ws_heartbeat = 0.05
    ws, sock = connect(c, token)
    try:
        sock.receive_json()
        assert sock.receive_json()["type"] == "hb"
    finally:
        shutdown(app, ws, sock)


def test_viewer_count_goes_back_down_after_disconnect(env):
    app, c, token, bus, log, _ = env
    ws, sock = connect(c, token)
    sock.receive_json()
    shutdown(app, ws, sock)
    for _ in range(100):
        if app.state.ws_viewers == 0:
            break
        import time; time.sleep(0.02)
    assert app.state.ws_viewers == 0


def test_rest_endpoints_still_work_and_still_need_login(env):
    app, c, token, bus, log, _ = env
    assert c.get("/api/activity").status_code == 401
    assert c.get("/api/activity", headers={"Authorization": "Bearer " + token}).status_code == 200
