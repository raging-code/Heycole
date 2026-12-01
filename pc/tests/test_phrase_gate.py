"""Part 13a: waking Cole by the spoken phrase (speech-to-text) instead of a trained wake-word model."""
import types

import numpy as np
import pytest

from app.asr import ASRConfig, Outcome, Transcriber, Transcript, VoiceInput
from app.audio import AudioPipeline, EnergyVad
from app.audio.capture import MicStream
from app.verification import AttemptTracker, Band
from app.wakeword import PhraseGate, WakeWordConfig, effective_mode, load_wakeword_config, match_wake_phrase
from app.wakeword.config import WakeConfigError, phrase_description
from tests.test_asr import CFG, NAMES, FakeBackend, FakeVerifier, seg
from tests.test_wakeword import ACFG, FakeStream, silence, speech

CMD_NAMES = ["cole", "coal", "kohl", "col", "jarvis"]


# ---------------- phrase matching (text only) ----------------
def test_match_wake_phrase_returns_what_follows():
    cases = {
        "Hey Cole, turn on the red light.": "turn on the red light.",
        "hey cole turn on the red light": "turn on the red light",
        "Hey, Cole. Lights off": "Lights off",
        "Okay Cole lights off": "lights off",
        "Cole, stop": "stop",
        "Hey Coal.": "",
        "Hey Kohl": "",
        "hey jarvis blink the yellow one": "blink the yellow one",
    }
    for text, rest in cases.items():
        assert match_wake_phrase(text, CMD_NAMES) == rest, text


def test_match_wake_phrase_ignores_everything_else():
    for text in ["turn on the red light", "", "   ", None, "I told Cole about it", "Hey Colette, hi",
                 "what a cold day", "the coal mine"]:
        assert match_wake_phrase(text, CMD_NAMES) is None, text


# ---------------- config ----------------
def test_config_mode_defaults_to_model_and_is_validated(tmp_path):
    assert WakeWordConfig().mode == "model"                       # old behaviour unless system.yaml says otherwise
    p = tmp_path / "s.yaml"
    for body in ["wakeword:\n  mode: loud\n", "wakeword:\n  phrase_max_utterance_seconds: 0\n"]:
        p.write_text(body)
        with pytest.raises(WakeConfigError):
            load_wakeword_config(p)
    p.write_text("wakeword:\n  mode: phrase\n  phrase_debug: true\n  phrase_max_utterance_seconds: 6\n")
    c = load_wakeword_config(p)
    assert (c.mode, c.phrase_debug, c.phrase_max_utterance_seconds) == ("phrase", True, 6.0)


def test_repo_system_yaml_uses_auto():
    assert load_wakeword_config().mode == "auto"


def test_effective_mode_auto_switches_to_the_model_once_it_exists(tmp_path):
    model = tmp_path / "hey_cole.onnx"
    auto = WakeWordConfig(model_path=str(model), mode="auto")
    assert effective_mode(auto) == "phrase"                       # no model file yet
    model.write_bytes(b"x")
    assert effective_mode(auto) == "model"                        # trained model found
    assert effective_mode(WakeWordConfig(model_path=str(model), mode="phrase")) == "phrase"
    assert effective_mode(WakeWordConfig(model_path=str(tmp_path / "none.onnx"), mode="model")) == "model"
    assert "hey cole" in phrase_description(auto)


# ---------------- the gate, through the real pipeline ----------------
class FakeTranscriber:
    """Returns the scripted texts in order ('' = nothing usable); counts how many utterances were transcribed."""

    def __init__(self, *texts):
        self.texts, self.calls = list(texts), 0

    def transcribe(self, audio, rate):
        self.calls += 1
        t = self.texts.pop(0) if self.texts else ""
        return Transcript(t, bool(t), "ok" if t else "no_speech", len(audio) / rate, 0.0)


class Rig:
    def __init__(self, transcriber, **wcfg):
        self.mic = MicStream(ACFG, stream_factory=lambda **k: FakeStream())
        self.pipe = AudioPipeline(ACFG, vad=EnergyVad(ACFG), mic=self.mic, speaker=None)
        self.tr = transcriber
        self.wakes, self.states, self.ignored = [], [], []
        self.gate = PhraseGate(self.pipe, transcriber, ACFG, WakeWordConfig(**wcfg), CMD_NAMES,
                               on_wake=self.wakes.append, on_state=self.states.append, on_ignored=self.ignored.append)
        self.pipe.start()

    def push(self, frames):
        for f in frames:
            self.mic._callback(f.reshape(-1, 1), ACFG.frame_samples, None, None)

    def stop(self):
        self.pipe.stop()


