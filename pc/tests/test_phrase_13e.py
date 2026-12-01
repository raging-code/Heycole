"""Part 13e: Tagalog verbs misspelled by Whisper, a listen window that no longer expires mid-sentence,
and no second transcription for text the phrase gate already has."""
import queue
import types

import numpy as np

from app.asr import Outcome, Transcriber, Transcript, VoiceInput
from app.interpreter import InterpreterConfig, Kind, interpret
from app.interpreter.tagalog import fix_misheard_verbs, to_english
from app.verification import AttemptTracker, Band
from app.wakeword import PhraseGate, WakeWordConfig
from app.wakeword.gate import CommandUtterance
from app.audio.segmenter import Utterance
from tests.test_asr import CFG, NAMES, FakeBackend, FakeVerifier, audio, seg
from tests.test_phrase_gate import ACFG, CMD_NAMES, FakeTranscriber

SR = 16000


# ---------------- misspelled Tagalog verbs ----------------
def test_misheard_verbs_are_repaired():
    for heard, fixed in [("panderin mo ang red led", "turn on red led"),      # the one from the real session
                         ("pandarin mo ang red led", "turn on red led"),
                         ("pailawen mo ang berde", "turn on berde"),
                         ("patayen ang pula", "turn off pula"),
                         ("bukasan mo yung ilaw", "turn on light")]:
        assert to_english(heard) == fixed, heard


def test_english_and_unrelated_words_are_left_alone():
    for text in ["turn on the red light", "blink the yellow led", "please switch everything off",
                 "status of the buzzer", "what is happening", "brightness button toggle", "payla yellow"]:
        assert fix_misheard_verbs(text) == text


def test_misheard_verb_still_only_reaches_the_allowlist():
    r = interpret("panderin mo ang red LED", InterpreterConfig())
    assert r.kind is not Kind.UNKNOWN and [(a.device, a.action) for a in r.actions] == [("led_1", "on")]


# ---------------- the listen window ----------------
def fake_pipe(frames_seen, speaking=False, pending=False):
    q = queue.Queue()
    if pending:
        q.put(object())
    return types.SimpleNamespace(segmenter=types.SimpleNamespace(frames_seen=frames_seen, speaking=speaking),
                                 add_reset_hook=lambda fn: None, _out=q)


def utt(start, end, secs=1.0):
    n = int(secs * SR)
    return Utterance(audio=np.ones(n, np.int16), sample_rate=SR, started_at=0.0, duration_s=secs, reason="silence",
                     speech_ms=int(secs * 1000), start_frame=start, end_frame=end)


def armed_gate(pipe, tr):
    g = PhraseGate(pipe, tr, ACFG, WakeWordConfig(phrase_join_fragments=True), CMD_NAMES)
    g._set_armed(100, types.SimpleNamespace(), utt(50, 80))
    return g


def test_window_does_not_expire_while_the_command_is_being_said_or_is_queued():
    for kw in (dict(speaking=True), dict(pending=True)):
        g = armed_gate(fake_pipe(500, **kw), FakeTranscriber())
        g._expire()
        assert g._armed_until == 100, kw                      # past the end of the window, but the command is in progress


def test_window_expires_when_nothing_is_going_on():
    g = armed_gate(fake_pipe(500), FakeTranscriber())
    g._expire()
    assert g._armed_until == -1


def test_command_started_inside_the_window_is_consumed_even_if_it_ends_after_it():
    t = FakeTranscriber("should not be read")
    g = armed_gate(fake_pipe(500), t)
    c = g._judge(utt(90, 200, 3.0))
    assert c is not None and c.command_audio is not None and len(c.command_audio) == 3 * SR and t.calls == 0


def test_utterance_that_starts_after_the_window_is_not_a_command_and_disarms():
    t = FakeTranscriber("hello there")
    g = armed_gate(fake_pipe(500), t)
    assert g._judge(utt(101, 200)) is None
    assert g._armed_until == -1 and t.calls == 1             # judged like any other speech: needs "Hey Cole" again


# ---------------- no second transcription ----------------
def cmd(**kw):
    base = dict(utterance=types.SimpleNamespace(audio=audio(), sample_rate=SR), followup=False)
    base.update(kw)
    return types.SimpleNamespace(**base)


def vi(backend):
    return VoiceInput(FakeVerifier([Band.ACCEPTED]), AttemptTracker(3), Transcriber(CFG, backend), NAMES)


def test_text_the_gate_already_has_is_not_transcribed_again():
    b = FakeBackend([seg("something else")])
    o = vi(b).process(cmd(transcript=Transcript("Hey Cole, pailawin mo ang red LED.", True, "ok", 2.0, 0.5)))
    assert o.kind is Outcome.COMMAND and o.text == "pailawin mo ang red LED." and b.calls == 0


def test_joined_fragments_transcribe_only_the_rest():
    b = FakeBackend([seg("Pailawin mo ang red LED.")])
    rest = audio(1.2)
    o = vi(b).process(cmd(command_audio=rest))
    assert o.kind is Outcome.COMMAND and o.text == "Pailawin mo ang red LED." and b.calls == 1
    assert len(b.last_audio) == len(rest)                     # not the joined "Hey Cole" + rest audio


def test_without_the_new_fields_nothing_changes():
    b = FakeBackend([seg("Hey Cole, turn on the red light.")])
    o = vi(b).process(cmd())
    assert o.text == "turn on the red light." and b.calls == 1 and len(b.last_audio) == len(audio())
