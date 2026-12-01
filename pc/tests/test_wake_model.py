"""Part 14: a smaller model that only listens for "Hey Cole"; commands still use the full model."""
import types

import numpy as np
import pytest

from app.asr import ASRConfig, ASRConfigError, Outcome, Transcriber, VoiceInput, load_asr_config
from app.verification import AttemptTracker, Band
from app.wakeword import PhraseGate, WakeWordConfig
from app.audio.segmenter import Utterance
from tests.test_asr import CFG, NAMES, FakeBackend, FakeVerifier, audio, seg
from tests.test_phrase_gate import ACFG, CMD_NAMES, FakeTranscriber
from tests.test_phrase_13e import fake_pipe, utt


def test_default_is_unchanged_and_yaml_is_read(tmp_path):
    assert ASRConfig().wake_model_size == ""
    p = tmp_path / "s.yaml"
    p.write_text("asr:\n  model_size: small\n  language: null\n  wake_model_size: base\n")
    c = load_asr_config(p)
    w = c.wake_config()
    assert (c.model_size, w.model_size, w.initial_prompt) == ("small", "base", "")
    assert w.language == "en" and w.beam_size == c.beam_size and w.model_path().name == "faster-whisper-base"


def test_english_only_wake_model_needs_english(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("asr:\n  model_size: small\n  language: null\n  wake_model_size: base.en\n  wake_language: tl\n")
    with pytest.raises(ASRConfigError):
        load_asr_config(p)


def test_repo_system_yaml_loads():
    assert load_asr_config().wake_config().model_size == load_asr_config().wake_model_size


def gate_for(reuse):
    g = PhraseGate(fake_pipe(0), FakeTranscriber("Hey Cole, pailawin mo ang red LED."), ACFG, WakeWordConfig(), CMD_NAMES)
    g.reuse_transcript = reuse
    return g


def test_gate_hands_on_its_text_only_when_it_is_the_same_model():
    assert gate_for(True)._judge(utt(0, 40, 2.0)).transcript is not None
    assert gate_for(False)._judge(utt(0, 40, 2.0)).transcript is None      # the full model reads the command instead


def test_command_is_then_transcribed_by_the_full_model():
    b = FakeBackend([seg("Hey Cole, pailawin mo ang red LED.")])
    vi = VoiceInput(FakeVerifier([Band.ACCEPTED]), AttemptTracker(3), Transcriber(CFG, b), NAMES)
    c = gate_for(False)._judge(utt(0, 40, 2.0))
    o = vi.process(types.SimpleNamespace(utterance=c.utterance, followup=c.followup, transcript=c.transcript,
                                         command_audio=c.command_audio))
    assert o.kind is Outcome.COMMAND and o.text == "pailawin mo ang red LED." and b.calls == 1
