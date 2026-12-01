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

from ..validator import ActionValidationError, HardwareAction, validate_action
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
    norm = normalise(text)
    if not norm:
        return Interpretation(Kind.UNKNOWN, (), "Sorry, I didn't catch that.", norm)
    canon = canonicalise(norm)
    if STATE_QUESTION_RE.search(norm):
        return Interpretation(Kind.STATUS, (), "Let me check.", norm)
    if STATUS_RE.search(norm) and not _has_verb(canonicalise(STATUS_RE.sub(" ", norm))):
        return Interpretation(Kind.STATUS, (), "Let me check.", norm)

    actions: List[Tuple[str, str]] = []
    try:
        clauses = _split_clauses(canon)
        if not clauses:
            raise _Need(Kind.UNKNOWN, _help(cfg))
        for clause in clauses:
            for pair in _clause_actions(clause, cfg):
                if pair not in actions:
                    actions.append(pair)
    except _Need as need:
        return Interpretation(need.kind, (), need.reply, norm)

    if len(actions) > cfg.max_actions:
        return Interpretation(Kind.UNKNOWN, (), f"That is too many things at once. Please give me up to {cfg.max_actions}.", norm)
    try:
        validated = tuple(validate_action({"device": d, "action": a}) for d, a in actions)
    except ActionValidationError:
        return Interpretation(Kind.UNKNOWN, (), _help(cfg), norm)
    return Interpretation(Kind.ACTION, validated, _confirmation(validated, cfg), norm)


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
        if a.device == "buzzer":
            parts.append({"beep": "Beep.", "repeated_beep": "Beeping.", "siren": "Siren on.", "stop": "Buzzer off."}[a.action])
        else:
            parts.append(f"{name.capitalize()} {_ACTION_WORDS[(a.action, None)]}.")
    return " ".join(parts)
