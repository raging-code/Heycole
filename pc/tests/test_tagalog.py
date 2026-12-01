"""Part 13b: Tagalog / Taglish commands."""
import pytest

from app.interpreter import InterpreterConfig, Kind, interpret
from app.interpreter.tagalog import english_colours, to_english

CFG = InterpreterConfig()


def acts(text):
    r = interpret(text, CFG)
    return r.kind, [(a.device, a.action) for a in r.actions]


@pytest.mark.parametrize("text,expected", [
    ("pailawin mo nga yung red LED", [("led_1", "on")]),                 # the sentence that started this
    ("Pailawin mo nga yung red LED.", [("led_1", "on")]),
    ("pa-ilawin mo ang red LED", [("led_1", "on")]),
    ("patayin mo yung red LED", [("led_1", "off")]),
    ("Patayin mo ang green LED, please", [("led_2", "off")]),
    ("sindihan mo ang yellow light", [("led_3", "on")]),
    ("buksan mo ang pulang ilaw", [("led_1", "on")]),
    ("patayin mo ang berdeng ilaw", [("led_2", "off")]),
    ("paki-pailawin yung dilaw na ilaw", [("led_3", "on")]),
    ("pakisindihan ang pulá", [("led_1", "on")]),                         # accent
    ("pakurapin mo ang yellow LED", [("led_3", "blink")]),
    ("pakislap mo yung green light", [("led_2", "blink")]),
    ("i-on mo yung red LED", [("led_1", "on")]),                          # Taglish with English verbs
    ("i-off mo ang green LED", [("led_2", "off")]),
    ("ilaw 2 patayin mo", [("led_2", "off")]),
])
def test_single_tagalog_commands(text, expected):
    assert acts(text) == (Kind.ACTION, expected)


@pytest.mark.parametrize("text,expected", [
    ("pailawin mo ang pula at berde", [("led_1", "on"), ("led_2", "on")]),
    ("pailawin mo ang red LED at green LED", [("led_1", "on"), ("led_2", "on")]),
    ("patayin mo ang pula tapos pailawin mo ang berde", [("led_1", "off"), ("led_2", "on")]),
    ("patayin mo ang pula at saka pailawin ang dilaw", [("led_1", "off"), ("led_3", "on")]),
])
def test_several_tagalog_actions(text, expected):
    assert acts(text) == (Kind.ACTION, expected)


@pytest.mark.parametrize("text,expected", [
    ("patayin mo lahat ng ilaw", [("all_leds", "all_off")]),
    ("pailawin mo lahat ng ilaw", [("all_leds", "all_on")]),
    ("patayin lahat", [("all_leds", "all_off")]),
])
def test_all_lights(text, expected):
    assert acts(text) == (Kind.ACTION, expected)


@pytest.mark.parametrize("text,expected", [
    ("patunugin mo ang buzzer", [("buzzer", "beep")]),
    ("itigil mo ang buzzer", [("buzzer", "stop")]),
    ("tumigil ka", [("buzzer", "stop")]),
    ("patayin mo ang sirena", [("buzzer", "stop")]),
    ("pasirena", None),
])
def test_buzzer(text, expected):
    if expected is None:                       # not a word we know: never an action
        assert interpret(text, CFG).kind is not Kind.ACTION
    else:
        assert acts(text) == (Kind.ACTION, expected)


def test_stop_blinking_in_tagalog():
    assert acts("itigil mo ang pagkurap ng pula") == (Kind.ACTION, [("led_1", "off")])


@pytest.mark.parametrize("text", [
    "bukas ba ang pulang ilaw", "nakabukas ba yung green LED", "patay ba ang dilaw na ilaw",
    "ano ang nakabukas", "alin ang bukas",
])
def test_tagalog_questions_are_status_not_actions(text):
    r = interpret(text, CFG)
    assert r.kind is Kind.STATUS and r.actions == ()


@pytest.mark.parametrize("text", [
    "pailawin mo ang ilaw",            # which one? -> asks
    "patayin mo",                      # what? -> asks
])
def test_unclear_tagalog_asks_and_does_nothing(text):
    r = interpret(text, CFG)
    assert r.kind is Kind.AMBIGUOUS and r.actions == () and r.reply


@pytest.mark.parametrize("text", ["magandang umaga", "kumusta ka", "buksan ang pinto sa bukas", "hello po"])
def test_other_tagalog_does_nothing(text):
    assert interpret(text, CFG).kind is not Kind.ACTION


def test_english_commands_are_unchanged():
    assert acts("turn on the red light") == (Kind.ACTION, [("led_1", "on")])
    assert acts("turn off all lights") == (Kind.ACTION, [("all_leds", "all_off")])
    assert acts("blink the green light and beep") == (Kind.ACTION, [("led_2", "blink"), ("buzzer", "beep")])
    assert acts("beep") == (Kind.ACTION, [("buzzer", "beep")])


def test_to_english_and_colours():
    assert to_english("pailawin mo nga yung red led") == "turn on red led"
    assert to_english("turn on the red light") == "turn on the red light"
    assert english_colours({"pula", "foo", "berdeng"}) == {"red", "green"}


def test_custom_led_names_still_work_with_tagalog_colours():
    cfg = InterpreterConfig(led_names={"led_1": ["red"], "led_2": ["green"], "led_3": ["blue"]})
    r = interpret("pailawin mo ang pula", cfg)
    assert [(a.device, a.action) for a in r.actions] == [("led_1", "on")]
    assert interpret("pailawin mo ang asul", cfg).kind is not Kind.ACTION     # blue in Tagalog: not known
