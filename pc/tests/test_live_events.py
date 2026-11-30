"""Part 11D: live events. The parts that need no web framework (these run without FastAPI)."""
import enum
import json
import sqlite3
import time
from types import SimpleNamespace

import pytest

from app.activity import ActivityLog, Event, EventBus, Reporter, turn_events as te
from app.dashboard_backend.auth import TokenSigner
from app.dashboard_backend.live import MAX_REPLAY, EventTail, WSAuthError, parse_auth

SECRET = b"s" * 32


class K(str, enum.Enum):          # same values as app.interpreter.Kind, without needing pydantic
    ACTION = "action"
    STATUS = "status"
    UNKNOWN = "unknown"


def act(kind=K.ACTION, reply="Red light on.", actions=(("led_1", "on"),)):
    return SimpleNamespace(kind=kind, reply=reply,
                           actions=tuple(SimpleNamespace(device=d, action=a) for d, a in actions))


# ---------------- ActivityLog additions ----------------
def test_since_returns_only_newer_events_oldest_first(tmp_path):
    log = ActivityLog(tmp_path / "a.db")
    bus = EventBus(); log.attach(bus)
    for i in range(5):
        bus.publish("heard", text=str(i))
    assert log.last_id() == 5
    rows = log.since(2)
    assert [r["id"] for r in rows] == [3, 4, 5]
    assert [r["data"]["text"] for r in rows] == ["2", "3", "4"]
    assert log.since(5) == [] and len(log.since(0, limit=2)) == 2
    log.close()


def test_last_id_of_empty_log_is_zero(tmp_path):
    log = ActivityLog(tmp_path / "a.db")
    assert log.last_id() == 0 and log.since(0) == []
    log.close()


def test_file_database_uses_wal_so_two_programs_can_share_it(tmp_path):
    path = tmp_path / "shared.db"
    voice, dash = ActivityLog(path), ActivityLog(path)       # two connections, like two programs
    mode = sqlite3.connect(str(path)).execute("PRAGMA journal_mode").fetchone()[0]
    assert mode.lower() == "wal"
    bus = EventBus(); voice.attach(bus)
    bus.publish("wake", score=0.9)
    assert [r["type"] for r in dash.since(0)] == ["wake"]    # the other connection sees it at once
    bus.publish("heard", text="hi")
    assert dash.last_id() == 2
    voice.close(); dash.close()


# ---------------- Reporter ----------------
def test_reporter_saves_events_to_the_database(tmp_path):
    rep = Reporter.open(tmp_path / "r.db")
    assert rep.enabled
    rep.emit("heard", text="party mode")
    rep.emit("idle")
    rows = ActivityLog(tmp_path / "r.db").recent()
    assert [r["type"] for r in rows] == ["idle", "heard"]
    rep.close()


def test_disabled_reporter_does_nothing_and_never_raises():
    rep = Reporter.disabled()
    assert not rep.enabled
    assert rep.emit("heard", text="x") is None
    rep.close()


def test_emit_never_raises_for_a_bad_event_type(tmp_path):
    rep = Reporter.open(tmp_path / "r.db")
    assert rep.emit("not-a-real-type") is None
    assert rep.dropped == 1
    rep.emit("idle")                                         # still works afterwards
    assert rep.log.count() == 1
    rep.close()


def test_a_failed_save_does_not_turn_reporting_off(tmp_path):
    rep = Reporter.open(tmp_path / "r.db")
    real_add, state = rep.log.add, {"fail": True}

    def flaky(event):
        if state["fail"]:
            raise sqlite3.OperationalError("database is locked")
        real_add(event)
    rep.log.add = flaky
    rep.emit("wake")                                         # lost, but must not raise
    state["fail"] = False
    rep.emit("heard", text="after")                          # reporting still alive
    assert rep.dropped == 1
    assert [r["type"] for r in rep.log.recent()] == ["heard"]
    rep.close()


