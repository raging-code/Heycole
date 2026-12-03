"""Part 17: fast-command hint and more one-word wake spellings."""
from app.asr import load_asr_config, strip_wake_phrase
from app.asr.config import ASRConfig
from app.wakeword import match_wake_phrase

NAMES = ["cole", "coal", "kohl", "col", "jarvis", "coll", "kol", "kole", "cohl", "goal", "gold", "cold"]


def test_more_fused_spellings_wake():
    for text in ("Heikol", "Hicole.", "Haicol", "hikohl turn on the red LED"):
        assert match_wake_phrase(text, NAMES) is not None, text
    assert strip_wake_phrase("Heikol turn off red LED", NAMES) == "turn off red LED"


def test_ordinary_words_still_do_not_wake():
    for text in ("Nicole.", "hi colleen", "hicks called", "high cold front", "he called me"):
        assert match_wake_phrase(text, NAMES) is None, text


def test_fast_prompt_is_a_vocabulary_hint_not_a_command():
    p = ASRConfig().fast_command_prompt
    assert p and "led" in p.lower()
    for verb in ("turn", "blink", "switch", "toggle", "beep"):
        assert verb not in p.lower()       # if Whisper ever echoed it, no action could come out of it
    assert load_asr_config().fast_command_prompt == p
