"""Part 11F: settings + diagnostics endpoints (needs FastAPI + httpx, skipped if they are not installed)."""
import pytest

pytest.importorskip("fastapi")
httpx = pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from app.activity import ActivityLog  # noqa: E402
from app.commands import CommandStore  # noqa: E402
from app.dashboard_backend.app import create_app  # noqa: E402
from app.dashboard_backend.settings import load_settings  # noqa: E402
from app.hardware_client import HardwareClient  # noqa: E402
from app.interpreter.config import InterpreterConfig  # noqa: E402
from app.system_settings import SettingsStore, read_overrides  # noqa: E402
from app.tts import load_tts_config  # noqa: E402
from app.verification.config import VerificationConfig  # noqa: E402
from app.wakeword.config import WakeWordConfig  # noqa: E402

PW = "open sesame 1"


class Speech:
    """Stands in for the Windows voice: remembers what it was asked to say, and with which settings."""
    def __init__(self):
        self.said = []

    def factory(self, cfg):
        outer = self

        class One:
            _backend = "pywin32"

            def say(self, text):
                outer.said.append((text, cfg.voice, cfg.rate, cfg.volume, cfg.enabled))
        return One()


class PiStub:
    def __init__(self, mode="ok"):
        self.mode = mode

    def __call__(self, request):
        if self.mode == "down":
            raise httpx.ConnectError("refused")
        return httpx.Response(200, json={"state": {"leds": {}, "buzzer_active": False, "tasks": []}})


def make(tmp_path, pi="ok", voices=None, yaml_text="tts:\n  voice: zira\n  rate: 1\n  volume: 80\n  enabled: true\n",
         loader=None):
    s = load_settings(tmp_path / "none.yaml", env={"HEYCOLE_DASHBOARD_PASSWORD": PW, "HEYCOLE_DASHBOARD_SECRET": "s" * 32})
    log = ActivityLog(tmp_path / "act.db")
    yaml_path = tmp_path / "system.yaml"
    yaml_path.write_text(yaml_text, encoding="utf-8")
    speech = Speech()
    voice_calls = []

    def lister():
        voice_calls.append(1)
        return list(voices or [])
    hw = None if loader else HardwareClient("pi.test", transport=httpx.MockTransport(PiStub(pi)), retry_attempts=1,
                                            backoff_seconds=0)
    app = create_app(
        s, activity=log, commands_path=tmp_path / "c.db", interpreter_config=InterpreterConfig(),
        hardware=hw, hardware_loader=loader,
        verification_config=VerificationConfig(model_dir=str(tmp_path / "model"), voice_auth_db=str(tmp_path / "va.db")),
        settings_options=dict(system_db=tmp_path / "system.db", tts_config_path=yaml_path,
                              wakeword_config=WakeWordConfig(model_path=str(tmp_path / "none.onnx")),
                              voice_lister=lister, speaker_factory=speech.factory))
    c = TestClient(app)
    tok = c.post("/api/login", json={"password": PW}).json()["token"]
    return c, {"Authorization": "Bearer " + tok}, log, speech, voice_calls


def kinds(log):
    return [e["type"] for e in log.recent(50)]


ROUTES = [("get", "/api/settings", None), ("put", "/api/settings/tts", {"rate": 2}),
          ("post", "/api/settings/reset", {"confirm": "reset settings"}), ("get", "/api/tts/voices", None),
          ("post", "/api/tts/test", {}), ("get", "/api/diagnostics", None)]


@pytest.mark.parametrize("method,path,body", ROUTES)
def test_every_settings_route_needs_login(tmp_path, method, path, body):
    c, h, log, speech, _ = make(tmp_path)
    kw = {"json": body} if body is not None else {}
    assert getattr(c, method)(path, **kw).status_code == 401
    assert getattr(c, method)(path, headers={"Authorization": "Bearer junk"}, **kw).status_code == 401
    assert speech.said == [] and log.count() == 0 and read_overrides(tmp_path / "system.db") == {}


# ---------------- read ----------------
def test_settings_shows_values_defaults_and_wakeword_info(tmp_path):
    c, h, *_ = make(tmp_path)
    d = c.get("/api/settings", headers=h).json()
    assert d["tts"]["values"] == {"voice": "zira", "rate": 1, "volume": 80, "enabled": True}
    assert d["tts"]["defaults"] == d["tts"]["values"] and d["tts"]["customised"] == []
    assert d["wakeword"]["phrase"] == "hey cole" and d["wakeword"]["using_placeholder"] is True
    assert "next time" in d["applies"]


def test_nothing_returned_contains_a_file_path(tmp_path):
    c, h, *_ = make(tmp_path)
    for path in ("/api/settings", "/api/diagnostics", "/api/tts/voices"):
        assert str(tmp_path) not in c.get(path, headers=h).text


