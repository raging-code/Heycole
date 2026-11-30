"""Command learning (Part 8): Cole remembers phrases you teach him.

    You: "Hey Cole, when I say party mode, blink all the lights and beep."
    Cole: "Got it. Party mode means: All lights blinking. Beep."
    You: "Hey Cole, party mode."          -> sends those actions to the Pi
    You: "Hey Cole, forget party mode."
    You: "Hey Cole, what commands do you know?"

    from app.commands import CommandStore, understand
    result = understand("party mode", cfg, CommandStore())

Try from PowerShell (inside pc\\):
    python -m app.commands say "when I say party mode, blink all the lights and beep"
    python -m app.commands say "party mode"
    python -m app.commands list
    python -m app.commands forget "party mode"
"""
from .learner import lookup, parse_teach, phrase_problem, understand
from .store import CommandStore, CommandStoreError, LearnedCommand

__all__ = ["CommandStore", "CommandStoreError", "LearnedCommand", "lookup", "parse_teach", "phrase_problem",
           "understand"]