def test_wake_phrase_and_command_in_one_breath():
    r = Rig(FakeTranscriber("Hey Cole, turn on the red light."))
    r.push(silence(10) + speech(40) + silence(40))
    c = r.gate.get_command(timeout=3)
    r.stop()
    assert c is not None and c.followup is False and c.wake_offset_s == 0.0
    assert c.seconds_after_wake >= 0.6 and len(r.wakes) == 1 and r.wakes[0].score == 1.0
    assert r.wakes[0].model == "phrase:hey cole"


def test_speech_without_the_phrase_is_dropped():
    r = Rig(FakeTranscriber("turn on the red light"))
    r.push(silence(5) + speech(30) + silence(40))
    assert r.gate.get_command(timeout=1.0) is None
    r.stop()
    assert r.gate.ignored_utterances == 1 and r.wakes == []
    assert r.ignored == ["turn on the red light"]                 # only reported because on_ignored was given


def test_unusable_audio_is_dropped_quietly():
    r = Rig(FakeTranscriber(""))
    r.push(silence(5) + speech(30) + silence(40))
    assert r.gate.get_command(timeout=1.0) is None
    r.stop()
    assert r.gate.ignored_utterances == 1 and r.ignored == []


def test_phrase_alone_then_followup_is_not_transcribed_again():
    t = FakeTranscriber("Hey Cole.")
    r = Rig(t)
    r.push(silence(5) + speech(14) + silence(40))
    assert r.gate.get_command(timeout=1.0) is None
    assert r.states == ["awaiting_command"] and len(r.wakes) == 1
    r.push(silence(5) + speech(30) + silence(40))
    c = r.gate.get_command(timeout=3)
    r.stop()
    assert c is not None and c.followup is True and c.wake is r.wakes[0]
    assert r.states == ["awaiting_command", "idle"]
    assert t.calls == 1                                           # the follow-up is left for the voice chain


def test_followup_window_expires():
    t = FakeTranscriber("Hey Cole.", "turn on the red light")
    r = Rig(t, listen_window_seconds=1.0)
    r.push(silence(5) + speech(14) + silence(40))
    assert r.gate.get_command(timeout=1.0) is None
    r.push(silence(60))
    assert r.gate.get_command(timeout=1.0) is None
    assert r.states[-1] == "idle"
    r.push(speech(30) + silence(40))                              # too late: needs the phrase again
    assert r.gate.get_command(timeout=1.0) is None
    r.stop()
    assert r.gate.ignored_utterances == 1


def test_long_speech_is_skipped_without_transcribing():
    t = FakeTranscriber("Hey Cole, turn on the red light.")
    r = Rig(t, phrase_max_utterance_seconds=0.5)
    r.push(silence(5) + speech(40) + silence(40))                 # about 1.3 s
    assert r.gate.get_command(timeout=1.0) is None
    r.stop()
    assert t.calls == 0 and r.gate.ignored_utterances == 1


def test_reset_clears_the_armed_state():
    r = Rig(FakeTranscriber("Hey Cole."))
    r.push(silence(5) + speech(14) + silence(40))
    r.gate.get_command(timeout=1.0)
    assert r.states == ["awaiting_command"]
    r.gate.reset()
    r.stop()
    assert r.states[-1] == "idle"


def test_a_failing_on_ignored_callback_cannot_break_the_gate():
    r = Rig(FakeTranscriber("hello there"))
    r.gate.on_ignored = lambda text: 1 / 0
    r.push(silence(5) + speech(30) + silence(40))
    assert r.gate.get_command(timeout=1.0) is None
    r.stop()
    assert r.gate.ignored_utterances == 1


# ---------------- through the voice chain ----------------
def test_voice_chain_removes_the_phrase_from_the_text_when_there_is_no_timing():
    a = (np.random.default_rng(1).standard_normal(16000 * 2) * 3000).astype(np.int16)
    utt = types.SimpleNamespace(audio=a, sample_rate=16000, duration_s=2.0)
    cmd = types.SimpleNamespace(utterance=utt, followup=False, wake_offset_s=0.0)
    b = FakeBackend([seg("Hey Cole, turn on the red light.")])
    vi = VoiceInput(FakeVerifier([Band.ACCEPTED]), AttemptTracker(3), Transcriber(CFG, b), NAMES)
    o = vi.process(cmd)
    assert o.kind is Outcome.COMMAND and o.text == "turn on the red light." and o.cut_s == 0.0
    assert len(b.last_audio) == len(a)                            # nothing was cut: no wake timing exists
