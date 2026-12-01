"""Part 14c: more ways Whisper spells "Cole" (the real session produced "Hey, Coll.")."""
import yaml

from app.asr import load_asr_config
from app.wakeword import match_wake_phrase


def test_repo_names_include_the_new_spellings():
    names = load_asr_config().wake_phrase_names
    for n in ("coll", "kol", "kole", "cohl"):
        assert n in names
    for text in ("Hey, Coll.", "hey kol", "Hey Kole, lights off", "Okay cohl"):
        assert match_wake_phrase(text, names) is not None, text


def test_ordinary_speech_still_does_not_wake():
    names = load_asr_config().wake_phrase_names
    for text in ("Hey Colleen, hi", "what a cool day", "I'll call you", "the coll is down"):
        assert match_wake_phrase(text, names) is None, text
