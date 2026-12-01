"""Part 11G: voice enrol / recognition-test endpoints (needs FastAPI + httpx, skipped if they are not installed).

The microphone and the speaker model are replaced by the fakes from test_voice_jobs.py, so no audio hardware is used.
"""
import json
import time

import pytest

pytest.importorskip("fastapi")
httpx = pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from app.activity import ActivityLog  # noqa: E402
from app.dashboard_backend.app import create_app  # noqa: E402
from app.dashboard_backend.settings import load_settings  # noqa: E402
from app.hardware_client import HardwareClient  # noqa: E402
from app.interpreter.config import InterpreterConfig  # noqa: E402
from app.verification.config import VerificationConfig  # noqa: E402
from app.verification.store import VoiceAuthStore  # noqa: E402
from tests.test_voice_jobs import OWNER, OWNER_B, STRANGER, FakeEmbedder, FakePipe, utt  # noqa: E402

PW = "open sesame 1"


def make(tmp_path, items=(), model=True, enrolled=False):
    s = load_settings(tmp_path / "none.yaml", env={"HEYCOLE_DASHBOARD_PASSWORD": PW, "HEYCOLE_DASHBOARD_SECRET": "s" * 32})
    log = ActivityLog(tmp_path / "act.db")
    model_dir = tmp_path / "model"
    model_dir.mkdir()
    if model:
        for f in ("hyperparams.yaml", "embedding_model.ckpt"):
            (model_dir / f).write_text("x")
    cfg = VerificationConfig(model_dir=str(model_dir), voice_auth_db=str(tmp_path / "va.db"))
    if enrolled:
        emb = FakeEmbedder()
        VoiceAuthStore(cfg.resolve(cfg.voice_auth_db)).save_enrollment(
            [emb.embed(utt(OWNER_B).audio, 16000)] * 3, [2.0] * 3, emb.model_id)
    hw = HardwareClient("pi.test", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})),
                        retry_attempts=1, backoff_seconds=0)
    app = create_app(s, activity=log, commands_path=tmp_path / "c.db", interpreter_config=InterpreterConfig(),
                     hardware=hw, verification_config=cfg,
                     settings_options=dict(system_db=tmp_path / "system.db"),
                     voice_options=dict(pipeline_factory=lambda ms: FakePipe(items),
                                        embedder_factory=lambda c: FakeEmbedder()))
    c = TestClient(app)
    tok = c.post("/api/login", json={"password": PW}).json()["token"]
    return c, {"Authorization": "Bearer " + tok}, log, cfg, app


