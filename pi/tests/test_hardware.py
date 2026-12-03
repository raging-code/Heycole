import os
import time

import pytest

os.environ["HEYCOLE_GPIO_MOCK"] = "1"

from fastapi.testclient import TestClient  # noqa: E402

from app.allowlist import ALLOWLIST  # noqa: E402
from app.config import Settings  # noqa: E402
from app.controller import ActionRejected, HardwareController  # noqa: E402
from app.drivers import MockDriver  # noqa: E402
from app.main import create_app  # noqa: E402

S = Settings(
    led_pins={"led_1": 17, "led_2": 27, "led_3": 22},
    buzzer_pin=23,
    buzzer_max_seconds=0.5,
    blink_interval_seconds=0.02,
    max_blink_seconds=0.3,
)


@pytest.fixture
def ctl():
    c = HardwareController(MockDriver(S), S)
    yield c
    c.close()


@pytest.fixture
def client():
    with TestClient(create_app(settings=S, driver=MockDriver(S))) as c:
        yield c


def test_boot_state_all_off(ctl):
    st = ctl.state()
    assert not any(st["leds"].values()) and not st["buzzer_active"]


def test_led_on_off_toggle(ctl):
    ctl.execute("led_1", "on")
    assert ctl.state()["leds"]["led_1"]
    ctl.execute("led_1", "toggle")
    assert not ctl.state()["leds"]["led_1"]
    ctl.execute("led_2", "on")
    ctl.execute("led_2", "off")
    assert not ctl.state()["leds"]["led_2"]


def test_all_leds(ctl):
    ctl.execute("all_leds", "all_on")
    assert all(ctl.state()["leds"].values())
    ctl.execute("all_leds", "all_off")
    assert not any(ctl.state()["leds"].values())


def test_blink_stops_on_off_and_self_expires(ctl):
    ctl.execute("led_1", "blink")
    time.sleep(0.1)
    assert "led_1" in ctl.state()["tasks"]
    ctl.execute("led_1", "off")
    assert ctl.state()["tasks"] == [] and not ctl.state()["leds"]["led_1"]
    ctl.execute("all_leds", "blink_all")
    time.sleep(S.max_blink_seconds + 0.2)
    assert ctl.state()["tasks"] == [] and not any(ctl.state()["leds"].values())


def test_buzzer_beep_and_stop(ctl):
    ctl.execute("buzzer", "siren")
    time.sleep(0.1)
    assert ctl.state()["buzzer_active"]
    ctl.execute("buzzer", "stop")
    assert not ctl.state()["buzzer_active"]


def test_siren_auto_stops(ctl):
    ctl.execute("buzzer", "siren")
    time.sleep(S.buzzer_max_seconds + 0.3)
    assert not ctl.state()["buzzer_active"] and ctl.state()["tasks"] == []


def test_repeated_beep_finishes_silent(ctl):
    ctl.execute("buzzer", "repeated_beep")
    time.sleep(1.5)
    assert not ctl.state()["buzzer_active"]


def test_safe_off_kills_everything(ctl):
    ctl.execute("all_leds", "blink_all")
    ctl.execute("buzzer", "siren")
    ctl.safe_off()
    st = ctl.state()
    assert not any(st["leds"].values()) and not st["buzzer_active"] and st["tasks"] == []


@pytest.mark.parametrize(
    "device,action",
    [("led_4", "on"), ("led_1", "siren"), ("buzzer", "on"), ("all_leds", "on"), ("; rm -rf /", "on"), ("", "")],
)
def test_rejects_anything_outside_allowlist(ctl, device, action):
    with pytest.raises(ActionRejected):
        ctl.execute(device, action)


# ---------------- timed actions: "siren for 3 seconds", "blink all for 10 seconds" ----------------
# S has buzzer_max_seconds=0.5, max_blink_seconds=0.3, so 0.2 / 0.1 are "shorter than the safety limit".
def test_siren_duration_is_honoured_not_the_full_limit(ctl):
    out = ctl.execute_ex("buzzer", "siren", 0.2)
    assert out.duration_seconds == 0.2 and not out.clamped
    time.sleep(0.1)
    assert ctl.state()["buzzer_active"]
    time.sleep(0.25)                     # 0.35 s in: past the 0.2 s asked for, well before the 0.5 s limit
    assert not ctl.state()["buzzer_active"] and ctl.state()["tasks"] == []


def test_blink_all_duration_stops_on_time(ctl):
    ctl.execute("all_leds", "blink_all", 0.1)
    time.sleep(0.2)                      # past 0.1 s, before the 0.3 s limit
    assert ctl.state()["tasks"] == [] and not any(ctl.state()["leds"].values())


def test_blink_never_sleeps_past_its_deadline():
    slow = Settings(led_pins=S.led_pins, buzzer_pin=23, blink_interval_seconds=0.5, max_blink_seconds=60)
    c = HardwareController(MockDriver(slow), slow)
    try:
        c.execute("led_1", "blink", 0.2)     # one whole 0.5 s interval would have overshot this
        time.sleep(0.35)
        assert c.state()["tasks"] == [] and not c.state()["leds"]["led_1"]
    finally:
        c.close()


