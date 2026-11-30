"""Part 11E: dashboard write endpoints (needs FastAPI + httpx, skipped if they are not installed)."""
import sqlite3

import httpx
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app.activity import ActivityLog  # noqa: E402
from app.commands import CommandStore, understand  # noqa: E402
from app.dashboard_backend.app import create_app  # noqa: E402
from app.dashboard_backend.routes_write import HardwareLimiter  # noqa: E402
from app.dashboard_backend.settings import load_settings  # noqa: E402
from app.hardware_client import HardwareClient  # noqa: E402
from app.interpreter.config import InterpreterConfig  # noqa: E402
from app.interpreter.parser import Kind  # noqa: E402

PW = "open sesame 1"
CFG = InterpreterConfig()
PARTY = {"phrase": "party mode", "actions": [{"device": "all_leds", "action": "blink_all"},
                                             {"device": "buzzer", "action": "beep"}]}


class PiStub:
    """A fake Pi: records what reached it. mode='down' refuses connections."""
    def __init__(self, mode="ok"):
        self.mode, self.seen = mode, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.mode == "down":
            raise httpx.ConnectError("refused")
        self.seen.append((request.method, request.url.path, request.content.decode()))
        if request.url.path == "/state":
            return httpx.Response(200, json={"state": {"leds": {"led_1": True}, "buzzer_active": False, "tasks": []}})
        return httpx.Response(200, json={"state": {"leds": {}, "buzzer_active": False, "tasks": []}})


def make(tmp_path, pi=None, limiter=None, loader=None):
    pi = pi or PiStub()
    s = load_settings(tmp_path / "none.yaml", env={"HEYCOLE_DASHBOARD_PASSWORD": PW, "HEYCOLE_DASHBOARD_SECRET": "s" * 32})
    log = ActivityLog(tmp_path / "act.db")
    hw = None if loader else HardwareClient("pi.test", transport=httpx.MockTransport(pi), retry_attempts=1,
                                            backoff_seconds=0)
    app = create_app(s, activity=log, commands_path=tmp_path / "c.db", interpreter_config=CFG,
                     hardware=hw, hardware_loader=loader, hardware_limiter=limiter)
    c = TestClient(app)
    tok = c.post("/api/login", json={"password": PW}).json()["token"]
    return c, {"Authorization": "Bearer " + tok}, pi, log, tmp_path / "c.db"


def events(log, type=None):
    return log.recent(50, type=type)


# ---------------- login ----------------
WRITES = [("post", "/api/commands", PARTY), ("put", "/api/commands/x", {"actions": PARTY["actions"]}),
          ("patch", "/api/commands/x", {"enabled": False}), ("delete", "/api/commands/x", None),
          ("post", "/api/commands/reset", {"confirm": "reset commands"}),
          ("post", "/api/hardware/action", {"device": "led_1", "action": "on"}),
          ("post", "/api/hardware/safe-off", None), ("get", "/api/hardware", None)]


@pytest.mark.parametrize("method,path,body", WRITES)
def test_every_write_route_needs_login(tmp_path, method, path, body):
    c, h, pi, log, _ = make(tmp_path)
    kw = {"json": body} if body is not None else {}
    assert getattr(c, method)(path, **kw).status_code == 401
    assert getattr(c, method)(path, headers={"Authorization": "Bearer junk"}, **kw).status_code == 401
    assert pi.seen == [] and log.count() == 0          # nothing happened


# ---------------- add ----------------
def test_add_command_saves_it_and_voice_can_run_it(tmp_path):
    c, h, pi, log, db = make(tmp_path)
    r = c.post("/api/commands", json=PARTY, headers=h)
    assert r.status_code == 201
    assert r.json()["phrase"] == "party mode" and r.json()["enabled"] is True and r.json()["use_count"] == 0
    s = CommandStore(db)
    res = understand("party mode", CFG, s)
    assert res.kind is Kind.ACTION and [(a.device, a.action) for a in res.actions] == [("all_leds", "blink_all"), ("buzzer", "beep")]
    s.close()
    assert c.get("/api/commands", headers=h).json()["count"] == 1


