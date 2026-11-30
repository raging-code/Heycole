"""Part 8: command learning database."""
import asyncio
import json
import sqlite3

import httpx
import pytest

from app.commands import CommandStore, CommandStoreError, parse_teach, understand
from app.commands.__main__ import main as cmds_cli
from app.hardware_client import HardwareClient
from app.interpreter import InterpreterConfig, Kind
from app.interpreter.runner import run_turn

CFG = InterpreterConfig()


@pytest.fixture
def store():
    s = CommandStore(":memory:")
    yield s
    s.close()


def acts(r):
    return [(a.device, a.action) for a in r.actions]


# ---------------- teaching ----------------
@pytest.mark.parametrize("sentence", [
    "when I say party mode, blink all the lights and beep",
    "When I say party mode blink all the lights and beep.",
    "when i say party mode then blink all the lights and beep",
    "learn party mode: blink all the lights and beep",
    "teach you party mode to do blink all the lights and beep",
    "remember that party mode means blink all the lights and beep",
    "Hey Cole, when I say party mode you should blink all the lights and beep",
])
def test_teach_sentences(store, sentence):
    r = understand(sentence, CFG, store)
    assert r.kind is Kind.MEMORY and r.reply.startswith("Got it. Party mode means:"), r.reply
    assert [(a.device, a.action) for a in store.get("party mode").actions] == [("all_leds", "blink_all"), ("buzzer", "beep")]


def test_teaching_sends_nothing_and_replaying_returns_actions(store):
    understand("when I say party mode, turn on the red light", CFG, store)
    r = understand("party mode", CFG, store)
    assert r.kind is Kind.ACTION and acts(r) == [("led_1", "on")] and r.reply == "Running party mode."
    assert store.get("party mode").use_count == 1


@pytest.mark.parametrize("spoken", ["Party mode.", "run party mode", "please do party mode", "hey cole party mode"])
def test_learned_phrase_is_found_with_filler(store, spoken):
    understand("when I say party mode, all lights on", CFG, store)
    assert acts(understand(spoken, CFG, store)) == [("all_leds", "all_on")]


def test_close_misrecognition_still_matches_but_ambiguity_does_not(store):
    understand("when I say party mode, all lights on", CFG, store)
    assert acts(understand("party mood", CFG, store)) == [("all_leds", "all_on")]
    understand("when I say movie night, all lights off", CFG, store)
    assert understand("totally unrelated", CFG, store).kind is Kind.UNKNOWN
    understand("when I say party mods, red light on", CFG, store)       # two near-identical phrases
    assert understand("party mood", CFG, store).kind is Kind.UNKNOWN    # refuses to guess


def test_retaching_replaces(store):
    understand("when I say party mode, all lights on", CFG, store)
    r = understand("when I say party mode, all lights off", CFG, store)
    assert r.reply.startswith("Updated.") and store.count() == 1
    assert acts(understand("party mode", CFG, store)) == [("all_leds", "all_off")]


@pytest.mark.parametrize("sentence,fragment", [
    ("when I say party mode", "To teach me"),
    ("learn party mode", "To teach me"),
    ("when I say party mode, open the door", "didn't learn it"),
    ("when I say party mode, what is the status", "only learn actions"),
    ("when I say party mode, turn on the light", "didn't learn it"),      # ambiguous body is refused, not guessed
    ("when I say turn on the red light, blink the green light", "already a built-in"),
    ("when I say stop, turn on the red light", "already a built-in"),     # cannot hijack stop
    ("when I say is the red light on, beep", "already a built-in"),
    ("when I say hi, beep", "too short"),
    ("when I say one two three four five six seven, beep", "too long"),
    ("when I say forget everything, beep", "can't use that"),
])
def test_bad_teaching_is_refused_and_nothing_saved(store, sentence, fragment):
    r = understand(sentence, CFG, store)
    assert r.kind is Kind.MEMORY and fragment in r.reply, r.reply
    assert store.count() == 0


def test_limit(store, monkeypatch):
    monkeypatch.setattr("app.commands.store.MAX_COMMANDS", 2)
    understand("when I say alpha one, red light on", CFG, store)
    understand("when I say beta two, red light on", CFG, store)
    assert "Forget one first" in understand("when I say gamma three, red light on", CFG, store).reply
    assert "Updated" in understand("when I say alpha one, red light off", CFG, store).reply   # replacing is still fine