def test_duration_longer_than_the_safety_limit_is_shortened_and_reported(ctl):
    out = ctl.execute_ex("buzzer", "siren", 30)
    assert out.clamped and out.duration_seconds == S.buzzer_max_seconds
    out = ctl.execute_ex("all_leds", "blink_all", 30)
    assert out.clamped and out.duration_seconds == S.max_blink_seconds


def test_timed_on_switches_off_by_itself(ctl):
    ctl.execute("led_1", "on", 0.1)
    assert ctl.state()["leds"]["led_1"]
    assert "led_1" not in ctl.state()["tasks"]       # a timed-on light is not "blinking"
    time.sleep(0.2)
    assert not ctl.state()["leds"]["led_1"]


def test_newer_command_cancels_the_timer(ctl):
    ctl.execute("led_1", "on", 0.1)
    ctl.execute("led_1", "on")                       # plain "on": stays on, the old timer must not turn it off
    time.sleep(0.2)
    assert ctl.state()["leds"]["led_1"]


def test_buzzer_beep_and_repeated_beep_with_duration(ctl):
    ctl.execute("buzzer", "beep", 0.2)
    time.sleep(0.1)
    assert ctl.state()["buzzer_active"]              # one steady tone for the whole time
    time.sleep(0.2)
    assert not ctl.state()["buzzer_active"]
    ctl.execute("buzzer", "repeated_beep", 0.3)
    time.sleep(0.45)
    assert not ctl.state()["buzzer_active"] and ctl.state()["tasks"] == []


def test_no_duration_behaves_as_before(ctl):
    assert ctl.execute_ex("led_1", "on").duration_seconds is None
    assert ctl.execute_ex("buzzer", "siren").duration_seconds == S.buzzer_max_seconds


@pytest.mark.parametrize("device,action,duration", [
    ("led_1", "off", 3), ("led_1", "toggle", 3), ("buzzer", "stop", 3), ("all_leds", "all_off", 3),
    ("buzzer", "siren", 0), ("buzzer", "siren", -1), ("buzzer", "siren", float("nan")),
    ("buzzer", "siren", float("inf")), ("buzzer", "siren", "3"), ("buzzer", "siren", True),
])
def test_rejects_bad_durations(ctl, device, action, duration):
    with pytest.raises(ActionRejected):
        ctl.execute(device, action, duration)


def test_allowlist_matches_schema_expectations():
    assert set(ALLOWLIST) == {"led_1", "led_2", "led_3", "all_leds", "buzzer"}


def test_api_health_schema_action(client):
    assert client.get("/health").json()["status"] == "ok"
    assert "buzzer" in client.get("/schema").json()
    r = client.post("/action", json={"device": "led_1", "action": "on"})
    assert r.status_code == 200 and r.json()["state"]["leds"]["led_1"] is True
    assert client.post("/safe-off").json()["state"]["leds"]["led_1"] is False


def test_api_duration(client):
    r = client.post("/action", json={"device": "buzzer", "action": "siren", "duration_seconds": 0.2})
    assert r.status_code == 200 and r.json()["duration_seconds"] == 0.2 and r.json()["clamped"] is False
    r = client.post("/action", json={"device": "buzzer", "action": "siren", "duration_seconds": 30})
    assert r.json()["clamped"] is True and r.json()["duration_seconds"] == S.buzzer_max_seconds
    assert client.post("/action", json={"device": "led_1", "action": "off", "duration_seconds": 3}).status_code == 400
    assert client.post("/action", json={"device": "buzzer", "action": "siren", "duration_seconds": -1}).status_code == 422
    assert client.post("/action", json={"device": "buzzer", "action": "siren", "duration_seconds": 0}).status_code == 422


def test_api_rejects_bad_requests(client):
    r = client.post("/action", json={"device": "led_1", "action": "explode"})
    assert r.status_code == 400 and r.json()["detail"]["accepted"] is False
    assert client.post("/action", json={"device": "led_1", "action": "on", "cmd": "x"}).status_code == 422
    assert client.post("/action", json={"device": "led_1"}).status_code == 422


def test_api_token(monkeypatch, client):
    monkeypatch.setenv("HARDWARE_API_TOKEN", "s3cret")
    body = {"device": "led_1", "action": "on"}
    assert client.post("/action", json=body).status_code == 401
    assert client.post("/action", json=body, headers={"X-API-Token": "bad"}).status_code == 401
    assert client.post("/action", json=body, headers={"X-API-Token": "s3cret"}).status_code == 200
    assert client.get("/health").status_code == 200  # health stays open


def test_fault_mode_reports_503():
    class Boom:
        def __init__(self, *_):
            raise RuntimeError("gpio busy")

    import app.main as m

    orig = m.make_driver
    m.make_driver = Boom
    try:
        with TestClient(create_app(settings=S)) as c:
            assert c.get("/health").status_code == 503
            assert c.post("/action", json={"device": "led_1", "action": "on"}).status_code == 503
    finally:
        m.make_driver = orig
