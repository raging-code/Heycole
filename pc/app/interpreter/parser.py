"""Rule-based command interpreter: text -> validated hardware actions (Part 9c).

    "Turn on the red light."          -> [led_1 on]
    "blink the green light and beep"  -> [led_2 blink, buzzer beep]
    "all lights off"                  -> [all_leds all_off]
    "turn on the light"               -> AMBIGUOUS: "Which light? red, green or yellow?"
    "open the door"                   -> UNKNOWN

Rules, not a language model: it is instant, needs nothing installed, behaves the same every time
and can only ever produce actions from the allowlist. Every action is passed through
validate_action() (Part 3) before it is returned, so even a bug here cannot produce an action the
Pi would not accept. When unsure it ASKS (AMBIGUOUS) instead of guessing.

A language-model fallback can later sit behind the same `interpret()` function.
"""
from __future__ import annotations

import enum
import re
import unicodedata
from dataclasses import dataclass
from typing import List, Optional, Tuple

from ..validator import (
    MAX_DURATION_SECONDS, MIN_DURATION_SECONDS, TIMED_ACTIONS,
    ActionValidationError, HardwareAction, validate_action,
)
from .config import InterpreterConfig, load_interpreter_config
from .tagalog import english_colours, to_english


class Kind(str, enum.Enum):
    ACTION = "action"          # one or more validated hardware actions
    STATUS = "status"          # the user asked what is on / the state of the hardware
    AMBIGUOUS = "ambiguous"    # understood part of it; `reply` asks the one thing that is missing
    UNKNOWN = "unknown"        # not a hardware command this system supports
    MEMORY = "memory"          # teach / forget / list learned commands (Part 8): nothing is sent to the Pi


@dataclass(frozen=True)
class Interpretation:
    kind: Kind
    actions: Tuple[HardwareAction, ...]
    reply: str                 # short sentence for the voice layer to speak
    text: str                  # the normalised text that was parsed (for logs)


# ---------------- text normalisation ----------------
FILLER = re.compile(
    r"\b(?:please|kindly|could you|can you|would you|will you|i want you to|i would like you to|i'd like you to|"
    r"i want to|go ahead and|just|now|for me|cole|jarvis|hey|ok|okay)\b")
NUMBER_WORDS = {"one": "1", "first": "1", "two": "2", "second": "2", "three": "3", "third": "3"}


def normalise(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower().replace("’", "'"))
    t = "".join(c for c in t if not unicodedata.combining(c))      # "pulá" -> "pula" (Part 13b)
    t = re.sub(r"[^a-z0-9' ]+", " ", t)
    t = to_english(t)                                              # Tagalog / Taglish words -> English (Part 13b)
    t = FILLER.sub(" ", t)
    t = re.sub(r"\b(" + "|".join(NUMBER_WORDS) + r")\b", lambda m: NUMBER_WORDS[m.group(1)], t)
    return re.sub(r"\s+", " ", t).strip()


# ---------------- durations: "for 3 seconds", "ten seconds", "half a minute" ----------------
# Before anything else is done to the sentence, every duration phrase is swapped for a one-word marker
# (zdur30 = 3.0 s). The marker rides along through the Tagalog/filler clean-up and the clause splitter, so
# "siren for 3 seconds and blink red for 10 seconds" gives each action its OWN time. It is turned back
# into seconds, per clause, in _take_duration().
_ONES = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
         "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
         "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60}
_NUM_WORD = (r"(?:(?:" + "|".join(_TENS) + r")(?:[\s-]+(?:" + "|".join(k for k, v in _ONES.items() if v < 10) + r"))?"
             r"|" + "|".join(sorted(_ONES, key=len, reverse=True)) + r")")
_DURATION_RE = re.compile(
    r"\b(?:(?P<pre>for|during|over|within|next|after|in|every|wait|than)\s+)?"
    r"(?:(?:about|around|exactly|just)\s+)?"
    r"(?:(?P<half>half\s+an?)|(?P<art>an?)|(?P<num>\d+(?:\.\d+)?|" + _NUM_WORD + r"))"
    r"\s*-?\s*(?P<unit>seconds?|secs?|minutes?|mins?|segundos?|minuto)\b")
_DELAY_WORDS = {"after", "in", "every", "wait", "than"}      # "in 3 seconds" is a delay, not a length of time
_MARK_RE = re.compile(r"\bzdur(\d+)\b")