def test_add_is_recorded_in_the_activity_history(tmp_path):
    c, h, pi, log, _ = make(tmp_path)
    c.post("/api/commands", json=PARTY, headers=h)
    (e,) = events(log, "learned")
    assert e["data"]["change"] == "added" and e["data"]["phrase"] == "party mode" and e["data"]["source"] == "dashboard"


def test_add_normalises_the_phrase(tmp_path):
    c, h, *_ = make(tmp_path)
    r = c.post("/api/commands", json={**PARTY, "phrase": "  Party   MODE!! "}, headers=h)
    assert r.status_code == 201 and r.json()["phrase"] == "party mode"


def test_add_twice_is_a_conflict(tmp_path):
    c, h, *_ = make(tmp_path)
    assert c.post("/api/commands", json=PARTY, headers=h).status_code == 201
    r = c.post("/api/commands", json=PARTY, headers=h)
    assert r.status_code == 409 and "already exists" in r.json()["detail"]


@pytest.mark.parametrize("phrase", ["turn on the red light", "stop", "is the red light on", "a", "x" * 70,
                                    "one two three four five six seven", "forget party mode", "!!!"])
def test_add_refuses_bad_or_built_in_phrases(tmp_path, phrase):
    c, h, pi, log, _ = make(tmp_path)
    assert c.post("/api/commands", json={**PARTY, "phrase": phrase}, headers=h).status_code == 400
    assert c.get("/api/commands", headers=h).json()["count"] == 0


@pytest.mark.parametrize("actions", [
    [{"device": "led_9", "action": "on"}], [{"device": "led_1", "action": "explode"}],
    [{"device": "buzzer", "action": "on"}], [{"device": "led_1", "action": "on"}] * 5,      # more than max_actions
])
def test_add_refuses_actions_outside_the_allowlist(tmp_path, actions):
    c, h, *_ = make(tmp_path)
    assert c.post("/api/commands", json={"phrase": "my mode", "actions": actions}, headers=h).status_code == 400
    assert c.get("/api/commands", headers=h).json()["count"] == 0


@pytest.mark.parametrize("body", [
    {}, {"phrase": "x mode"}, {"phrase": "x mode", "actions": []}, {"phrase": "x mode", "actions": "led_1 on"},
    {"phrase": "x mode", "actions": [{"device": "led_1"}]},
    {"phrase": "x mode", "actions": [{"device": "led_1", "action": "on", "extra": 1}]},
    {**PARTY, "enabled": False}, {"phrase": 5, "actions": PARTY["actions"]},
])
def test_add_rejects_malformed_bodies(tmp_path, body):
    c, h, *_ = make(tmp_path)
    assert c.post("/api/commands", json=body, headers=h).status_code == 422


def test_add_stops_at_the_command_limit(tmp_path):
    c, h, *_ = make(tmp_path)
    s = CommandStore(tmp_path / "c.db")
    for i in range(50):
        s.save(f"mode {chr(97 + i // 26)}{chr(97 + i % 26)}", "m", [{"device": "led_1", "action": "on"}])
    s.close()
    assert c.post("/api/commands", json=PARTY, headers=h).status_code == 409


# ---------------- edit ----------------
def test_edit_replaces_the_actions_and_keeps_enabled_state(tmp_path):
    c, h, pi, log, _ = make(tmp_path)
    c.post("/api/commands", json=PARTY, headers=h)
    c.patch("/api/commands/party mode", json={"enabled": False}, headers=h)
    r = c.put("/api/commands/party mode", json={"actions": [{"device": "led_1", "action": "on"}]}, headers=h)
    assert r.status_code == 200
    assert r.json()["actions"] == [{"device": "led_1", "action": "on"}] and r.json()["enabled"] is False
    assert events(log, "learned")[0]["data"]["change"] == "edited"


