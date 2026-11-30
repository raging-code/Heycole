import numpy as np
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from app.activity import ActivityLog, EventBus  # noqa: E402
from app.commands import CommandStore  # noqa: E402
from app.dashboard_backend.app import create_app  # noqa: E402
from app.dashboard_backend.settings import load_settings  # noqa: E402
from app.verification.config import VerificationConfig  # noqa: E402
from app.verification.store import VoiceAuthStore  # noqa: E402

PW = "open sesame 1"


def make(tmp_path, activity=None, cfg=None, with_commands=True, bus=None):
    s = load_settings(tmp_path / "none.yaml", env={"HEYCOLE_DASHBOARD_PASSWORD": PW,
                                                   "HEYCOLE_DASHBOARD_SECRET": "s" * 32})
    db = tmp_path / "cmds.db"
    if with_commands:
        st = CommandStore(db)
        st.save("party mode", "party mode", [{"device": "all_leds", "action": "blink_all"},
                                             {"device": "buzzer", "action": "beep"}])
        st.save("lights out", "lights out", [{"device": "all_leds", "action": "all_off"}])
        st.mark_used("party mode"); st.mark_used("party mode")
        st.close()
    cfg = cfg or VerificationConfig(model_dir=str(tmp_path / "model"), voice_auth_db=str(tmp_path / "va.db"))
    c = TestClient(create_app(s, bus=bus, activity=activity, commands_path=db, verification_config=cfg))
    tok = c.post("/api/login", json={"password": PW}).json()["token"]
    return c, {"Authorization": "Bearer " + tok}


@pytest.fixture
def log(tmp_path):
    lg = ActivityLog(tmp_path / "act.db")
    yield lg
    lg.close()


def fill(log, n=5):
    bus = EventBus(); log.attach(bus)
    types = ["wake", "heard", "thinking", "action", "error"]
    for i in range(n):
        bus.publish(types[i % len(types)], text=f"e{i}")
    return bus


@pytest.mark.parametrize("path", ["/api/status", "/api/commands", "/api/verification", "/api/activity"])
def test_every_read_endpoint_needs_login(tmp_path, log, path):
    c, h = make(tmp_path, log)
    assert c.get(path).status_code == 401
    assert c.get(path, headers={"Authorization": "Bearer junk"}).status_code == 401
    assert c.get(path, headers=h).status_code == 200


def test_commands_lists_what_was_learned(tmp_path, log):
    c, h = make(tmp_path, log)
    d = c.get("/api/commands", headers=h).json()
    assert d["count"] == 2
    party = next(i for i in d["items"] if i["phrase"] == "party mode")
    assert party["use_count"] == 2
    assert party["actions"] == [{"device": "all_leds", "action": "blink_all"}, {"device": "buzzer", "action": "beep"}]


def test_commands_empty_when_nothing_learned(tmp_path, log):
    c, h = make(tmp_path, log, with_commands=False)
    assert c.get("/api/commands", headers=h).json() == {"count": 0, "items": []}


def test_activity_newest_first_and_paging(tmp_path, log):
    fill(log, 5)
    c, h = make(tmp_path, log)
    a = c.get("/api/activity?limit=2", headers=h).json()
    assert [i["data"]["text"] for i in a["items"]] == ["e4", "e3"]
    assert a["next_before_id"] == a["items"][-1]["id"]
    b = c.get(f"/api/activity?limit=10&before_id={a['next_before_id']}", headers=h).json()
    assert [i["data"]["text"] for i in b["items"]] == ["e2", "e1", "e0"]
    assert b["next_before_id"] is None


def test_activity_filter_by_type(tmp_path, log):
    fill(log, 10)
    c, h = make(tmp_path, log)
    items = c.get("/api/activity?type=error", headers=h).json()["items"]
    assert len(items) == 2 and all(i["type"] == "error" for i in items)