# ---------------- forget / list ----------------
def test_forget_and_list(store):
    assert "haven't learned any" in understand("what commands do you know", CFG, store).reply
    understand("when I say party mode, all lights on", CFG, store)
    understand("when I say movie night, all lights off", CFG, store)
    assert understand("what commands have you learned", CFG, store).reply == "I know 2 commands: party mode and movie night."
    assert understand("forget party mode", CFG, store).reply == "Forgot party mode."
    assert "don't know" in understand("forget party mode", CFG, store).reply
    assert understand("party mode", CFG, store).kind is Kind.UNKNOWN
    assert understand("list my commands", CFG, store).reply == "I know 1 command: movie night."


def test_normal_commands_unaffected(store):
    understand("when I say party mode, all lights on", CFG, store)
    assert acts(understand("turn on the red light", CFG, store)) == [("led_1", "on")]
    assert understand("is the red light on", CFG, store).kind is Kind.STATUS
    assert understand("open the door", CFG, store).kind is Kind.UNKNOWN


def test_no_store_means_plain_interpreter():
    assert acts(understand("turn on the red light", CFG, None)) == [("led_1", "on")]


# ---------------- parse_teach ----------------
def test_parse_teach_splits_phrase_and_body():
    assert parse_teach("when I say party mode, blink all lights") == ("party mode", "blink all lights")
    assert parse_teach("turn on the red light") is None
    assert parse_teach("when I say nothing else") == ("", "")
    # no comma (Whisper often drops it): the actions start at the first action word
    assert parse_teach("when I say party mode blink all lights") == ("party mode", "blink all lights")
    assert parse_teach("when I say go beep") == ("go", "beep")


# ---------------- database safety ----------------
def test_store_rejects_non_allowlisted_actions(store):
    with pytest.raises(Exception):
        store.save("evil", "evil", [{"device": "door", "action": "open"}])
    with pytest.raises(CommandStoreError):
        store.save("empty", "empty", [])


def test_tampered_rows_are_ignored_not_executed(tmp_path):
    path = tmp_path / "c.db"
    s = CommandStore(path)
    s.save("party mode", "party mode", [{"device": "led_1", "action": "on"}])
    s.close()
    db = sqlite3.connect(path)
    db.execute("UPDATE commands SET actions=?", (json.dumps([{"device": "led_1", "action": "explode"}]),))
    db.execute("INSERT INTO commands(phrase, display, actions, created, use_count) VALUES('junk','junk','not json',0,0)")
    db.commit()
    db.close()
    s = CommandStore(path)
    assert s.list() == [] and s.get("party mode") is None
    assert understand("party mode", CFG, s).kind is Kind.UNKNOWN
    s.close()


def test_persists_between_sessions(tmp_path):
    path = tmp_path / "c.db"
    s = CommandStore(path)
    understand("when I say party mode, all lights on", CFG, s)
    s.close()
    s = CommandStore(path)
    assert acts(understand("party mode", CFG, s)) == [("all_leds", "all_on")]
    s.close()


# ---------------- end to end: learned command reaches the Pi through run_turn ----------------
def test_learned_command_is_sent_to_pi(store):
    sent = []

    def handler(req):
        body = json.loads(req.content)
        sent.append(body)
        return httpx.Response(200, json={"accepted": True, **body, "state": {}})

    understand("when I say party mode, turn on the red light and beep", CFG, store)

    async def go():
        async with HardwareClient("pi.test", backoff_seconds=0, retry_attempts=1,
                                  transport=httpx.MockTransport(handler)) as c:
            return await run_turn(understand("party mode", CFG, store), c, CFG)
    assert asyncio.run(go()) == "Running party mode."
    assert sent == [{"device": "led_1", "action": "on"}, {"device": "buzzer", "action": "beep"}]


def test_teaching_never_calls_the_pi(store):
    sent = []

    async def go():
        async with HardwareClient("pi.test", backoff_seconds=0, retry_attempts=1,
                                  transport=httpx.MockTransport(lambda r: sent.append(r) or httpx.Response(500))) as c:
            return await run_turn(understand("when I say party mode, all lights on", CFG, store), c, CFG)
    assert asyncio.run(go()).startswith("Got it.") and sent == []


# ---------------- cli ----------------
def test_cli_roundtrip(capsys):
    assert cmds_cli(["say", "when I say party mode, all lights on"]) == 0
    assert cmds_cli(["list"]) == 0
    out = capsys.readouterr().out
    assert "Got it." in out and "all_leds:all_on" in out
    assert cmds_cli(["say", "party mode"]) == 0
    assert "all_leds -> all_on" in capsys.readouterr().out
    assert cmds_cli(["forget", "party mode"]) == 0
    assert "Forgot it." in capsys.readouterr().out