def test_a_broken_yaml_is_reported_not_a_crash(tmp_path):
    c, h, *_ = make(tmp_path, yaml_text="tts:\n  rate: 99\n")
    r = c.get("/api/settings", headers=h)
    assert r.status_code == 503 and "speech settings" in r.json()["detail"]
    assert c.get("/api/health").status_code == 200


# ---------------- change ----------------
def test_saving_changes_what_is_in_effect_and_is_recorded(tmp_path):
    c, h, log, *_ = make(tmp_path)
    r = c.put("/api/settings/tts", json={"rate": 4, "voice": "david"}, headers=h)
    assert r.status_code == 200
    assert r.json()["tts"]["values"] == {"voice": "david", "rate": 4, "volume": 80, "enabled": True}
    assert r.json()["tts"]["customised"] == ["rate", "voice"]
    assert c.get("/api/settings", headers=h).json()["tts"]["values"]["rate"] == 4
    ev = log.recent(5, type="settings")
    assert len(ev) == 1 and ev[0]["data"]["change"] == "tts" and ev[0]["data"]["keys"] == ["rate", "voice"]


def test_what_the_dashboard_saves_is_what_the_voice_loop_loads(tmp_path):
    c, h, *_ = make(tmp_path)
    c.put("/api/settings/tts", json={"volume": 30, "enabled": False}, headers=h)
    cfg = load_tts_config(tmp_path / "system.yaml", overrides=read_overrides(tmp_path / "system.db"))
    assert (cfg.voice, cfg.rate, cfg.volume, cfg.enabled) == ("zira", 1, 30, False)


def test_null_puts_one_value_back_to_the_yaml_default(tmp_path):
    c, h, *_ = make(tmp_path)
    c.put("/api/settings/tts", json={"rate": 4, "volume": 10}, headers=h)
    r = c.put("/api/settings/tts", json={"rate": None}, headers=h).json()
    assert r["tts"]["values"]["rate"] == 1 and r["tts"]["customised"] == ["volume"]


def test_the_default_windows_voice_can_be_chosen_with_an_empty_name(tmp_path):
    c, h, *_ = make(tmp_path)
    r = c.put("/api/settings/tts", json={"voice": ""}, headers=h).json()
    assert r["tts"]["values"]["voice"] == "" and r["tts"]["customised"] == ["voice"]


@pytest.mark.parametrize("body", [
    {}, {"rate": 11}, {"rate": -11}, {"rate": "3"}, {"rate": True}, {"rate": 1.5}, {"volume": 101}, {"volume": -1},
    {"enabled": "yes"}, {"enabled": 1}, {"voice": "a'; Remove-Item *"}, {"voice": "a$b"}, {"voice": "x" * 90},
    {"engine": "piper"}, {"password": "x"}, {"rate": 2, "volume": 500},
])
def test_bad_values_are_refused_and_nothing_is_saved(tmp_path, body):
    c, h, log, *_ = make(tmp_path)
    r = c.put("/api/settings/tts", json=body, headers=h)
    assert r.status_code in (400, 422)
    assert read_overrides(tmp_path / "system.db") == {} and log.count() == 0


def test_a_setting_change_still_stands_if_the_history_cannot_be_written(tmp_path):
    c, h, log, *_ = make(tmp_path)
    log.close()
    assert c.put("/api/settings/tts", json={"rate": 3}, headers=h).status_code == 200
    assert read_overrides(tmp_path / "system.db") == {"tts.rate": 3}


# ---------------- reset ----------------
def test_reset_needs_the_exact_words_and_touches_settings_only(tmp_path):
    c, h, log, *_ = make(tmp_path)
    cs = CommandStore(tmp_path / "c.db")
    cs.save("party mode", "party mode", [{"device": "all_leds", "action": "blink_all"}])
    cs.close()
    c.put("/api/settings/tts", json={"rate": 4, "volume": 10}, headers=h)
    for bad in ({"confirm": ""}, {"confirm": "yes"}, {"confirm": "reset commands"}):
        assert c.post("/api/settings/reset", json=bad, headers=h).status_code == 400
    assert len(read_overrides(tmp_path / "system.db")) == 2
    r = c.post("/api/settings/reset", json={"confirm": " Reset Settings "}, headers=h)
    assert r.status_code == 200 and r.json()["reset"] == 2
    assert r.json()["tts"]["customised"] == [] and r.json()["tts"]["values"]["rate"] == 1
    assert read_overrides(tmp_path / "system.db") == {}
    cs = CommandStore(tmp_path / "c.db")
    try:
        assert [x.phrase for x in cs.list()] == ["party mode"]          # commands untouched
    finally:
        cs.close()
    assert "settings" in kinds(log)                                        # history untouched, and the reset is in it


