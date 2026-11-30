"""Event bus + activity history (Part 11A).

    from app.activity import EventBus, ActivityLog
    bus = EventBus()
    log = ActivityLog()
    log.attach(bus)                      # every event is now saved to activity.db
    bus.publish("heard", text="party mode")
    log.recent(10)                       # newest first

Nothing here touches the network or the Pi. The dashboard (11B onward) reads from these.
The voice loop reports through `Reporter` (11D); the dashboard server tails activity.db to go live.
"""
from .events import EVENT_TYPES, Event, EventBus, EventError
from .log import ActivityLog, default_db_path
from .reporter import Reporter

__all__ = ["EVENT_TYPES", "Event", "EventBus", "EventError", "ActivityLog", "Reporter", "default_db_path"]