def test_edit_unknown_command_is_404_and_bad_action_is_400(tmp_path):
    c, h, *_ = make(tmp_path)
    ok = {"actions": [{"device": "led_1", "action": "on"}]}
    assert c.put("/api/commands/nope", json=ok, headers=h).status_code == 404
    c.post("/api/commands", json=PARTY, headers=h)
    assert c.put("/api/commands/party mode", json={"actions": [{"device": "led_1", "action": "x"}]}, headers=h).status_code == 400
    assert len(c.get("/api/commands", headers=h).json()["items"][0]["actions"]) == 2      # unchanged


# ---------------- enable / disable ----------------
def test_disabled_command_is_kept_shown_but_never_run_by_voice(tmp_path):
    c, h, pi, log, db = make(tmp_path)
    c.post("/api/commands", json=PARTY, headers=h)
    r = c.patch("/api/commands/party mode", json={"enabled": False}, headers=h)
    assert r.status_code == 200 and r.json()["enabled"] is False
    assert c.get("/api/commands", headers=h).json()["items"][0]["enabled"] is False     # dashboard still lists it
    s = CommandStore(db)
    assert understand("party mode", CFG, s).kind is Kind.UNKNOWN                          # voice ignores it
    assert s.list() == [] and len(s.list(include_disabled=True)) == 1
    s.close()
    c.patch("/api/commands/party mode", json={"enabled": True}, headers=h)
    s = CommandStore(db)
    assert understand("party mode", CFG, s).kind is Kind.ACTION
    s.close()
    assert [e["data"]["change"] for e in events(log, "learned")] == ["enabled", "disabled", "added"]


@pytest.mark.parametrize("body", [{}, {"enabled": "yes"}, {"enabled": 1}, {"enabled": None}, {"enabled": True, "x": 1}])
def test_switch_needs_a_real_boolean(tmp_path, body):
    c, h, *_ = make(tmp_path)
    c.post("/api/commands", json=PARTY, headers=h)
    assert c.patch("/api/commands/party mode", json=body, headers=h).status_code == 422


def test_switch_unknown_command_is_404(tmp_path):
    c, h, *_ = make(tmp_path)
    assert c.patch("/api/commands/nope", json={"enabled": False}, headers=h).status_code == 404


def test_teaching_by_voice_over_a_disabled_phrase_turns_it_back_on(tmp_path):
    c, h, pi, log, db = make(tmp_path)
    c.post("/api/commands", json=PARTY, headers=h)
    c.patch("/api/commands/party mode", json={"enabled": False}, headers=h)
    s = CommandStore(db)
    understand("when I say party mode, turn on the red light", CFG, s)
    assert s.get("party mode").enabled is True
    s.close()


# ---------------- delete ----------------
def test_delete_removes_one_command_only(tmp_path):
    c, h, pi, log, _ = make(tmp_path)
    c.post("/api/commands", json=PARTY, headers=h)
    c.post("/api/commands", json={"phrase": "lights out", "actions": [{"device": "all_leds", "action": "all_off"}]}, headers=h)
    assert c.delete("/api/commands/party mode", headers=h).json() == {"deleted": "party mode"}
    assert [i["phrase"] for i in c.get("/api/commands", headers=h).json()["items"]] == ["lights out"]
    assert c.delete("/api/commands/party mode", headers=h).status_code == 404
    assert events(log, "learned")[0]["data"]["change"] == "deleted"


def test_delete_a_disabled_command_works(tmp_path):
    c, h, *_ = make(tmp_path)
    c.post("/api/commands", json=PARTY, headers=h)
    c.patch("/api/commands/party mode", json={"enabled": False}, headers=h)
    assert c.delete("/api/commands/party mode", headers=h).status_code == 200


def test_phrase_in_the_url_is_never_treated_as_sql_or_a_path(tmp_path):
    c, h, *_ = make(tmp_path)
    c.post("/api/commands", json=PARTY, headers=h)
    assert c.delete("/api/commands/x' OR '1'='1", headers=h).status_code == 404
    assert c.delete("/api/commands/" + "a" * 200, headers=h).status_code == 422
    assert c.get("/api/commands", headers=h).json()["count"] == 1


