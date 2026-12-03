"""Remove the wake phrase from the start of a transcript: "Hey Cole, turn on the light" -> "turn on the light".

Whisper may spell the name differently ("coal", "kohl"), so the accepted spellings come from
asr.wake_phrase_names. Only a phrase at the very start is removed.
"""
from __future__ import annotations

import re
from typing import Iterable

GREETINGS = ("hey", "hay", "hi", "hello", "ok", "okay", "okey")


def strip_wake_phrase(text: str, names: Iterable[str]) -> str:
    names = sorted({n.strip().lower() for n in names if n.strip()}, key=len, reverse=True)
    if not names:
        return text.strip()
    alt = "|".join(re.escape(n) for n in names)
    greet = "|".join(GREETINGS)
    with_greeting = re.compile(rf"^\W*(?:{greet})\b[\W_]*(?:{alt})\b[\W_]*", re.IGNORECASE)
    # Part 16: the model sometimes writes greeting + name as ONE word ("HECOL", "Hekohl", "FECOL")
    fused = re.compile(rf"^\W*(?:hey|hay|hei|hai|he|fe|ha|hi)(?:{alt})\b[\W_]*", re.IGNORECASE)
    name_then_punct = re.compile(rf"^\W*(?:{alt})\b\s*[,.:;!?-]+\s*", re.IGNORECASE)
    for pat in (with_greeting, fused, name_then_punct):
        m = pat.match(text)
        if m:
            return text[m.end():].strip()
    return text.strip()
