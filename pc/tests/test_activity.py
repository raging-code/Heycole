import threading

import pytest

from app.activity import ActivityLog, Event, EventBus, EventError


def test_publish_delivers_to_subscribers_in_order():
    bus, got = EventBus(), []
    bus.subscribe(got.append)
    bus.publish("wake")
    bus.publish("heard", text="party mode")
    assert [e.type for e in got] == ["wake", "heard"]
    assert got[1].data == {"text": "party mode"}
    assert got[0].id < got[1].id and got[0].ts > 0


def test_unknown_event_type_is_rejected():
    with pytest.raises(EventError):
        EventBus().publish("hack")


def test_unsubscribe_stops_delivery():
    bus, got = EventBus(), []
    off = bus.subscribe(got.append)
    bus.publish("wake")
    off()
    bus.publish("idle")
    assert len(got) == 1 and bus.subscriber_count == 0


def test_failing_subscriber_is_dropped_and_others_still_run():
    bus, got = EventBus(), []

    def bad(_):
        raise RuntimeError("boom")
    bus.subscribe(bad)
    bus.subscribe(got.append)
    bus.publish("wake")          # must not raise
    bus.publish("idle")
    assert len(got) == 2 and bus.subscriber_count == 1


def test_event_data_is_trimmed_and_json_safe():
    bus = EventBus()
    ev = bus.publish("heard", text="x" * 5000, blob=object(), items=list(range(100)))
    assert len(ev.data["text"]) == 300
    assert isinstance(ev.data["blob"], str)
    assert len(ev.data["items"]) == 20


def test_recent_buffer_is_capped():
    bus = EventBus(recent=5)
    for i in range(12):
        bus.publish("heard", text=str(i))
    assert [e.data["text"] for e in bus.recent(50)] == ["7", "8", "9", "10", "11"]
    assert len(bus.recent(2)) == 2


def test_publish_from_many_threads():
    bus, got = EventBus(), []
    bus.subscribe(got.append)
    ts = [threading.Thread(target=lambda: [bus.publish("wake") for _ in range(50)]) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(got) == 200 and len({e.id for e in got}) == 200


def test_log_saves_and_returns_newest_first(tmp_path):
    log = ActivityLog(tmp_path / "a.db")
    bus = EventBus()
    log.attach(bus)
    bus.publish("wake")
    bus.publish("heard", text="party mode")
    rows = log.recent()
    assert [r["type"] for r in rows] == ["heard", "wake"]
    assert rows[0]["data"] == {"text": "party mode"}
    log.close()


def test_log_survives_restart(tmp_path):
    p = tmp_path / "a.db"
    log = ActivityLog(p)
    log.add(Event(type="wake", data={}, ts=1.0, id=1))
    log.close()
    assert ActivityLog(p).count() == 1


def test_log_prunes_to_max_rows(tmp_path):
    log = ActivityLog(tmp_path / "a.db", max_rows=10)
    for i in range(25):
        log.add(Event(type="heard", data={"text": str(i)}, ts=float(i)))
    rows = log.recent(100)
    assert len(rows) == 10 and rows[0]["data"]["text"] == "24" and rows[-1]["data"]["text"] == "15"


def test_log_paging_and_type_filter(tmp_path):
    log = ActivityLog(tmp_path / "a.db")
    for i in range(6):
        log.add(Event(type="heard" if i % 2 else "wake", data={"n": i}, ts=float(i)))
    first = log.recent(limit=2)
    older = log.recent(limit=2, before_id=first[-1]["id"])
    assert [r["data"]["n"] for r in first] == [5, 4]
    assert [r["data"]["n"] for r in older] == [3, 2]
    assert {r["type"] for r in log.recent(type="wake")} == {"wake"}


def test_limit_is_capped_and_clear_works(tmp_path):
    log = ActivityLog(tmp_path / "a.db")
    log.add(Event(type="wake", data={}, ts=1.0))
    assert len(log.recent(limit=10**9)) == 1
    assert log.clear() == 1 and log.count() == 0


def test_damaged_row_does_not_crash(tmp_path):
    log = ActivityLog(tmp_path / "a.db")
    log._db.execute("INSERT INTO activity(ts,type,data) VALUES(1,'wake','{not json')")
    log._db.commit()
    assert log.recent()[0]["data"] == {}


def test_detach_stops_recording(tmp_path):
    log, bus = ActivityLog(tmp_path / "a.db"), EventBus()
    log.attach(bus)
    bus.publish("wake")
    log.detach()
    bus.publish("idle")
    assert log.count() == 1
