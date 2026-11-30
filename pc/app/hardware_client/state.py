"""PC<->Pi link state (Part 3)."""
from enum import Enum


class LinkState(str, Enum):
    UNKNOWN = "UNKNOWN"                # nothing attempted yet
    CONNECTED = "CONNECTED"            # Pi answered normally
    PI_FAULT = "PI_FAULT"              # Pi reachable but reports a GPIO fault (503)
    PI_UNREACHABLE = "PI_UNREACHABLE"  # network failure after retries; hardware commands rejected
