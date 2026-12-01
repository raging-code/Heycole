"""Part 13c: a short "Hey Cole ..." fragment is joined with the next utterance instead of being judged alone."""
import pytest

from app.wakeword import WakeWordConfig, load_wakeword_config
from app.wakeword.config import WakeConfigError
from tests.test_phrase_gate import FakeTranscriber, Rig
from tests.test_wakeword import silence, speech

JOIN = dict(phrase_join_fragments=True, phrase_min_command_seconds=1.0)


def test_short_fragment_with_words_waits_for_the_rest_and_is_joined():
    t = FakeTranscriber("Hey Cole, pailawin mo nga")            # ~0.8 s: said "Hey Cole, <start of command>" and paused
    r = Rig(t, **JOIN)
    r.push(silence(5) + speech(14) + silence(60))
    assert r.gate.get_command(timeout=1.0) is None                # not delivered alone (it would be "too short")
    assert r.states == ["awaiting_command"] and len(r.wakes) == 1
    r.push(silence(5) + speech(30) + silence(60))
    c = r.gate.get_command(timeout=3)
    r.stop()
    assert c is not None and c.followup is False and c.wake_offset_s == 0.0
    assert c.utterance.duration_s > 1.9                           # both pieces and the gap: long enough for the speaker check
    assert r.states == ["awaiting_command", "idle"] and t.calls == 1      # the rest is transcribed by the voice chain


def test_wake_alone_then_command_is_joined():
    r = Rig(FakeTranscriber("Hey Cole."), **JOIN)
    r.push(silence(5) + speech(14) + silence(60))
    assert r.gate.get_command(timeout=1.0) is None
    r.push(silence(5) + speech(14) + silence(60))                 # a short command: ~0.8 s on its own
    c = r.gate.get_command(timeout=3)
    r.stop()
    assert c is not None and c.followup is False and c.utterance.duration_s > 1.6


def test_a_long_sentence_in_one_breath_is_delivered_at_once():
    r = Rig(FakeTranscriber("Hey Cole, pailawin mo yung red LED."), **JOIN)
    r.push(silence(5) + speech(40) + silence(60))
    c = r.gate.get_command(timeout=3)
    r.stop()
    assert c is not None and c.followup is False and r.states == []


def test_join_is_off_by_default_and_then_nothing_changes():
    assert WakeWordConfig().phrase_join_fragments is False and WakeWordConfig().phrase_min_command_seconds == 0.0
    r = Rig(FakeTranscriber("Hey Cole."))
    r.push(silence(5) + speech(14) + silence(60))
    assert r.gate.get_command(timeout=1.0) is None
    r.push(silence(5) + speech(30) + silence(60))
    c = r.gate.get_command(timeout=3)
    r.stop()
    assert c is not None and c.followup is True


def test_fragment_is_forgotten_when_the_window_expires():
    r = Rig(FakeTranscriber("Hey Cole, pailawin", "hello"), listen_window_seconds=1.0, **JOIN)
    r.push(silence(5) + speech(14) + silence(60))
    assert r.gate.get_command(timeout=1.0) is None
    r.push(silence(80))
    assert r.gate.get_command(timeout=1.0) is None and r.states[-1] == "idle"
    r.push(speech(30) + silence(60))                              # too late: must start with the phrase again
    assert r.gate.get_command(timeout=1.0) is None
    r.stop()


def test_on_heard_reports_every_transcript_and_a_failure_cannot_break_the_gate():
    r = Rig(FakeTranscriber("hello there", "Hey Cole, lights off please"), **JOIN)
    heard = []
    r.gate.on_heard = lambda text, secs: heard.append((text, round(secs, 1)))
    r.push(silence(5) + speech(30) + silence(60))
    assert r.gate.get_command(timeout=1.0) is None
    r.gate.on_heard = lambda text, secs: 1 / 0
    r.push(silence(5) + speech(40) + silence(60))
    c = r.gate.get_command(timeout=3)
    r.stop()
    assert heard[0][0] == "hello there" and c is not None


def test_config_validation(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("wakeword:\n  phrase_min_command_seconds: -1\n")
    with pytest.raises(WakeConfigError):
        load_wakeword_config(p)
    p.write_text("wakeword:\n  phrase_join_fragments: true\n  phrase_min_command_seconds: 1.0\n")
    c = load_wakeword_config(p)
    assert c.phrase_join_fragments is True and c.phrase_min_command_seconds == 1.0
