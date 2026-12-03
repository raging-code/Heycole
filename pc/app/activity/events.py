"""In-process event bus (Part 11A).

The interpreter publishes small events (wake, heard, action ...). Anything can subscribe: the activity
log now, the dashboard WebSocket later. Publishing never raises and never blocks on a subscriber, so a
broken dashboard can never stop Cole from answering. Events carry text only, never audio.
"""
from __future__ import annotations

import itertools
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, List, Optional

EVENT_TYPES = frozenset({
    "idle",        # back to waiting for the wake word
    "unlocked",    # the admin password unlocked Cole (Part 21)
    "wake",        # wake word heard
    "verified",    # speaker check result (data: band)
    "heard",       # what Whisper transcribed (data: text)
    "thinking",    # working out what to do
    "action",      # actions sent to the Pi (data: actions, text)
    "speaking",    # Cole is talking (data: text)
    "learned",     # a command was taught / forgotten
    "settings",    # a dashboard setting was changed (data: change, keys)
    "voice",       # the owner voice was enrolled / tested / deleted from the dashboard (data: change, status)
    "error",       # something failed (data: message)
})
MAX_TEXT = 300
MAX_ITEMS = 20
RECENT_KEEP = 200


class EventError(ValueError):
    pass


def _clean(value: Any, depth: int = 0) -> Any:
    """Keep event data small and JSON-safe: short strings, shallow lists/dicts, no objects."""
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    if isinstance(value, str):
        return value[:MAX_TEXT]
    if depth >= 3:
        return str(value)[:MAX_TEXT]
    if isinstance(value, (list, tuple)):
        return [_clean(v, depth + 1) for v in list(value)[:MAX_ITEMS]]
    if isinstance(value, dict):
        return {str(k)[:40]: _clean(v, depth + 1) for k, v in list(value.items())[:MAX_ITEMS]}
    return str(value)[:MAX_TEXT]


@dataclass(frozen=True)
class Event:
    type: str
    data: Dict[str, Any] = field(default_factory=dict)
    ts: float = 0.0
    id: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "ts": self.ts, "type": self.type, "data": self.data}


class EventBus:
    def __init__(self, recent: int = RECENT_KEEP):
        self._lock = threading.Lock()
        self._subs: Dict[int, Callable[[Event], None]] = {}
        self._ids = itertools.count(1)
        self._sub_ids = itertools.count(1)
        self._recent: Deque[Event] = deque(maxlen=recent)

    def subscribe(self, callback: Callable[[Event], None]) -> Callable[[], None]:
        """Register a callback. Returns a function that removes it again."""
        with self._lock:
            sid = next(self._sub_ids)
            self._subs[sid] = callback

        def unsubscribe() -> None:
            with self._lock:
                self._subs.pop(sid, None)
        return unsubscribe

    def publish(self, type: str, **data: Any) -> Optional[Event]:
        """Publish an event. Unknown types are rejected; a failing subscriber is dropped, not raised."""
        if type not in EVENT_TYPES:
            raise EventError(f"unknown event type: {type!r}")
        with self._lock:
            ev = Event(type=type, data=_clean(data), ts=time.time(), id=next(self._ids))
            self._recent.append(ev)
            subs = list(self._subs.items())
        for sid, cb in subs:
            try:
                cb(ev)
            except Exception:
                with self._lock:
                    self._subs.pop(sid, None)
        return ev

    def recent(self, limit: int = 50) -> List[Event]:
        with self._lock:
            items = list(self._recent)
        return items[-max(0, int(limit)):] if limit else []

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subs)