# ---------------- reset ----------------
def test_reset_needs_the_exact_confirmation(tmp_path):
    c, h, *_ = make(tmp_path)
    c.post("/api/commands", json=PARTY, headers=h)
    for body in ({"confirm": ""}, {"confirm": "yes"}, {"confirm": "reset"}):
        assert c.post("/api/commands/reset", json=body, headers=h).status_code == 400
    assert c.post("/api/commands/reset", json={}, headers=h).status_code == 422
    assert c.get("/api/commands", headers=h).json()["count"] == 1


def test_reset_deletes_every_command_including_disabled_and_nothing_else(tmp_path):
    c, h, pi, log, db = make(tmp_path)
    c.post("/api/commands", json=PARTY, headers=h)
    c.post("/api/commands", json={"phrase": "lights out", "actions": [{"device": "all_leds", "action": "all_off"}]}, headers=h)
    c.patch("/api/commands/lights out", json={"enabled": False}, headers=h)
    before = log.count()
    r = c.post("/api/commands/reset", json={"confirm": " Reset Commands "}, headers=h)
    assert r.json() == {"deleted": 2}
    assert c.get("/api/commands", headers=h).json() == {"count": 0, "items": []}
    assert log.count() == before + 1                     # history is kept, and the reset itself is recorded
    assert events(log, "learned")[0]["data"] == {"source": "dashboard", "change": "reset", "count": 2}
    assert pi.seen == []


# ---------------- old databases ----------------
def test_old_database_without_the_enabled_column_is_upgraded_and_nothing_is_lost(tmp_path):
    db = tmp_path / "c.db"
    raw = sqlite3.connect(db)
    raw.execute("CREATE TABLE commands (phrase TEXT PRIMARY KEY, display TEXT NOT NULL, actions TEXT NOT NULL,"
                " created REAL NOT NULL, use_count INTEGER NOT NULL DEFAULT 0, last_used REAL)")
    raw.execute("INSERT INTO commands VALUES('party mode','party mode','[{\"device\":\"led_1\",\"action\":\"on\"}]',1,7,NULL)")
    raw.commit(); raw.close()
    c, h, *_ = make(tmp_path)
    item = c.get("/api/commands", headers=h).json()["items"][0]
    assert item["use_count"] == 7 and item["enabled"] is True
    CommandStore(db).close()                              # opening again must not fail


# ---------------- hardware ----------------
def test_hardware_state_reports_link_pi_state_and_allowed_actions(tmp_path):
    c, h, pi, *_ = make(tmp_path)
    d = c.get("/api/hardware", headers=h).json()
    assert d["configured"] and d["ok"] and d["link_state"] == "CONNECTED"
    assert d["pi_state"]["leds"] == {"led_1": True}
    assert d["allowed"]["buzzer"] == ["beep", "repeated_beep", "siren", "stop"]


def test_hardware_action_reaches_the_pi_and_is_recorded(tmp_path):
    c, h, pi, log, _ = make(tmp_path)
    r = c.post("/api/hardware/action", json={"device": "led_1", "action": "on"}, headers=h)
    assert r.status_code == 200 and r.json()["ok"] is True
    assert pi.seen == [("POST", "/action", '{"device":"led_1","action":"on"}')]
    (e,) = events(log, "action")
    assert e["data"]["actions"] == [{"device": "led_1", "action": "on"}] and e["data"]["source"] == "dashboard"


@pytest.mark.parametrize("body", [{"device": "led_9", "action": "on"}, {"device": "led_1", "action": "explode"},
                                  {"device": "gpio_17", "action": "on"}, {"device": "buzzer", "action": "on"}])
def test_hardware_action_outside_the_allowlist_never_reaches_the_pi(tmp_path, body):
    c, h, pi, log, _ = make(tmp_path)
    assert c.post("/api/hardware/action", json=body, headers=h).status_code == 400
    assert pi.seen == [] and log.count() == 0


