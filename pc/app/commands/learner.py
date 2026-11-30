"""Teach, forget, list and run learned commands (Part 8).

    understand(text, cfg, store)  ->  Interpretation       (same type interpret() returns)

Order of checks for every sentence:
  1. teach / forget / list      "when I say party mode, blink all the lights and beep"
  2. a learned phrase           "party mode"  -> its stored actions (Kind.ACTION: the runner sends them)
  3. the normal interpreter     "turn on the red light"

Safety:
  * What you teach must itself be a normal command the interpreter understands (Kind.ACTION), so a
    learned command can only ever contain allowlisted actions; they are validated again on save and load.
  * A phrase that is already a built-in command ("turn on the red light", "stop", "is the red light on")
    cannot be taught, so a learned command can never override or hide a built-in one.
  * Teaching / forgetting / listing never send anything to the Pi (Kind.MEMORY).
"""
from __future__ import annotations

import difflib
import re
from typing import List, Optional, Tuple

from ..interpreter.config import InterpreterConfig, load_interpreter_config
from ..interpreter.parser import Interpretation, Kind, interpret, normalise
from .store import CommandStore, CommandStoreError

MAX_PHRASE_WORDS = 6
FUZZY_CUTOFF = 0.9            # speech-to-text typos: "party mood" still matches "party mode"; looser would misfire

_PRE = r"(?:please |hey |ok |okay |cole |jarvis )*"
TEACH_RE = re.compile(
    r"^" + _PRE + r"(?:when i say|whenever i say|if i say|when i tell you|if i tell you|"
    r"learn(?: this| a)?(?: new)?(?: command| phrase)?|teach(?: you| me)?(?: a)?(?: new)?(?: command| phrase)?|"
    r"remember(?: that)?|add(?: a)?(?: new)? (?:command|phrase)|new (?:command|phrase))\s+(?P<rest>.+)$")
SEPARATOR_RE = re.compile(r"\s*[,:;]\s*|\s+(?:means|mean|then|should|to do|you should|you will|you can)\s+")
BODY_LEAD_RE = re.compile(r"^(?:(?:you|to|it|do|will|should|can|then|please|and)\s+)+")
PHRASE_LEAD_RE = re.compile(r"^(?:(?:that|the|a|phrase|command|called|named|word)\s+)+")
FORGET_RE = re.compile(r"^" + _PRE + r"(?:forget|unlearn|delete|remove)(?: about)?\s+(?:the |a )?(?:command |phrase )?(?P<phrase>.+)$")
LIST_RE = re.compile(
    r"^" + _PRE + r"(?:what|which)\s+(?:commands|phrases)\b|"
    r"^" + _PRE + r"(?:list|read|tell me|show)(?: me)?(?: all| my| the)?(?: learned| custom)?\s+(?:commands|phrases)\b|"
    r"^" + _PRE + r"what (?:have you|did you|do you) (?:learn|learned|learnt|know)\b|"
    r"^" + _PRE + r"what (?:have i|did i) taught you\b")
RUN_LEAD_RE = re.compile(r"^(?:run|do|start|activate|launch|trigger|play|execute)\s+(?:the )?")


LEAD_RE = re.compile(r"^(?:(?:hey|ok|okay|please)[ ,]+)*(?:(?:cole|jarvis)[ ,]+)?(?:please[ ,]+)?")
# Whisper often drops the comma. With no separator, the actions start at the first of these words.
ACTION_START = {"turn", "switch", "blink", "flash", "toggle", "beep", "buzz", "siren", "power", "put", "set", "sound"}


