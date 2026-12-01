# Part 11A - Event bus and activity log

Applied by `patch_11a_pc_activity.mjs`. PC only. No network, no Pi, no web server yet.

Cole now has an internal "message board". Parts of the program post small events (`wake`, `heard`,
`action`, `error` ...); other parts listen. The activity log listens and saves them to `data/activity.db`
so the dashboard (11B onward) can show history.

```python
from app.activity import EventBus, ActivityLog
bus = EventBus(); log = ActivityLog(); log.attach(bus)
bus.publish("heard", text="party mode")
log.recent(10)          # newest first
```

## Rules (all tested)
- Only known event types are accepted: idle, wake, verified, heard, thinking, action, speaking, learned, settings, voice, error.
- Event data is trimmed (300 characters per text, 20 items per list) and never holds audio.
- A broken listener is dropped; it can never stop Cole from answering.
- The log keeps the newest 1000 rows and pages with `before_id`.
- A damaged row is shown empty instead of crashing.
- Tests use a temporary database, never your real `activity.db`.

## Check it
```powershell
cd pc
pytest -q tests/test_activity.py
pytest -q
```
Nothing is wired into the interpreter yet; that happens in 11D.
