"""Carry out an Interpretation: send actions to the Pi, or read its state, and return what to say (patch 09d).

    reply = await run_turn(interpretation, client, cfg)

Rules:
  * ACTION     every action goes through HardwareClient.send() (validated again there). If one fails the
               reply is the failure ("I can't reach the hardware controller right now."), never "Red light on."
               The remaining actions are not sent after a failure.
  * STATUS     asks the Pi (GET /state) and summarises it. If the Pi can't be reached, says so.
  * others     (ambiguous / unknown) nothing is sent; the interpreter's own question or apology is the reply.
"""
from __future__ import annotations

from typing import List

from .config import InterpreterConfig
from .parser import Interpretation, Kind, _spoken_duration


def _join(names: List[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def status_reply(state: dict, cfg: InterpreterConfig) -> str:
    """Spoken summary of the Pi's /state: {'leds': {'led_1': True..}, 'buzzer_active': bool, 'tasks': [...]}."""
    state = state or {}
    leds = state.get("leds") or {}
    tasks = set(state.get("tasks") or [])
    group_blink = "all_leds" in tasks
    blinking = [d for d in sorted(leds) if d in tasks or group_blink]
    solid = [d for d in sorted(leds) if leds[d] and d not in blinking]

    def names(devs):
        return [cfg.spoken_name(d).capitalize() if i == 0 else cfg.spoken_name(d) for i, d in enumerate(devs)]

    parts: List[str] = []
    if solid:
        parts.append(f"{_join(names(solid))} {'is' if len(solid) == 1 else 'are'} on.")
    if blinking:
        parts.append(f"{_join(names(blinking))} {'is' if len(blinking) == 1 else 'are'} blinking.")
    if state.get("buzzer_active") or "buzzer" in tasks:
        parts.append("The buzzer is sounding.")
    if not parts:
        return "Everything is off."
    return " ".join(parts)


async def run_turn(result: Interpretation, client, cfg: InterpreterConfig) -> str:
    if result.kind is Kind.ACTION:
        shortened = None
        for action in result.actions:
            payload = {"device": action.device, "action": action.action}
            if action.duration_seconds is not None:
                payload["duration_seconds"] = action.duration_seconds
            res = await client.send(payload)
            if not res.ok:
                return res.spoken_summary()
            if res.clamped and res.duration_seconds:
                shortened = res.duration_seconds
        if shortened:   # the Pi's safety limit is shorter than what was asked: say so instead of confirming a lie
            return f"{result.reply} My safety limit is {_spoken_duration(shortened)}, so it will stop then."
        return result.reply
    if result.kind is Kind.STATUS:
        res = await client.get_state()
        if not res.ok:
            return res.spoken_summary()
        return status_reply(res.pi_state or {}, cfg)
    return result.reply
