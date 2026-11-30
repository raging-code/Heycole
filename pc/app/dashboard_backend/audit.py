"""Record what the dashboard did, in the same activity history the voice loop uses (Part 11E).

Every change made from the dashboard (a command added, a hardware test sent ...) becomes one event in
activity.db, so it shows in the history and, through the live socket (11D), on every open dashboard.
Recording can NEVER fail a request: if the history cannot be written, the change itself still stands.
"""
from typing import Any, Callable

from ..activity import ActivityLog, EventBus


def record(get_log: Callable[[], ActivityLog], type: str, **data: Any) -> bool:
    """Save one event. Returns False (and raises nothing) if it could not be saved."""
    try:
        event = EventBus().publish(type, source="dashboard", **data)   # the bus checks the type and trims the data
        get_log().add(event)
        return True
    except Exception:
        return False
