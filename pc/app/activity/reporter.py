"""Reporter: what the voice loop uses to tell the dashboard what is happening (Part 11D).

    rep = Reporter.open()          # bus + activity.db; never raises, falls back to "off"
    rep.emit("heard", text="party mode")
    rep.close()

`emit` NEVER raises and never blocks the voice loop for long. If the database is missing, locked or full,
the event is dropped and Cole keeps answering. A failed save does not switch reporting off for good:
the next event tries again.
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from .events import Event, EventBus
from .log import ActivityLog


class Reporter:
    def __init__(self, bus: Optional[EventBus] = None, log: Optional[ActivityLog] = None):
        self.bus = bus
        self.log = log
        self.dropped = 0                       # events that could not be saved (for tests and debugging)
        if bus is not None and log is not None:
            bus.subscribe(self._save)

    @classmethod
    def open(cls, path=None, warn: Optional[Callable[[str], None]] = print) -> "Reporter":
        try:
            return cls(EventBus(), ActivityLog(path))
        except Exception as exc:               # no dashboard events is better than no voice loop
            if warn:
                warn(f"(dashboard events are off: {str(exc)[:120]})")
            return cls()

    @classmethod
    def disabled(cls) -> "Reporter":
        return cls()

    @property
    def enabled(self) -> bool:
        return self.bus is not None

    def _save(self, event: Event) -> None:
        # The bus drops a subscriber that raises, so swallow save errors here and keep listening.
        try:
            self.log.add(event)
        except Exception:
            self.dropped += 1

    def emit(self, type: str, **data: Any) -> Optional[Event]:
        if self.bus is None:
            return None
        try:
            return self.bus.publish(type, **data)
        except Exception:
            self.dropped += 1
            return None

    def close(self) -> None:
        try:
            if self.log is not None:
                self.log.close()
        except Exception:
            pass
        self.bus = self.log = None
