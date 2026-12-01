"""Part 16: "Hey Cole" written as one word, and the fast path remembers what the small model heard."""
import types

from app.asr import Transcriber, Transcript, VoiceInput, strip_wake_phrase
from app.verification import AttemptTracker, Band
from app.wakeword import match_wake_phrase
from tests.test_asr import CFG, FakeBackend, FakeVerifier, audio, seg

NAMES = ["cole", "coal", "kohl", "col", "jarvis", "coll", "kol", "kole", "cohl", "goal", "gold", "cold"]


def test_greeting_and_name_written_as_one_word_wake_cole():
    for text in ("HECOL", "Hekohl.", "FECOL", "Hecole", "hey cole", "HEYCOLE turn on the red light"):
        assert match_wake_phrase(text, NAMES) is not None, text
    assert strip_wake_phrase("Hecole turn on the red LED", NAMES) == "turn on the red LED"


def test_ordinary_words_still_do_not_wake():
    for text in ("They cole it a day", "hello colleen", "he called me", "heal the cold", "Hey Colder", "very cold", "cold"):
        assert match_wake_phrase(text, NAMES) is None, text


def test_the_fast_text_that_was_not_used_is_remembered():
    full = FakeBackend([seg("Turn off the red LED.")])
    fast = Transcriber(CFG, FakeBackend([seg("Turn off the red lead.")]))
    v = VoiceInput(FakeVerifier([Band.ACCEPTED]), AttemptTracker(3), Transcriber(CFG, full), NAMES,
                   fast_transcriber=fast, fast_accept=lambda t: "led" in t.lower())
    c = types.SimpleNamespace(utterance=types.SimpleNamespace(audio=audio(), sample_rate=16000), followup=True)
    o = v.process(c)
    assert o.text == "Turn off the red LED." and v.last_path == "full" and v.last_fast_text == "Turn off the red lead."