def _clean(text: str) -> str:
    """Lower-case, keep commas/colons (they separate phrase from actions), drop other punctuation."""
    t = text.lower().replace("’", "'")
    t = re.sub(r"[^a-z0-9',:; ]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return LEAD_RE.sub("", t)


def _memory(reply: str, text: str = "") -> Interpretation:
    return Interpretation(Kind.MEMORY, (), reply, text)


def _join(names: List[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _is_meta(text: str) -> bool:
    c = _clean(text)
    return bool(TEACH_RE.match(c) or FORGET_RE.match(c) or LIST_RE.match(c))


def phrase_problem(phrase: str, cfg: InterpreterConfig) -> Optional[str]:
    """Why this cannot be a learned phrase (spoken sentence), or None if it is fine."""
    n = normalise(phrase)
    if len(n) < 3:
        return "That name is too short. Please use a word or two."
    if len(n.split()) > MAX_PHRASE_WORDS:
        return f"That name is too long. Please use at most {MAX_PHRASE_WORDS} words."
    if _is_meta(phrase):
        return "I can't use that as a name."
    if interpret(phrase, cfg).kind in (Kind.ACTION, Kind.STATUS):
        return f"{n.capitalize()} is already a built-in command. Please pick another name."
    return None


def parse_teach(text: str) -> Optional[Tuple[str, str]]:
    """Returns (phrase, action_text) for a teaching sentence, ("", "") if it started like one but is incomplete,
    or None if it is not a teaching sentence."""
    m = TEACH_RE.match(_clean(text))
    if not m:
        return None
    rest = m.group("rest")
    sep = SEPARATOR_RE.search(rest)
    if sep:
        head, tail = rest[:sep.start()], rest[sep.end():]
    else:
        words = rest.split()
        i = next((k for k, w in enumerate(words) if k >= 1 and w in ACTION_START), None)
        if i is None:
            return "", ""
        head, tail = " ".join(words[:i]), " ".join(words[i:])
    phrase = PHRASE_LEAD_RE.sub("", head.strip(" ,:;"))
    body = BODY_LEAD_RE.sub("", tail.strip(" ,:;"))
    return (phrase, body) if phrase and body else ("", "")


TEACH_HELP = "To teach me, say: when I say party mode, blink all the lights and beep."


def teach(text: str, cfg: InterpreterConfig, store: CommandStore) -> Optional[Interpretation]:
    parsed = parse_teach(text)
    if parsed is None:
        return None
    phrase, body = parsed
    if not phrase:
        return _memory(TEACH_HELP, text)
    problem = phrase_problem(phrase, cfg)
    if problem:
        return _memory(problem, text)
    r = interpret(body, cfg)
    if r.kind is Kind.STATUS:
        return _memory("I can only learn actions, not questions.", text)
    if r.kind is not Kind.ACTION:
        return _memory("I couldn't work out what to do for that, so I didn't learn it.", text)
    key = normalise(phrase)
    try:
        replaced = store.save(key, key, r.actions)
    except CommandStoreError as exc:
        return _memory(str(exc), text)
    return _memory(f"{'Updated' if replaced else 'Got it'}. {key.capitalize()} means: {r.reply}", text)


def forget(text: str, store: CommandStore) -> Optional[Interpretation]:
    m = FORGET_RE.match(_clean(text))
    if not m:
        return None
    key = normalise(m.group("phrase"))
    if key and store.forget(key):
        return _memory(f"Forgot {key}.", text)
    return _memory(f"I don't know a command called {key or 'that'}.", text)


def list_commands(text: str, store: CommandStore) -> Optional[Interpretation]:
    if not LIST_RE.match(_clean(text)):
        return None
    names = [c.display for c in store.list()]
    if not names:
        return _memory("I haven't learned any commands yet. " + TEACH_HELP, text)
    shown = names[:8]
    more = f", and {len(names) - 8} more" if len(names) > 8 else ""
    noun = "command" if len(names) == 1 else "commands"
    return _memory(f"I know {len(names)} {noun}: {_join(shown)}{more}.", text)


def lookup(text: str, store: CommandStore):
    """The learned command spoken in `text`, or None. Exact match first, then a very close one."""
    n = normalise(text)
    if not n:
        return None
    for cand in (n, RUN_LEAD_RE.sub("", n)):
        if cand and (hit := store.get(cand)):
            return hit
    known = [c.phrase for c in store.list()]
    for cand in (n, RUN_LEAD_RE.sub("", n)):
        if len(cand) >= 6:
            close = difflib.get_close_matches(cand, known, n=2, cutoff=FUZZY_CUTOFF)
            if len(close) == 1:                      # two equally close candidates: do nothing rather than guess
                return store.get(close[0])
    return None


def understand(text: str, cfg: Optional[InterpreterConfig] = None, store: Optional[CommandStore] = None) -> Interpretation:
    cfg = cfg or load_interpreter_config()
    if store is None:
        return interpret(text, cfg)
    for step in (lambda: teach(text, cfg, store), lambda: forget(text, store), lambda: list_commands(text, store)):
        out = step()
        if out is not None:
            return out
    hit = lookup(text, store)
    if hit:
        store.mark_used(hit.phrase)
        return Interpretation(Kind.ACTION, hit.actions, f"Running {hit.display}.", normalise(text))
    return interpret(text, cfg)