def test_open_falls_back_to_off_when_the_database_cannot_be_made(tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a folder")
    msgs = []
    rep = Reporter.open(blocker / "sub" / "x.db", warn=msgs.append)
    assert not rep.enabled and msgs and "off" in msgs[0]
    assert rep.emit("wake") is None


# ---------------- EventTail ----------------
def test_tail_starts_at_now_and_returns_only_new_events(tmp_path):
    log = ActivityLog(tmp_path / "t.db")
    bus = EventBus(); log.attach(bus)
    bus.publish("wake")
    tail = EventTail(log)
    assert tail.poll() == []                                 # nothing new yet: old events are not replayed
    bus.publish("heard", text="a"); bus.publish("action", text="b")
    assert [e["type"] for e in tail.poll()] == ["heard", "action"]
    assert tail.poll() == []
    log.close()


def test_tail_backlog_is_oldest_first_and_does_not_repeat(tmp_path):
    log = ActivityLog(tmp_path / "t.db")
    bus = EventBus(); log.attach(bus)
    for i in range(6):
        bus.publish("heard", text=str(i))
    tail = EventTail(log)
    back = tail.backlog(3)
    assert [e["data"]["text"] for e in back] == ["3", "4", "5"]
    assert tail.poll() == []
    assert tail.backlog(0) == []
    log.close()


def test_tail_batches_large_bursts_in_order(tmp_path):
    log = ActivityLog(tmp_path / "t.db")
    bus = EventBus(); log.attach(bus)
    tail = EventTail(log, batch=4)
    for i in range(10):
        bus.publish("heard", text=str(i))
    got = []
    while True:
        rows = tail.poll()
        if not rows:
            break
        got += [r["data"]["text"] for r in rows]
    assert got == [str(i) for i in range(10)]
    log.close()


def test_tail_recovers_when_the_database_is_cleared(tmp_path):
    log = ActivityLog(tmp_path / "t.db")
    bus = EventBus(); log.attach(bus)
    for _ in range(3):
        bus.publish("wake")
    tail = EventTail(log, start_after=3)
    log.clear()
    log._db.execute("DELETE FROM sqlite_sequence")           # a brand new database starts counting at 1 again
    log._db.commit()
    assert tail.poll() == []
    bus.publish("heard", text="fresh")
    assert [e["type"] for e in tail.poll()] == ["heard"]
    log.close()


# ---------------- WebSocket first message ----------------
def good_token(ttl=3600):
    return TokenSigner(SECRET, ttl).issue("owner")


def msg(**kw):
    return json.dumps({"type": "auth", **kw})


def test_parse_auth_accepts_a_good_token():
    payload, replay = parse_auth(msg(token=good_token(), replay=20), TokenSigner(SECRET))
    assert payload["sub"] == "owner" and replay == 20


def test_parse_auth_replay_defaults_and_is_clamped():
    s = TokenSigner(SECRET)
    assert parse_auth(msg(token=good_token()), s)[1] == 0
    assert parse_auth(msg(token=good_token(), replay=99999), s)[1] == MAX_REPLAY
    assert parse_auth(msg(token=good_token(), replay=-5), s)[1] == 0
    assert parse_auth(msg(token=good_token(), replay=True), s)[1] == 0
    assert parse_auth(msg(token=good_token(), replay="20"), s)[1] == 0


@pytest.mark.parametrize("raw", [
    "", "not json", "[]", "null", "{}", '{"type":"hello"}',
    '{"type":"auth"}', '{"type":"auth","token":123}', '{"type":"auth","token":"junk"}',
    '{"type":"auth","token":"a.b"}',
])
def test_parse_auth_rejects_everything_else(raw):
    with pytest.raises(WSAuthError):
        parse_auth(raw, TokenSigner(SECRET))


def test_parse_auth_rejects_an_expired_token_a_token_from_another_secret_and_huge_input():
    s = TokenSigner(SECRET)
    with pytest.raises(WSAuthError):
        parse_auth(msg(token=good_token(ttl=-10)), s)
    with pytest.raises(WSAuthError):
        parse_auth(msg(token=TokenSigner(b"x" * 32).issue("owner")), s)
    with pytest.raises(WSAuthError):
        parse_auth(msg(token=good_token(), pad="x" * 5000), s)
    with pytest.raises(WSAuthError):
        parse_auth(None, s)


# ---------------- what the voice loop reports ----------------
def seen(rep):
    return [(e["type"], e["data"]) for e in reversed(rep.log.recent(50))]


def fresh(tmp_path):
    return Reporter.open(tmp_path / "v.db")


def test_a_successful_command_reports_the_whole_turn_in_order(tmp_path):
    rep = fresh(tmp_path)
    r = act()
    te.wake(rep, SimpleNamespace(score=0.91234))
    te.voice_check(rep, SimpleNamespace(kind=SimpleNamespace(value="command"),
                                        verification=SimpleNamespace(band=SimpleNamespace(value="accepted"))))
    te.heard(rep, "turn on the red light")
    te.result(rep, r, r.reply, dry_run=False)
    te.speaking(rep, r.reply)
    te.idle(rep)
    types = [t for t, _ in seen(rep)]
    assert types == ["wake", "verified", "heard", "thinking", "action", "speaking", "idle"]
    d = dict(seen(rep))
    assert d["wake"] == {"score": 0.912}
    assert d["verified"] == {"band": "accepted", "outcome": "command"}
    assert d["action"] == {"actions": [{"device": "led_1", "action": "on"}], "text": "Red light on.", "dry_run": False}
    rep.close()


def test_a_failed_send_is_reported_as_an_error_not_as_an_action(tmp_path):
    rep = fresh(tmp_path)
    te.result(rep, act(), "I can't reach the hardware controller right now.", dry_run=False)
    assert seen(rep) == [("error", {"message": "I can't reach the hardware controller right now."})]
    rep.close()


def test_a_dry_run_is_reported_as_an_action_marked_dry_run(tmp_path):
    rep = fresh(tmp_path)
    r = act()
    te.result(rep, r, r.reply, dry_run=True)
    (t, d), = seen(rep)
    assert t == "action" and d["dry_run"] is True
    rep.close()


def test_status_and_unknown_requests_report_no_action(tmp_path):
    rep = fresh(tmp_path)
    te.result(rep, act(kind=K.STATUS, reply="Checking.", actions=()), "Red light is on.", dry_run=False)
    te.result(rep, act(kind=K.UNKNOWN, reply="Sorry.", actions=()), "Sorry.", dry_run=False)
    assert seen(rep) == []
    rep.close()


def test_a_rejected_voice_is_reported_without_any_text(tmp_path):
    rep = fresh(tmp_path)
    te.wake(rep, SimpleNamespace(score=0.8))
    te.voice_check(rep, SimpleNamespace(kind=SimpleNamespace(value="rejected"),
                                        verification=SimpleNamespace(band=SimpleNamespace(value="failed"))))
    te.idle(rep)
    assert [t for t, _ in seen(rep)] == ["wake", "verified", "idle"]
    assert dict(seen(rep))["verified"] == {"band": "failed", "outcome": "rejected"}
    rep.close()


def test_skipped_voice_check_and_unusable_audio(tmp_path):
    rep = fresh(tmp_path)
    te.voice_check_skipped(rep)
    te.nothing_usable(rep, "too quiet")
    assert seen(rep) == [("verified", {"band": "skipped", "outcome": "command"}),
                         ("error", {"message": "nothing usable heard: too quiet"})]
    rep.close()


def test_helpers_never_raise_on_odd_input(tmp_path):
    rep = fresh(tmp_path)
    te.wake(rep, SimpleNamespace(score="not a number"))
    te.wake(rep, object())
    te.voice_check(rep, object())
    te.result(rep, object(), "x", dry_run=False)
    te.result(rep, None, "x", dry_run=True)
    rep.close()
    te.heard(rep, "after close")                              # a closed reporter is simply off


def test_reporting_costs_the_voice_loop_almost_nothing(tmp_path):
    rep = fresh(tmp_path)
    t0 = time.perf_counter()
    for _ in range(100):
        rep.emit("heard", text="party mode")
    assert (time.perf_counter() - t0) / 100 < 0.05            # far under 50 ms per event
    rep.close()


def test_listen_command_wires_in_the_reporter():
    """cmd_listen needs a microphone, so check the wiring by reading the source."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "app" / "interpreter" / "__main__.py").read_text(encoding="utf-8")
    for needle in ("Reporter.open()", "--no-dashboard", "ev.wake(", "ev.voice_check(", "ev.heard(",
                   "ev.result(", "ev.speaking(", "ev.idle(", "rep.close()"):
        assert needle in src, needle