def wait_job(c, h, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        job = c.get("/api/voice/job", headers=h).json()["job"]
        if job["status"] != "running":
            return job
        time.sleep(0.02)
    raise AssertionError("the voice job did not finish")


def wait_step(c, h, step):
    for _ in range(500):
        if c.get("/api/voice/job", headers=h).json()["job"].get("step") == step:
            return
        time.sleep(0.01)
    raise AssertionError("job never reached " + step)


def voice_events(log):
    return [e for e in log.recent(50) if e["type"] == "voice"]


ROUTES = [("get", "/api/voice", None), ("post", "/api/voice/enroll", {}), ("post", "/api/voice/test", {}),
          ("get", "/api/voice/job", None), ("post", "/api/voice/job/cancel", None),
          ("post", "/api/voice/clear", {"confirm": "delete voice"})]


@pytest.mark.parametrize("method,path,body", ROUTES)
def test_every_voice_route_needs_login(tmp_path, method, path, body):
    c, h, log, cfg, _ = make(tmp_path, [utt(OWNER)] * 5, enrolled=True)
    kw = {"json": body} if body is not None else {}
    assert getattr(c, method)(path, **kw).status_code == 401
    assert getattr(c, method)(path, headers={"Authorization": "Bearer junk"}, **kw).status_code == 401
    assert voice_events(log) == []
    assert VoiceAuthStore(cfg.resolve(cfg.voice_auth_db)).is_enrolled()          # nothing was deleted or started


def test_state_before_anything_runs(tmp_path):
    c, h, *_ = make(tmp_path)
    r = c.get("/api/voice", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["job"] == {"status": "idle"} and body["voice"]["enrolled"] is False and body["voice"]["model_downloaded"]
    assert "listen" in body["note"]


def test_enrol_end_to_end(tmp_path):
    c, h, log, cfg, _ = make(tmp_path, [utt(OWNER)] * 5)
    r = c.post("/api/voice/enroll", json={}, headers=h)
    assert r.status_code == 200 and r.json()["job"]["kind"] == "enroll"
    job = wait_job(c, h)
    assert job["status"] == "done" and job["saved"] is True and job["report"]["consistent"]
    v = c.get("/api/voice", headers=h).json()["voice"]
    assert v["enrolled"] is True and v["samples"] == 5
    ev = voice_events(log)
    assert any(e["data"].get("status") == "started" for e in ev)
    assert any(e["data"].get("status") == "done" and e["data"].get("saved") is True for e in ev)
    assert all(e["data"].get("change") in ("enroll", "test", "job", "clear") for e in ev)


def test_responses_never_contain_paths_or_audio(tmp_path):
    c, h, log, cfg, _ = make(tmp_path, [utt(OWNER)] * 5)
    texts = [c.get("/api/voice", headers=h).text, c.post("/api/voice/enroll", json={}, headers=h).text]
    wait_job(c, h)
    texts += [c.get("/api/voice/job", headers=h).text, c.get("/api/voice", headers=h).text]
    blob = " ".join(texts) + json.dumps(log.recent(50))
    assert str(tmp_path) not in blob and "va.db" not in blob and "embedding" not in blob.lower()


def test_replacing_an_enrolled_voice_needs_confirmation(tmp_path):
    c, h, log, cfg, _ = make(tmp_path, [utt(OWNER)] * 5, enrolled=True)
    before = VoiceAuthStore(cfg.resolve(cfg.voice_auth_db)).load().enrolled_at
    for body in ({}, {"confirm": "yes"}, {"confirm": ""}):
        r = c.post("/api/voice/enroll", json=body, headers=h)
        assert r.status_code == 400 and "re-enroll" in r.json()["detail"]
    assert c.get("/api/voice/job", headers=h).json()["job"] == {"status": "idle"}
    assert VoiceAuthStore(cfg.resolve(cfg.voice_auth_db)).load().enrolled_at == before
    assert c.post("/api/voice/enroll", json={"confirm": "Re-Enroll"}, headers=h).status_code == 200
    assert wait_job(c, h)["status"] == "done"


def test_enrol_refused_without_the_speaker_model(tmp_path):
    c, h, log, cfg, _ = make(tmp_path, [utt(OWNER)] * 5, model=False)
    r = c.post("/api/voice/enroll", json={}, headers=h)
    assert r.status_code == 409 and "download" in r.json()["detail"]
    assert c.get("/api/voice/job", headers=h).json()["job"] == {"status": "idle"}


def test_test_needs_an_enrolled_voice(tmp_path):
    c, h, *_ = make(tmp_path, [utt(OWNER)])
    r = c.post("/api/voice/test", json={}, headers=h)
    assert r.status_code == 409 and "Enrol" in r.json()["detail"]


def test_recognition_test_end_to_end(tmp_path, monkeypatch):
    import app.voice_jobs.manager as m
    monkeypatch.setattr(m, "TEST_TIMEOUT_S", 0.1)
    c, h, log, cfg, _ = make(tmp_path, [utt(OWNER_B), utt(STRANGER)], enrolled=True)
    before = VoiceAuthStore(cfg.resolve(cfg.voice_auth_db)).load().enrolled_at
    assert c.post("/api/voice/test", json={"attempts": 4}, headers=h).status_code == 200
    job = wait_job(c, h)
    assert job["status"] == "done"
    assert [s["band"] for s in job["samples"]] == ["accepted", "failed"]
    assert job["report"]["attempts"] == 2 and job["report"]["accepted"] == 1
    assert VoiceAuthStore(cfg.resolve(cfg.voice_auth_db)).load().enrolled_at == before     # a test saves nothing
    done = [e for e in voice_events(log) if e["data"].get("status") == "done"][0]
    assert done["data"]["change"] == "test" and done["data"]["attempts"] == 2
    assert "score" not in json.dumps(done)                                                  # scores stay out of the history


@pytest.mark.parametrize("body", [{"attempts": 0}, {"attempts": 11}, {"attempts": "5"}, {"attempts": 2.5},
                                  {"attempts": True}, {"extra": 1}])
def test_bad_test_requests_are_refused(tmp_path, body):
    c, h, *_ = make(tmp_path, [utt(OWNER_B)], enrolled=True)
    assert c.post("/api/voice/test", json=body, headers=h).status_code == 422
    assert c.get("/api/voice/job", headers=h).json()["job"] == {"status": "idle"}


def test_extra_fields_are_refused_on_enrol_and_clear(tmp_path):
    c, h, *_ = make(tmp_path, [utt(OWNER)] * 5)
    assert c.post("/api/voice/enroll", json={"force": True}, headers=h).status_code == 422      # no "save anyway" here
    assert c.post("/api/voice/clear", json={"confirm": "delete voice", "x": 1}, headers=h).status_code == 422


def test_one_job_at_a_time_and_cancel(tmp_path):
    c, h, log, cfg, _ = make(tmp_path, [], enrolled=True)       # a silent microphone: the job waits for you to speak
    before = VoiceAuthStore(cfg.resolve(cfg.voice_auth_db)).load().enrolled_at
    assert c.post("/api/voice/enroll", json={"confirm": "re-enroll"}, headers=h).status_code == 200
    wait_step(c, h, "recording")
    assert c.post("/api/voice/enroll", json={"confirm": "re-enroll"}, headers=h).status_code == 409
    assert c.post("/api/voice/test", json={}, headers=h).status_code == 409
    r = c.post("/api/voice/job/cancel", headers=h)
    assert r.status_code == 200 and r.json()["cancelled"] is True
    assert wait_job(c, h)["status"] == "cancelled"
    assert c.post("/api/voice/job/cancel", headers=h).json()["cancelled"] is False
    assert VoiceAuthStore(cfg.resolve(cfg.voice_auth_db)).load().enrolled_at == before          # old voice untouched


def test_silent_microphone_is_a_failed_job_not_a_crash(tmp_path, monkeypatch):
    import app.voice_jobs.manager as m
    monkeypatch.setattr(m, "SAMPLE_TIMEOUT_S", 0.05)
    c, h, log, cfg, _ = make(tmp_path, [])
    assert c.post("/api/voice/enroll", json={}, headers=h).status_code == 200
    job = wait_job(c, h)
    assert job["status"] == "failed" and "Nothing was heard" in job["message"]
    assert c.get("/api/voice", headers=h).json()["voice"]["enrolled"] is False


def test_clear_needs_the_exact_words_and_touches_only_the_voiceprint(tmp_path):
    c, h, log, cfg, _ = make(tmp_path, [], enrolled=True)
    assert c.post("/api/commands", json={"phrase": "party mode", "actions": [{"device": "all_leds", "action": "blink_all"}]},
                  headers=h).status_code in (200, 201)
    for body in ({"confirm": ""}, {"confirm": "yes"}, {"confirm": "delete"}):
        assert c.post("/api/voice/clear", json=body, headers=h).status_code == 400
    assert c.get("/api/voice", headers=h).json()["voice"]["enrolled"] is True
    r = c.post("/api/voice/clear", json={"confirm": "Delete Voice"}, headers=h)
    assert r.status_code == 200 and r.json()["cleared"] is True and r.json()["voice"]["enrolled"] is False
    assert c.get("/api/commands", headers=h).json()["count"] == 1                               # commands untouched
    assert any(e["data"].get("change") == "clear" for e in voice_events(log))


def test_clear_is_refused_while_a_job_runs(tmp_path):
    c, h, log, cfg, _ = make(tmp_path, [], enrolled=True)
    c.post("/api/voice/enroll", json={"confirm": "re-enroll"}, headers=h)
    wait_step(c, h, "recording")
    assert c.post("/api/voice/clear", json={"confirm": "delete voice"}, headers=h).status_code == 409
    assert VoiceAuthStore(cfg.resolve(cfg.voice_auth_db)).is_enrolled()
    c.post("/api/voice/job/cancel", headers=h)
    wait_job(c, h)


def test_stopping_the_server_stops_a_running_job(tmp_path):
    c, h, log, cfg, app = make(tmp_path, [])
    with c:                                                      # entering/leaving runs the server's start and stop
        c.post("/api/voice/enroll", json={}, headers=h)
        wait_step(c, h, "recording")
        mgr = app.state.voice_jobs
        assert mgr.running()
    assert mgr.running() is False


def test_the_history_summary_of_a_job_is_small():
    from app.dashboard_backend import routes_voice
    assert routes_voice._finish_event({"kind": "enroll", "status": "done", "saved": True, "report": None}) == \
        {"change": "enroll", "status": "done", "saved": True}
