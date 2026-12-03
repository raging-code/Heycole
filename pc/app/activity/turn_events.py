"""Turn the voice loop's moments into dashboard events (Part 11D).

Small helpers called from `python -m app.interpreter listen`. They only read what they are given and call
`Reporter.emit`, which never raises, so none of this can stop Cole from answering.

Event order for one spoken command:
    wake -> verified -> heard -> thinking -> action (or error) -> speaking -> idle
A rejected voice or an unusable recording ends early:  wake -> verified -> idle
"""
from __future__ import annotations

from typing import Any


def _kind(result: Any) -> str:
    k = getattr(result, "kind", None)
    return str(getattr(k, "value", k) or "")


def wake(rep, event: Any) -> None:
    try:
        score = round(float(getattr(event, "score", 0.0)), 3)
    except (TypeError, ValueError):
        score = 0.0
    rep.emit("wake", score=score)


def voice_check(rep, outcome: Any) -> None:
    v = getattr(outcome, "verification", None)
    band = getattr(getattr(v, "band", None), "value", None)
    rep.emit("verified", band=band, outcome=_kind(outcome))


def voice_check_skipped(rep) -> None:
    rep.emit("verified", band="skipped", outcome="command")


def unlocked(rep) -> None:
    rep.emit("unlocked")


def heard(rep, text: str) -> None:
    rep.emit("heard", text=text)
    rep.emit("thinking")


def nothing_usable(rep, reason: Any) -> None:
    rep.emit("error", message=f"nothing usable heard: {reason}")


def result(rep, interpretation: Any, reply: str, dry_run: bool) -> None:
    """Report what happened with the actions. `reply` is what run_turn returned.

    run_turn returns the interpreter's own reply when every action was sent and a different sentence
    (the failure) when one was not, which is how a failure is told apart here.
    """
    if _kind(interpretation) != "action":
        return
    said = getattr(interpretation, "reply", None)
    # run_turn may add a sentence after the interpreter's own reply (e.g. "My safety limit is 10 seconds"): still a success
    if dry_run or reply == said or (said and reply.startswith(said)):
        actions = [{"device": a.device, "action": a.action,
                    **({"duration_seconds": a.duration_seconds} if getattr(a, "duration_seconds", None) else {})}
                   for a in getattr(interpretation, "actions", ())]
        rep.emit("action", actions=actions, text=reply, dry_run=bool(dry_run))
    else:
        rep.emit("error", message=reply)


def speaking(rep, reply: str) -> None:
    rep.emit("speaking", text=reply)


def idle(rep) -> None:
    rep.emit("idle")
