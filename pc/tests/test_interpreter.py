"""Part 9c: rule-based command interpreter."""
import random

import pytest

from app.interpreter import InterpreterConfig, InterpreterConfigError, Kind, interpret, load_interpreter_config
from app.interpreter.__main__ import main as cli_main
from app.validator import ALLOWLIST, HardwareAction

CFG = InterpreterConfig()


def acts(text, cfg=CFG):
    r = interpret(text, cfg)
    return r.kind, [(a.device, a.action) for a in r.actions]


# ---------------- single actions ----------------
@pytest.mark.parametrize("text,expected", [
    ("turn on the red light", [("led_1", "on")]),
    ("Turn on the red light.", [("led_1", "on")]),
    ("turn the red light off", [("led_1", "off")]),
    ("switch off the green light please", [("led_2", "off")]),
    ("could you blink the yellow light", [("led_3", "blink")]),
    ("red light on", [("led_1", "on")]),
    ("turn on the read light", [("led_1", "on")]),
    ("light 2 off", [("led_2", "off")]),
    ("turn on light number 3", [("led_3", "on")]),
    ("toggle the red light", [("led_1", "toggle")]),
    ("stop blinking the red light", [("led_1", "off")]),
    ("hey cole turn on the red light", [("led_1", "on")]),
    ("turn on all the lights", [("all_leds", "all_on")]),
    ("all lights off", [("all_leds", "all_off")]),
    ("blink all the lights", [("all_leds", "blink_all")]),
    ("turn off all the LEDs", [("all_leds", "all_off")]),
    ("beep", [("buzzer", "beep")]),
    ("make the buzzer beep twice", [("buzzer", "repeated_beep")]),
    ("beep three times", [("buzzer", "repeated_beep")]),
    ("turn on the siren", [("buzzer", "siren")]),
    ("sound the alarm", [("buzzer", "siren")]),
    ("turn off the siren", [("buzzer", "stop")]),
    ("stop", [("buzzer", "stop")]),
    ("stop beeping", [("buzzer", "stop")]),
    ("turn off the buzzer", [("buzzer", "stop")]),
])
def test_single_commands(text, expected):
    assert acts(text) == (Kind.ACTION, expected)


# ---------------- several actions in one sentence ----------------
@pytest.mark.parametrize("text,expected", [
    ("turn on the red and green lights", [("led_1", "on"), ("led_2", "on")]),
    ("turn on the red light and the green light", [("led_1", "on"), ("led_2", "on")]),
    ("turn on the red light and turn off the green light", [("led_1", "on"), ("led_2", "off")]),
    ("red light on and green light off", [("led_1", "on"), ("led_2", "off")]),
    ("turn on the red light and the buzzer", [("led_1", "on"), ("buzzer", "beep")]),
    ("turn off all lights and the buzzer", [("all_leds", "all_off"), ("buzzer", "stop")]),
    ("blink the green light then beep", [("led_2", "blink"), ("buzzer", "beep")]),
    ("stop everything", [("all_leds", "all_off"), ("buzzer", "stop")]),
    ("turn everything off", [("all_leds", "all_off"), ("buzzer", "stop")]),
])
def test_multiple_actions(text, expected):
    assert acts(text) == (Kind.ACTION, expected)


def test_too_many_actions_is_refused():
    kind, a = acts("turn on the red light and the green light and the yellow light and the buzzer and siren")
    assert kind is Kind.UNKNOWN and a == []


# ---------------- it asks instead of guessing ----------------
@pytest.mark.parametrize("text", [
    "turn on the light", "blink", "turn on", "turn on and off the red light", "the red light",
    "all right turn on the light", "beep the red light", "turn on the red light and turn it off",
])
def test_ambiguous_asks_and_does_nothing(text):
    r = interpret(text, CFG)
    assert r.kind is Kind.AMBIGUOUS, (text, r.kind, r.reply)
    assert r.actions == () and r.reply


def test_which_light_question_lists_the_colours():
    assert interpret("turn on the light", CFG).reply == "Which light? red, green or yellow?"


@pytest.mark.parametrize("text", [
    "open the door", "Thank you.", "what time is it", "play some music", "delete everything",
    "toggle all the lights", "blink the buzzer", "", "   ",
])
def test_unsupported_things_do_nothing(text):
    r = interpret(text, CFG)
    assert r.kind is Kind.UNKNOWN and r.actions == () and r.reply