# ---------------- speaking voice ----------------
def test_voice_list_comes_from_the_lister_and_is_remembered(tmp_path):
    c, h, _, _, calls = make(tmp_path, voices=["Microsoft Zira Desktop", "Microsoft David Desktop"])
    a = c.get("/api/tts/voices", headers=h).json()
    b = c.get("/api/tts/voices", headers=h).json()
    assert a["voices"] == b["voices"] == ["Microsoft Zira Desktop", "Microsoft David Desktop"]
    assert len(calls) == 1


def test_an_empty_voice_list_is_asked_for_again_next_time(tmp_path):
    c, h, _, _, calls = make(tmp_path, voices=[])
    assert c.get("/api/tts/voices", headers=h).json()["voices"] == []
    c.get("/api/tts/voices", headers=h)
    assert len(calls) == 2


def test_speech_test_uses_the_saved_settings_and_default_text(tmp_path):
    c, h, log, speech, _ = make(tmp_path)
    c.put("/api/settings/tts", json={"rate": 3}, headers=h)
    r = c.post("/api/tts/test", json={}, headers=h)
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["spoke"] is True
    assert speech.said == [("This is Cole. Can you hear me?", "zira", 3, 80, True)]


def test_speech_test_can_try_values_without_saving_them(tmp_path):
    c, h, log, speech, _ = make(tmp_path)
    r = c.post("/api/tts/test", json={"text": "Red light on.", "voice": "david", "rate": -5, "volume": 20}, headers=h)
    assert r.status_code == 200 and r.json()["text"] == "Red light on."
    assert speech.said == [("Red light on.", "david", -5, 20, True)]
    assert read_overrides(tmp_path / "system.db") == {}


def test_speech_test_is_heard_even_if_speech_is_switched_off(tmp_path):
    c, h, log, speech, _ = make(tmp_path)
    c.put("/api/settings/tts", json={"enabled": False}, headers=h)
    c.post("/api/tts/test", json={}, headers=h)
    assert speech.said[0][4] is True


@pytest.mark.parametrize("body", [{"rate": 50}, {"volume": 500}, {"voice": "a'; x"}, {"text": "x" * 121},
                                  {"rate": "fast"}, {"unknown": 1}])
def test_bad_speech_tests_say_nothing(tmp_path, body):
    c, h, log, speech, _ = make(tmp_path)
    assert c.post("/api/tts/test", json=body, headers=h).status_code in (400, 422)
    assert speech.said == []


def test_a_blank_text_falls_back_to_the_default_sentence(tmp_path):
    c, h, log, speech, _ = make(tmp_path)
    c.post("/api/tts/test", json={"text": "   "}, headers=h)
    assert speech.said[0][0] == "This is Cole. Can you hear me?"


# ---------------- diagnostics ----------------
def test_diagnostics_with_the_pi_up(tmp_path):
    c, h, *_ = make(tmp_path, pi="ok")
    CommandStore(tmp_path / "c.db").close()
    SettingsStore(tmp_path / "system.db").close()
    d = c.get("/api/diagnostics", headers=h).json()
    assert d["pi"]["configured"] is True and d["pi"]["healthy"] is True
    assert d["pi"]["link_state"] == "CONNECTED" and isinstance(d["pi"]["latency_ms"], (int, float))
    assert d["databases"]["commands"]["exists"] is True and d["databases"]["system"]["exists"] is True
    assert d["databases"]["voice_auth"] == {"exists": False, "size_bytes": None}
    assert d["models"]["speaker_model_downloaded"] is False
    assert d["models"]["wakeword"]["using_placeholder"] is True
    assert d["pc"]["python"] and d["pc"]["os"]


def test_diagnostics_with_the_pi_down_reports_it_instead_of_failing(tmp_path):
    c, h, *_ = make(tmp_path, pi="down")
    d = c.get("/api/diagnostics", headers=h)
    assert d.status_code == 200
    pi = d.json()["pi"]
    assert pi["configured"] is True and pi["healthy"] is False and pi["latency_ms"] is None
    assert pi["link_state"] == "PI_UNREACHABLE"


def test_diagnostics_when_the_pi_is_not_set_up(tmp_path):
    def loader():
        raise ValueError("Pi host is not configured")
    c, h, *_ = make(tmp_path, loader=loader)
    d = c.get("/api/diagnostics", headers=h)
    assert d.status_code == 200 and d.json()["pi"]["configured"] is False
    assert "not configured" in d.json()["pi"]["error"]
    assert d.json()["databases"]["commands"]["exists"] is False
