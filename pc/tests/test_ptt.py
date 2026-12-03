"""Part 18: hold-to-talk (button signal, recorder, dashboard route). No microphone needed."""
import numpy as np
import pytest

from app.ptt import PttSignal, PushToTalk


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def sig(tmp_path, clock):
    return PttSignal(tmp_path / "ptt", clock=clock)


def frame(v=100):
    return np.full(512, v, dtype=np.int16)


# ---------------------------------------------------------------- the signal
def test_nothing_written_means_not_held(sig):
    assert sig.is_down() is False
    assert sig.listener_ready() is False


def test_down_then_up(sig):
    assert sig.set_down(True)
    assert sig.is_down() is True
    sig.set_down(False)
    assert sig.is_down() is False


def test_a_stale_heartbeat_means_let_go(sig, clock):
    sig.set_down(True)
    clock.t += 1.4
    assert sig.is_down() is True
    clock.t += 0.3                      # 1.7 s without a heartbeat: tab closed / network lost
    assert sig.is_down() is False


def test_unreadable_file_is_no_answer_not_a_release(sig):
    sig.set_down(True)
    (sig.dir / "ptt_down.json").write_text("{half", encoding="utf-8")
    assert sig.is_down() is None


def test_listener_heartbeat(sig, clock):
    sig.beat()
    assert sig.listener_ready() is True
    clock.t += 3.5
    assert sig.listener_ready() is False


def test_unwritable_directory_never_raises(tmp_path, clock):
    (tmp_path / "file").write_text("x", encoding="utf-8")
    s = PttSignal(tmp_path / "file" / "sub", clock=clock)      # a directory cannot be created below a file
    assert s.set_down(True) is False
    assert s.is_down() is not True            # False or None (unreadable), never an invented press
    assert s.listener_ready() is False


# ---------------------------------------------------------------- the recorder
def test_records_only_while_held(sig):
    p = PushToTalk(sig, 16000, 32, pre_roll_ms=0, min_seconds=0.1)
    for i in range(5):
        p.feed(frame(1), i)                      # before the press: not kept
    sig.set_down(True)
    p.tick()
    assert p.holding
    for i in range(5, 15):
        p.feed(frame(2), i)
    sig.set_down(False)
    p.tick()
    assert not p.holding
    u = p.take()
    assert u is not None and u.reason == "ptt" and u.sample_rate == 16000
    assert len(u.audio) == 10 * 512 and set(u.audio.tolist()) == {2}
    assert u.start_frame == 5 and u.end_frame == 14
    assert p.take() is None


def test_pre_roll_catches_the_first_syllable(sig):
    p = PushToTalk(sig, 16000, 32, pre_roll_ms=96, min_seconds=0.1)       # 3 frames
    for i in range(10):
        p.feed(frame(1), i)
    sig.set_down(True)
    p.tick()
    for i in range(10, 20):
        p.feed(frame(2), i)
    sig.set_down(False)
    p.tick()
    u = p.take()
    assert len(u.audio) == (3 + 10) * 512
    assert u.start_frame == 7 and u.end_frame == 19


def test_clear_pre_roll_drops_old_audio(sig):
    p = PushToTalk(sig, 16000, 32, pre_roll_ms=96, min_seconds=0.1)
    for i in range(3):
        p.feed(frame(1), i)
    p.clear_pre_roll()                           # the speaker just played: old frames are not the user's
    sig.set_down(True)
    p.tick()
    for i in range(3, 13):
        p.feed(frame(2), i)
    sig.set_down(False)
    p.tick()
    assert len(p.take().audio) == 10 * 512


def test_a_tap_is_reported_not_recorded(sig):
    p = PushToTalk(sig, 16000, 32, pre_roll_ms=0, min_seconds=0.3)
    sig.set_down(True)
    p.tick()
    for i in range(3):
        p.feed(frame(), i)
    sig.set_down(False)
    p.tick()
    assert p.take() is None
    assert p.take_short() is True
    assert p.take_short() is False


def test_unreadable_signal_keeps_recording(sig):
    p = PushToTalk(sig, 16000, 32, pre_roll_ms=0, min_seconds=0.1)
    sig.set_down(True)
    p.tick()
    for i in range(10):
        p.feed(frame(), i)
    (sig.dir / "ptt_down.json").write_text("{half", encoding="utf-8")
    p.tick()                                     # a half-written file must not end the recording
    assert p.holding


def test_lost_heartbeat_ends_the_recording(sig, clock):
    p = PushToTalk(sig, 16000, 32, pre_roll_ms=0, min_seconds=0.1)
    sig.set_down(True)
    p.tick()
    for i in range(10):
        p.feed(frame(), i)
    clock.t += 2.0                               # the tab was closed with the button down
    p.tick()
    assert not p.holding and p.take() is not None


def test_max_length_cuts_once_and_waits_for_release(sig):
    p = PushToTalk(sig, 16000, 32, max_seconds=0.32, pre_roll_ms=0, min_seconds=0.1)     # 10 frames
    sig.set_down(True)
    p.tick()
    for i in range(12):
        p.feed(frame(), i)
    assert not p.holding
    assert len(p.take().audio) == 10 * 512
    p.tick()                                     # still held: must NOT start a second recording
    assert not p.holding
    sig.set_down(False)
    p.tick()
    sig.set_down(True)
    p.tick()
    assert p.holding                             # a new press works again


def test_on_change_fires(sig):
    seen = []
    p = PushToTalk(sig, 16000, 32, pre_roll_ms=0, min_seconds=0.0, on_change=seen.append)
    sig.set_down(True)
    p.tick()
    p.feed(frame(), 0)
    sig.set_down(False)
    p.tick()
    assert seen == [True, False]


# ---------------------------------------------------------------- the dashboard route
pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from app.dashboard_backend.app import create_app  # noqa: E402
from app.dashboard_backend.settings import load_settings  # noqa: E402

PW = "open sesame 1"


@pytest.fixture
def client(tmp_path, sig):
    s = load_settings(tmp_path / "none.yaml", env={"HEYCOLE_DASHBOARD_PASSWORD": PW, "HEYCOLE_DASHBOARD_SECRET": "s" * 32})
    c = TestClient(create_app(s, commands_path=tmp_path / "c.db", ptt_signal=sig))
    tok = c.post("/api/login", json={"password": PW}).json()["token"]
    c.hdr = {"Authorization": "Bearer " + tok}
    return c


def test_route_needs_the_login(client, sig):
    assert client.get("/api/ptt").status_code == 401
    assert client.post("/api/ptt", json={"down": True}).status_code == 401
    assert sig.is_down() is False


def test_route_sets_the_button_and_reports_ready(client, sig):
    assert client.get("/api/ptt", headers=client.hdr).json() == {"ready": False}
    sig.beat()
    r = client.post("/api/ptt", json={"down": True}, headers=client.hdr)
    assert r.status_code == 200 and r.json() == {"ok": True, "ready": True}
    assert sig.is_down() is True
    client.post("/api/ptt", json={"down": False}, headers=client.hdr)
    assert sig.is_down() is False


@pytest.mark.parametrize("body", [{}, {"down": "yes please"}, {"down": True, "x": 1}, {"down": None}])
def test_route_rejects_bad_bodies(client, body):
    assert client.post("/api/ptt", json=body, headers=client.hdr).status_code == 422
