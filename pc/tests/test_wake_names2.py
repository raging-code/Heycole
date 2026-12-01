"""Part 14d: the base wake model also writes "goal", "gold", "cold" for "Cole" (seen in a real session)."""
from app.asr import load_asr_config
from app.wakeword import match_wake_phrase


def test_repo_names_include_the_mishearings():
    names = load_asr_config().wake_phrase_names
    for n in ("goal", "gold", "cold"):
        assert n in names
    for text in ("Hey, goal.", "Hey, Gold.", "hey cold", "Hey Gold, turn on the red light"):
        assert match_wake_phrase(text, names) is not None, text


def test_no_greeting_and_longer_words_do_not_wake():
    names = load_asr_config().wake_phrase_names
    for text in ("very cold", "Hey, go, will", "it is cold today", "the gold ring", "Hey Golden, hi", "Hey Colder"):
        assert match_wake_phrase(text, names) is None, text
