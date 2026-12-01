"""Tagalog / Taglish command words -> the English words the interpreter already understands (Part 13b).

    "Pailawin mo nga yung red LED."      -> "turn on red led"
    "Patayin mo ang lahat ng ilaw"       -> "turn off all light"
    "Sindihan mo ang pula at berde"      -> "turn on pula and berde"   (colours are matched in parser.py)

Plain word replacement, no model: it is instant and can only ever produce words the English rules already
handle, so every action still goes through the allowlist. English input passes through unchanged except for
a few Tagalog filler words (po, nga, mo, ...), which are dropped.

The text arrives lower-case with punctuation already turned into spaces ("pa-ilawin" -> "pa ilawin").
"""
from __future__ import annotations

import difflib
import re

# Spoken colour -> English colour (the LED is still chosen by interpreter.led_names).
COLOUR_ALIASES = {
    "pula": "red", "pulang": "red", "pulá": "red",
    "berde": "green", "berdeng": "green", "luntian": "green", "luntiang": "green",
    "dilaw": "yellow", "dilaw na": "yellow",
}

# "Is the red light on?" asked in Tagalog -> an English state question (nothing is switched).
_STATE_QUESTIONS = [
    (re.compile(r"^(?:nakabukas|nakasindi|bukas|nakailaw)\s+ba\s+(.+)$"), r"is \1 on"),
    (re.compile(r"^(?:nakapatay|patay)\s+ba\s+(.+)$"), r"is \1 off"),
    (re.compile(r"\b(?:ano|alin|anong ilaw)(?:\s+ang|\s+yung)?\s+(?:nakabukas|bukas|nakasindi)\b"), "what is on"),
]

# "pakisindihan" = "paki" (please) glued to a verb. Cut it off only when a command verb follows, so that
# "pakislap" (pa + kislap = blink) is left alone.
_PAKI = re.compile(r"\bpaki(?=(?:sindih|ilaw|patay|liwanag|buksan|ibukas|isara|tigil|hinto|andar|tunug|kisap|kislap|kurap))")

# (regex, English). Applied in order. Verbs first, then nouns.
_PHRASES = [
    (r"\bpa ?ilaw(?:in|an)?\b|\bilaw(?:in|an)\b|\bpa ?liwanag(?:in|an)\b|\bliwanagan\b|\bbuksan\b|\bibukas\b"
     r"|\bsindih(?:an|in)\b|\bpasindih(?:an|in)\b|\bipasindi\b|\bpa ?andar(?:in)?\b"
     r"|\bpa?n ?da ?rin\b|\bpa ?and?er ?in\b", "turn on"),     # Part 13f: "panda rin", "pa ander in" (split by Whisper)
    (r"\b(?:pa ?)?(?:pa)?patay(?:in|an)\b|\bi ?patay\b|\bisara\b|\bsarhan\b|\bipasara\b", "turn off"),
    (r"\b(?:pa ?)?(?:kisap|kislap|kurap)(?:in|an)?\b|\b(?:kumisap|kumislap|kumurap|kumikislap|kumukurap)\b", "blink"),
    (r"\b(?:i ?)?tigil(?:an)?\b|\btumigil\b|\b(?:i ?)?hinto\b|\bhuminto\b", "stop"),
    (r"\b(?:pa ?)?tunugin\b|\btumunog\b", "beep"),
    (r"\bsirena\b", "siren"),
    (r"\balarma\b", "alarm"),
    (r"\bbusina\b", "buzzer"),
    (r"\b(?:tapos|pagkatapos)\b", "then"),
    (r"\b(?:at|saka|tsaka|pati)\b", "and"),
    (r"\bilaw\b", "light"),
    (r"\bbawat\b", "every"),
    (r"\blahat\b", "all"),
]
_COMPILED = [(re.compile(rx), to) for rx, to in _PHRASES]

# Words that carry no meaning for a command. Dropped last.
FILLERS = re.compile(
    r"\b(?:paki|pakiusap|po|opo|nga|mo|ninyo|yung|yong|iyong|iyon|yun|yan|ung|ang|ng|nang|mga|naman|lang|na|"
    r"sana|daw|ba|kasi)\b")


# Part 13e: Whisper often misspells a Tagalog verb ("panderin" for "paandarin", "pailawen" for "pailawin").
# A word of 6+ letters that is close (>= 0.8 similar, same first letter) to one of these is read as that verb.
# The result is still just "turn on" / "turn off" / ... so every action still goes through the allowlist.
FUZZY_VERBS = ("pailawin", "pailaw", "sindihan", "pasindihan", "buksan", "liwanagan", "paandarin",
               "patayin", "isara", "ipasara", "pakislap", "pakurap", "itigil", "tumigil")
FUZZY_CUTOFF = 0.8
FUZZY_MIN_LEN = 6


def fix_misheard_verbs(text: str) -> str:
    """Replace near-misses of a Tagalog command verb with the exact verb. Exact words are left alone."""
    out = []
    for w in text.split():
        if len(w) >= FUZZY_MIN_LEN and w not in FUZZY_VERBS and w.isalpha():
            best = max(FUZZY_VERBS, key=lambda f: difflib.SequenceMatcher(None, w, f).ratio())
            if best[0] == w[0] and difflib.SequenceMatcher(None, w, best).ratio() >= FUZZY_CUTOFF:
                w = best
        out.append(w)
    return " ".join(out)


def to_english(text: str) -> str:
    """Rewrite Tagalog command words as English. `text` is lower-case, punctuation already removed."""
    t = fix_misheard_verbs(_PAKI.sub(" ", text))
    for rx, to in _STATE_QUESTIONS:
        t = rx.sub(to, t)
    for rx, to in _COMPILED:
        t = rx.sub(to, t)
    t = FILLERS.sub(" ", t)
    t = re.sub(r"\b(and|then)(?:\s+(?:and|then))+\b", r"\1", t)     # "at saka" -> "and and" -> "and"
    return re.sub(r"\s+", " ", t).strip()


def english_colours(words) -> set:
    """The English colour words for any Tagalog colour words in `words` (a set of words)."""
    return {COLOUR_ALIASES[w] for w in words if w in COLOUR_ALIASES}