def _words_to_number(num: str) -> float:
    if re.fullmatch(r"\d+(?:\.\d+)?", num):
        return float(num)
    return float(sum(_TENS.get(w, 0) + _ONES.get(w, 0) for w in re.split(r"[\s-]+", num)))


def _mark_durations(text: str) -> str:
    def swap(m: "re.Match") -> str:
        if m.group("pre") in _DELAY_WORDS:
            return m.group(0)
        if m.group("art") and m.group("pre") != "for":          # "a second light" is a light, not a time
            return m.group(0)
        unit = 60.0 if m.group("unit").startswith("min") else 1.0
        n = 0.5 if m.group("half") else 1.0 if m.group("art") else _words_to_number(m.group("num"))
        return f" zdur{int(round(n * unit * 10))} "
    return _DURATION_RE.sub(swap, text.lower().replace("’", "'"))


def _take_duration(clause: str) -> Tuple[str, Optional[float]]:
    """Remove the duration marker from a clause. Returns (clause, seconds or None)."""
    found = _MARK_RE.findall(clause)
    if not found:
        return clause, None
    return re.sub(r"\s+", " ", _MARK_RE.sub(" ", clause)).strip(), int(found[-1]) / 10.0


def _spoken_duration(seconds: float) -> str:
    if seconds >= 60 and seconds % 60 == 0:
        m = int(seconds // 60)
        return f"{m} minute{'' if m == 1 else 's'}"
    n = int(seconds) if float(seconds).is_integer() else round(seconds, 1)
    return f"{n} second{'' if n == 1 else 's'}"


_VERBS = [   # (regex, token) applied in order on the normalised text. Device words are never consumed.
    (r"\b(?:turn|switch|power|put|shut|set)\s+(?:off|out|down)\b|\b(?:deactivate|disable|extinguish|kill)\b"
     r"|\boff\b|(?<=light )out\b|(?<=lights )out\b", " OFF "),
    (r"\b(?:turn|switch|power|put|set)\s+on\b|\b(?:light up|activate|enable)\b|\bon\b", " ON "),
    (r"\b(?:blink|blinking|flash|flashing|flicker|pulse)\b", " BLINK "),
    (r"\b(?:toggle|flip)\b", " TOGGLE "),
    (r"\b(?:siren|alarm)\b", " SIREN "),
    (r"\b(?:twice|thrice|repeatedly|repeat|continuously|(?:[2-9]|\d\d+) times|a few times|several times|few times|"
     r"again and again|keep beeping)\b", " REPEAT "),
    (r"\b(?:beep|beeps|beeping|buzz|buzzing|ring|ringing)\b", " BEEP "),
    (r"\b(?:stop|silence|quiet|mute|cancel|halt|end)\b|\bshut up\b", " STOP "),
]
VERB_TOKENS = {"ON", "OFF", "BLINK", "TOGGLE", "SIREN", "REPEAT", "BEEP", "STOP"}
MAIN = {"ON", "OFF", "BLINK", "TOGGLE"}

STATUS_RE = re.compile(r"\b(?:status|state|what is on|what's on|which (?:lights|leds) are on|what is happening)\b")
ALL_RE_OK = re.compile(r"\b(?:all(?!\s+right\b)|every|each|whole)\b")     # "all right, turn on..." is not "all lights"
ALL_NEAR_VERB = re.compile(r"\ball\s+(?:ON|OFF|BLINK)\b|\b(?:ON|OFF|BLINK)\s+all\b")
EVERYTHING_RE = re.compile(r"\beverything\b")
LIGHT_RE = re.compile(r"\b(?:lights?|leds?|lamps?|bulbs?)\b")
BUZZER_RE = re.compile(r"\b(?:buzzer|buzz|beeper)\b")   # "speaker", "sound", "noise" are NOT the buzzer (09d)
# "is the red light on?", "are the lights off", "does the buzzer work" ask about state; they are not commands (09d)
STATE_QUESTION_RE = re.compile(
    r"^(?:is|are|was|were|does|has|isn't|aren't)\b.*\b(?:on|off|active|running|working|lit|blinking|beeping|ringing)\b")
NUMBERED_RE = re.compile(r"\b(?:lights?|leds?|lamps?|bulbs?)\s*(?:number\s*|no\s*)?([1-3])\b")


def canonicalise(norm: str) -> str:
    t = norm
    for rx, tok in _VERBS:
        t = re.sub(rx, tok, t)
    return re.sub(r"\s+", " ", t).strip()


# ---------------- parsing ----------------
def _split_clauses(canon: str) -> List[str]:
    out: List[str] = []
    for chunk in re.split(r"\b(?:and then|then|after that|afterwards|also)\b", canon):
        chunk = chunk.strip()
        if not chunk:
            continue
        cur = ""
        for part in chunk.split(" and "):
            if cur and _has_verb(cur) and _has_verb(part):
                out.append(cur)
                cur = part
            else:
                cur = f"{cur} and {part}" if cur else part
        if cur:
            out.append(cur)
    return out


def _has_verb(s: str) -> bool:
    return any(w in VERB_TOKENS for w in s.split())


class _Need(Exception):
    """Raised inside a clause when something is missing or unsupported."""

    def __init__(self, kind: Kind, reply: str):
        self.kind, self.reply = kind, reply


def interpret(text: str, cfg: Optional[InterpreterConfig] = None) -> Interpretation:
    cfg = cfg or load_interpreter_config()
    norm = normalise(_mark_durations(text))
    if not norm:
        return Interpretation(Kind.UNKNOWN, (), "Sorry, I didn't catch that.", norm)
    canon = canonicalise(norm)
    if STATE_QUESTION_RE.search(norm):
        return Interpretation(Kind.STATUS, (), "Let me check.", norm)
    if STATUS_RE.search(norm) and not _has_verb(canonicalise(STATUS_RE.sub(" ", norm))):
        return Interpretation(Kind.STATUS, (), "Let me check.", norm)

    actions: List[Tuple[str, str, Optional[float]]] = []
    too_long = False
    try:
        clauses = _split_clauses(canon)
        if not clauses:
            raise _Need(Kind.UNKNOWN, _help(cfg))
        for clause in clauses:
            clause, secs = _take_duration(clause)
            if secs is not None:
                too_long = too_long or secs > MAX_DURATION_SECONDS
                secs = min(max(secs, MIN_DURATION_SECONDS), MAX_DURATION_SECONDS)
            for dev, act in _clause_actions(clause, cfg):
                # a time only means something for actions that run for a while ("turn OFF the light for 5 s" does not)
                triple = (dev, act, secs if act in TIMED_ACTIONS.get(dev, ()) else None)
                if triple not in actions:
                    actions.append(triple)
    except _Need as need:
        return Interpretation(need.kind, (), need.reply, norm)

    if len(actions) > cfg.max_actions:
        return Interpretation(Kind.UNKNOWN, (), f"That is too many things at once. Please give me up to {cfg.max_actions}.", norm)
    try:
        validated = tuple(
            validate_action({"device": d, "action": a, **({"duration_seconds": t} if t is not None else {})})
            for d, a, t in actions)
    except ActionValidationError:
        return Interpretation(Kind.UNKNOWN, (), _help(cfg), norm)
    reply = _confirmation(validated, cfg)
    if too_long and any(a.duration_seconds == MAX_DURATION_SECONDS for a in validated):
        reply += " That is the longest I can do."
    return Interpretation(Kind.ACTION, validated, reply, norm)


def _help(cfg: InterpreterConfig) -> str:
    colours = [names[0] for _, names in sorted(cfg.led_names.items())]
    listed = ", ".join(colours[:-1]) + f" and {colours[-1]}" if len(colours) > 1 else (colours[0] if colours else "")
    return f"Sorry, I can only control the {listed} lights and the buzzer." if listed else \
        "Sorry, I can only control the lights and the buzzer."


def _colour_list(cfg: InterpreterConfig) -> str:
    colours = [names[0] for _, names in sorted(cfg.led_names.items())]
    return ", ".join(colours[:-1]) + f" or {colours[-1]}" if len(colours) > 1 else "".join(colours)


def _leds_in(clause: str, cfg: InterpreterConfig) -> List[str]:
    found: List[str] = []
    words = set(clause.split())
    words |= english_colours(words)                                # "pula" -> red, "berde" -> green (Part 13b)
    for dev, names in cfg.led_names.items():
        if any(n.lower() in words for n in names):
            found.append(dev)
    for m in NUMBERED_RE.finditer(clause):
        dev = f"led_{m.group(1)}"
        if dev in cfg.led_names and dev not in found:
            found.append(dev)
    return sorted(found)


def _clause_actions(clause: str, cfg: InterpreterConfig) -> List[Tuple[str, str]]:
    tokens = [w for w in clause.split() if w in VERB_TOKENS]
    verbs = set(tokens)
    leds = _leds_in(clause, cfg)
    buzzer_word = bool(BUZZER_RE.search(clause))
    wants_all = bool(ALL_RE_OK.search(clause)) and bool(LIGHT_RE.search(clause) or ALL_NEAR_VERB.search(clause))
    everything = bool(EVERYTHING_RE.search(clause))
    generic_light = bool(LIGHT_RE.search(clause))

    # ---- nothing to do / not ours ----
    if not verbs:
        if leds or buzzer_word or generic_light:
            what = "the " + cfg.spoken_name(leds[0]) if leds else "the lights" if generic_light else "the buzzer"
            raise _Need(Kind.AMBIGUOUS, f"What should I do with {what}?")
        raise _Need(Kind.UNKNOWN, _help(cfg))

    # ---- buzzer-only verbs (beep / siren / "turn off the siren" / "stop beeping") ----
    sound = verbs & {"BEEP", "REPEAT", "SIREN"}
    if sound:
        if leds or wants_all or everything or (verbs & {"BLINK", "TOGGLE"}):
            raise _Need(Kind.AMBIGUOUS, "I heard lights and the buzzer in one command. Please ask for them one at a time.")
        if verbs & {"OFF", "STOP"}:
            return [("buzzer", "stop")]
        if "SIREN" in verbs:
            return [("buzzer", "siren")]
        if "REPEAT" in verbs:
            return [("buzzer", "repeated_beep")]
        return [("buzzer", "beep")]

    # ---- stop ----
    if "STOP" in verbs and not (verbs & MAIN):
        if everything:
            return [("all_leds", "all_off"), ("buzzer", "stop")]
        if leds:
            return [(d, "off") for d in leds]
        if wants_all:
            return [("all_leds", "all_off")]
        return [("buzzer", "stop")]
    if "STOP" in verbs and "BLINK" in verbs:            # "stop blinking the red light"
        if leds:
            return [(d, "off") for d in leds]
        if wants_all:
            return [("all_leds", "all_off")]
        raise _Need(Kind.AMBIGUOUS, f"Which light should I stop? {_colour_list(cfg)}?")
    verbs.discard("STOP")

    mains = verbs & MAIN
    if len(mains) != 1:
        raise _Need(Kind.AMBIGUOUS, "I heard more than one thing for the same light. Please say it again.")
    verb = next(iter(mains))

    # ---- everything ----
    if everything:
        if verb == "OFF":
            return [("all_leds", "all_off"), ("buzzer", "stop")]
        raise _Need(Kind.UNKNOWN, "I can only turn everything off at once.")

    # ---- lights and/or the buzzer by name ----
    result: List[Tuple[str, str]] = []
    if leds:
        act = {"ON": "on", "OFF": "off", "BLINK": "blink", "TOGGLE": "toggle"}[verb]
        result += [(d, act) for d in leds]
    elif wants_all:
        table = {"ON": "all_on", "OFF": "all_off", "BLINK": "blink_all"}
        if verb not in table:
            raise _Need(Kind.UNKNOWN, "I can't toggle all the lights at once.")
        result.append(("all_leds", table[verb]))
    elif generic_light:
        raise _Need(Kind.AMBIGUOUS, f"Which light? {_colour_list(cfg)}?")
    if buzzer_word:
        if verb == "OFF":
            result.append(("buzzer", "stop"))
        elif verb == "ON":
            result.append(("buzzer", "beep"))
        else:
            raise _Need(Kind.UNKNOWN, "I can't do that with the buzzer.")
    if not result:
        raise _Need(Kind.AMBIGUOUS, f"Which light? {_colour_list(cfg)}?")
    return result


# ---------------- spoken confirmation ----------------
_ACTION_WORDS = {
    ("on", None): "on", ("off", None): "off", ("toggle", None): "toggled", ("blink", None): "blinking",
    ("all_on", None): "on", ("all_off", None): "off", ("blink_all", None): "blinking",
}


def _confirmation(actions, cfg: InterpreterConfig) -> str:
    parts = []
    for a in actions:
        name = cfg.spoken_name(a.device)
        span = f" for {_spoken_duration(a.duration_seconds)}" if a.duration_seconds else ""
        if a.device == "buzzer":
            if a.duration_seconds:
                parts.append({"beep": "Buzzer on", "repeated_beep": "Beeping", "siren": "Siren on"}[a.action] + span + ".")
            else:
                parts.append({"beep": "Beep.", "repeated_beep": "Beeping.", "siren": "Siren on.", "stop": "Buzzer off."}[a.action])
        else:
            parts.append(f"{name.capitalize()} {_ACTION_WORDS[(a.action, None)]}{span}.")
    return " ".join(parts)
