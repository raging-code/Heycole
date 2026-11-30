"""Pydantic model + validator for hardware actions (Part 3).

The AI may only PROPOSE an action. Whatever it produces (a dict, JSON text)
goes through validate_action() before anything is sent to the Pi. The Pi then
re-validates independently (belt and suspenders, plan Section 7.2).
"""
from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from .allowlist import ALLOWLIST


class ActionValidationError(ValueError):
    """Raised when a proposed action is not in the allowlist."""


class HardwareAction(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    device: str
    action: str

    @model_validator(mode="after")
    def _check_allowlist(self):
        if self.device not in ALLOWLIST:
            raise ValueError(f"unknown device {self.device!r}")
        if self.action not in ALLOWLIST[self.device]:
            raise ValueError(f"action {self.action!r} is not allowed for {self.device!r}")
        return self


def validate_action(proposed: Any) -> HardwareAction:
    """Accept a dict, a JSON string, or a HardwareAction; return a validated action.

    Raises ActionValidationError with a short human-readable reason.
    Strings are normalised (strip + lowercase) so "LED_1 " == "led_1".
    """
    if isinstance(proposed, HardwareAction):
        return proposed
    if isinstance(proposed, (str, bytes)):
        try:
            proposed = json.loads(proposed)
        except json.JSONDecodeError as exc:
            raise ActionValidationError(f"not valid JSON: {exc.msg}") from exc
    if not isinstance(proposed, dict):
        raise ActionValidationError("action must be an object with 'device' and 'action'")
    cleaned = {
        k: (v.strip().lower() if isinstance(v, str) else v) for k, v in proposed.items()
    }
    try:
        return HardwareAction(**cleaned)
    except ValidationError as exc:
        first = exc.errors()[0]
        reason = first["msg"].removeprefix("Value error, ")
        if first["type"] == "missing":
            reason = f"missing field {first['loc'][0]!r}"
        elif first["type"] == "extra_forbidden":
            reason = f"unexpected field {first['loc'][0]!r}"
        raise ActionValidationError(reason) from exc


def describe_allowed_actions() -> str:
    """Compact text listing for LLM prompts (used in Part 9)."""
    return "\n".join(f"{d}: {', '.join(sorted(a))}" for d, a in ALLOWLIST.items())