def test_all_right_is_not_all_lights():
    assert acts("all right turn on the red light") == (Kind.ACTION, [("led_1", "on")])


@pytest.mark.parametrize("text", ["what is the status of the hardware", "which lights are on", "status"])
def test_status_questions(text):
    r = interpret(text, CFG)
    assert r.kind is Kind.STATUS and r.actions == ()


def test_status_word_with_a_command_is_still_a_command():
    assert acts("turn off the red light") == (Kind.ACTION, [("led_1", "off")])


# ---------------- replies ----------------
def test_confirmations_are_short_sentences():
    assert interpret("turn on the red light", CFG).reply == "Red light on."
    assert interpret("blink the green light and beep", CFG).reply == "Green light blinking. Beep."
    assert interpret("turn off all lights", CFG).reply == "All lights off."


# ---------------- safety: nothing outside the allowlist, ever ----------------
def test_fuzz_only_allowlisted_actions_come_out():
    words = ("turn on off the red green yellow light lights led all every beep siren stop blink toggle "
             "buzzer and then please light 1 2 3 everything twice quiet open door music hey cole").split()
    rng = random.Random(7)
    produced = 0
    for _ in range(4000):
        text = " ".join(rng.choice(words) for _ in range(rng.randint(1, 9)))
        r = interpret(text, CFG)
        if r.kind is Kind.ACTION:
            produced += 1
            assert 1 <= len(r.actions) <= CFG.max_actions
            for a in r.actions:
                assert isinstance(a, HardwareAction)
                assert a.device in ALLOWLIST and a.action in ALLOWLIST[a.device]
        else:
            assert r.actions == () and r.reply
    assert produced > 200          # the fuzz really exercised the success path


# ---------------- config ----------------
def test_default_and_repo_config_load():
    assert load_interpreter_config().led_names["led_1"][0] == "red"


def test_custom_colours_from_yaml(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("interpreter:\n  led_names:\n    led_1: [blue]\n    led_2: [white]\n    led_3: [orange]\n", encoding="utf-8-sig")
    cfg = load_interpreter_config(p)
    assert acts("turn on the blue light", cfg) == (Kind.ACTION, [("led_1", "on")])
    assert acts("turn on the white light", cfg) == (Kind.ACTION, [("led_2", "on")])
    assert acts("turn on the red light", cfg)[0] is Kind.AMBIGUOUS      # red is no longer a known colour
    assert interpret("turn on the light", cfg).reply == "Which light? blue, white or orange?"


@pytest.mark.parametrize("body", [
    "interpreter:\n  led_name: {}\n",
    "interpreter:\n  led_names:\n    led_9: [red]\n",
    "interpreter:\n  led_names:\n    led_1: [red]\n    led_2: [red]\n",
    "interpreter:\n  led_names:\n    led_1: []\n",
    "interpreter:\n  led_names:\n    led_1: [two words]\n",
    "interpreter:\n  max_actions: 0\n",
])
def test_config_rejects_bad(tmp_path, body):
    p = tmp_path / "s.yaml"
    p.write_text(body)
    with pytest.raises(InterpreterConfigError):
        load_interpreter_config(p)


# ---------------- cli ----------------
def test_cli_one_sentence(capsys):
    assert cli_main(["turn on the red light"]) == 0
    out = capsys.readouterr().out
    assert "led_1 -> on" in out and "Red light on." in out


# ---------------- patch 09d: questions about state are never commands ----------------
@pytest.mark.parametrize("text", [
    "is the red light on", "is the buzzer on", "are the lights off", "is the speaker on",
    "are all the lights on", "was the green light blinking", "is the red light on please",
])
def test_state_questions_are_status_not_actions(text):
    r = interpret(text, CFG)
    assert r.kind is Kind.STATUS and r.actions == ()


@pytest.mark.parametrize("text", ["turn on the speaker", "turn the sound down", "what is that noise"])
def test_speaker_sound_noise_are_not_the_buzzer(text):
    r = interpret(text, CFG)
    assert r.actions == () and not any(a.device == "buzzer" for a in r.actions)


@pytest.mark.parametrize("text,expected", [
    ("please buzz the buzzer", [("buzzer", "beep")]),
    ("turn on the buzzer", [("buzzer", "beep")]),
    ("turn the buzzer off", [("buzzer", "stop")]),
    ("sound the alarm", [("buzzer", "siren")]),
])
def test_buzzer_commands_still_work(text, expected):
    assert acts(text) == (Kind.ACTION, expected)
