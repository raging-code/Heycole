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


def test_allowlist_matches_schema_expectations():
    assert set(ALLOWLIST) == {"led_1", "led_2", "led_3", "all_leds", "buzzer"}


def test_api_health_schema_action(client):
    assert client.get("/health").json()["status"] == "ok"
    assert "buzzer" in client.get("/schema").json()
    r = client.post("/action", json={"device": "led_1", "action": "on"})
    assert r.status_code == 200 and r.json()["state"]["leds"]["led_1"] is True
    assert client.post("/safe-off").json()["state"]["leds"]["led_1"] is False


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