@pytest.mark.parametrize("body", [{}, {"device": "led_1"}, {"device": "led_1", "action": "on", "pin": 4},
                                  {"device": "x" * 50, "action": "on"}, {"device": 1, "action": "on"}])
def test_hardware_action_rejects_malformed_bodies(tmp_path, body):
    c, h, pi, *_ = make(tmp_path)
    assert c.post("/api/hardware/action", json=body, headers=h).status_code == 422
    assert pi.seen == []


def test_pi_down_gives_a_clear_failure_and_an_error_event_not_an_action(tmp_path):
    c, h, pi, log, _ = make(tmp_path, PiStub("down"))
    r = c.post("/api/hardware/action", json={"device": "led_1", "action": "on"}, headers=h)
    d = r.json()
    assert r.status_code == 200 and d["ok"] is False and d["error_code"] == "PI_UNREACHABLE"
    assert d["link_state"] == "PI_UNREACHABLE" and "can't reach" in d["summary"]
    assert events(log, "action") == [] and len(events(log, "error")) == 1
    assert c.get("/api/hardware", headers=h).json()["link_state"] == "PI_UNREACHABLE"


def test_safe_off_reaches_the_pi_and_is_recorded(tmp_path):
    c, h, pi, log, _ = make(tmp_path)
    assert c.post("/api/hardware/safe-off", headers=h).json()["ok"] is True
    assert pi.seen[0][:2] == ("POST", "/safe-off")
    assert events(log, "action")[0]["data"]["text"] == "Dashboard: everything off"


def test_hardware_actions_are_rate_limited_but_safe_off_never_is(tmp_path):
    t = [0.0]
    c, h, pi, *_ = make(tmp_path, limiter=HardwareLimiter(limit=3, window=10, clock=lambda: t[0]))
    body = {"device": "led_1", "action": "toggle"}
    assert [c.post("/api/hardware/action", json=body, headers=h).status_code for _ in range(4)] == [200, 200, 200, 429]
    assert len(pi.seen) == 3                              # the fourth never reached the Pi
    assert c.post("/api/hardware/safe-off", headers=h).status_code == 200
    t[0] = 11.0
    assert c.post("/api/hardware/action", json=body, headers=h).status_code == 200


def test_hardware_not_set_up_is_reported_not_crashed(tmp_path):
    def broken():
        raise ValueError("Pi host is not configured.")
    c, h, pi, log, _ = make(tmp_path, loader=broken)
    d = c.get("/api/hardware", headers=h).json()
    assert d["configured"] is False and "not configured" in d["message"] and "led_1" in d["allowed"]
    assert c.post("/api/hardware/action", json={"device": "led_1", "action": "on"}, headers=h).status_code == 503
    assert c.post("/api/hardware/safe-off", headers=h).status_code == 503
    assert log.count() == 0


def test_a_broken_activity_log_never_fails_the_change(tmp_path, monkeypatch):
    c, h, pi, log, db = make(tmp_path)
    monkeypatch.setattr(log, "add", lambda e: (_ for _ in ()).throw(sqlite3.OperationalError("locked")))
    assert c.post("/api/commands", json=PARTY, headers=h).status_code == 201
    assert c.post("/api/hardware/action", json={"device": "led_1", "action": "on"}, headers=h).status_code == 200
    assert c.get("/api/commands", headers=h).json()["count"] == 1


def test_pi_client_is_closed_when_the_server_stops(tmp_path):
    class Fake:
        closed = False

        async def aclose(self):
            Fake.closed = True
    s = load_settings(tmp_path / "none.yaml", env={"HEYCOLE_DASHBOARD_PASSWORD": PW, "HEYCOLE_DASHBOARD_SECRET": "s" * 32})
    app = create_app(s, activity=ActivityLog(tmp_path / "a.db"), commands_path=tmp_path / "c.db",
                     interpreter_config=CFG, hardware=Fake())
    with TestClient(app):                  # entering runs startup, leaving runs shutdown
        assert Fake.closed is False
    assert Fake.closed is True