def test_activity_rejects_bad_input(tmp_path, log):
    c, h = make(tmp_path, log)
    assert c.get("/api/activity?type=nonsense", headers=h).status_code == 400
    assert c.get("/api/activity?limit=0", headers=h).status_code == 422
    assert c.get("/api/activity?limit=100000", headers=h).status_code == 422
    assert c.get("/api/activity?before_id=abc", headers=h).status_code == 422
    assert c.get("/api/activity?type=" + "x" * 100, headers=h).status_code == 422


def test_verification_not_enrolled(tmp_path, log):
    c, h = make(tmp_path, log)
    v = c.get("/api/verification", headers=h).json()
    assert v["configured"] and not v["enrolled"] and not v["model_downloaded"] and v["samples"] == 0
    assert v["acceptance_threshold"] == 0.70


def test_verification_enrolled_never_leaks_the_voiceprint(tmp_path, log):
    cfg = VerificationConfig(model_dir=str(tmp_path / "model"), voice_auth_db=str(tmp_path / "va.db"))
    rng = np.random.default_rng(1)
    VoiceAuthStore(cfg.voice_auth_db).save_enrollment([rng.normal(size=8).astype("f4") for _ in range(3)], [2.0] * 3, "m1")
    c, h = make(tmp_path, log, cfg=cfg)
    v = c.get("/api/verification", headers=h).json()
    assert v["enrolled"] and v["samples"] == 3 and v["enrolled_at"]
    text = c.get("/api/verification", headers=h).text
    assert "embedding" not in text and "centroid" not in text and str(tmp_path) not in text


def test_verification_damaged_voiceprint_is_reported_not_crashed(tmp_path, log):
    cfg = VerificationConfig(model_dir=str(tmp_path / "model"), voice_auth_db=str(tmp_path / "va.db"))
    (tmp_path / "va.db").write_bytes(b"this is not a database")
    c, h = make(tmp_path, log, cfg=cfg)
    r = c.get("/api/verification", headers=h)
    assert r.status_code == 200 and r.json()["error"] and not r.json()["enrolled"]


def test_status_summary(tmp_path, log):
    bus = fill(log, 3)
    c, h = make(tmp_path, log, bus=bus)
    s = c.get("/api/status", headers=h).json()
    assert s["ok"] and s["commands"] == 2 and s["activity_events"] == 3
    assert s["last_event"]["data"]["text"] == "e2" and s["live"] is True
    assert s["verification"]["enrolled"] is False and "acceptance_threshold" not in s["verification"]


def test_status_with_empty_history(tmp_path, log):
    c, h = make(tmp_path, log, with_commands=False)
    s = c.get("/api/status", headers=h).json()
    assert s["last_event"] is None and s["activity_events"] == 0 and s["live"] is False


def test_read_endpoints_are_get_only(tmp_path, log):
    c, h = make(tmp_path, log)
    for path in ["/api/status", "/api/commands", "/api/verification", "/api/activity"]:
        for method in ("post", "put", "delete", "patch"):
            if path == "/api/commands" and method == "post":
                continue                      # adding a command is a write route (11E, see test_dashboard_write.py)
            assert getattr(c, method)(path, headers=h).status_code == 405


def test_api_responses_are_not_cached(tmp_path, log):
    c, h = make(tmp_path, log)
    assert c.get("/api/health").headers["cache-control"] == "no-store"
    assert c.get("/api/commands", headers=h).headers["cache-control"] == "no-store"


def test_broken_system_yaml_does_not_break_the_dashboard(tmp_path, log, monkeypatch):
    bad = tmp_path / "bad.yaml"
    bad.write_text("verification:\n  not_a_real_key: 1\n")
    monkeypatch.setenv("HEYCOLE_SYSTEM_CONFIG", str(bad))
    s = load_settings(tmp_path / "none.yaml", env={"HEYCOLE_DASHBOARD_PASSWORD": PW, "HEYCOLE_DASHBOARD_SECRET": "s" * 32})
    c = TestClient(create_app(s, activity=log, commands_path=tmp_path / "c.db"))
    h = {"Authorization": "Bearer " + c.post("/api/login", json={"password": PW}).json()["token"]}
    assert c.get("/api/verification", headers=h).json()["configured"] is False
    assert c.get("/api/status", headers=h).status_code == 200
