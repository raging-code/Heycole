"""Part 15: the fast path (small model's text is used when it is a clear action; the full model is the fallback)."""
import types

from app.asr import Outcome, Transcriber, Transcript, VoiceInput
from app.asr.config import ASRConfig
from app.interpreter import InterpreterConfig, Kind
from app.verification import AttemptTracker, Band
from app.wakeword import PhraseGate, WakeWordConfig
from tests.test_asr import CFG, NAMES, FakeBackend, FakeVerifier, audio, seg
from tests.test_phrase_gate import ACFG, CMD_NAMES, FakeTranscriber
from tests.test_phrase_13e import fake_pipe, utt

ICFG = InterpreterConfig()


def is_action(text):
    from app.interpreter import interpret
    return interpret(text, ICFG).kind is Kind.ACTION


def tr(text):
    return Transcript(text, True, "ok", 2.0, 0.4)


def cmd(**kw):
    base = dict(utterance=types.SimpleNamespace(audio=audio(), sample_rate=16000), followup=False)
    base.update(kw)
    return types.SimpleNamespace(**base)


def vi(full, fast_text=None):
    fast = Transcriber(CFG, FakeBackend([seg(fast_text)] if fast_text else []))
    v = VoiceInput(FakeVerifier([Band.ACCEPTED]), AttemptTracker(3), Transcriber(CFG, full), NAMES,
                   fast_transcriber=fast, fast_accept=is_action)
    return v, fast


def test_fast_text_that_is_a_clear_action_skips_the_full_model():
    full = FakeBackend([seg("should not run")])
    v, _ = vi(full)
    o = v.process(cmd(fast_transcript=tr("Hey, Cole. Turn off the red LED.")))
    assert o.kind is Outcome.COMMAND and o.text == "Turn off the red LED." and full.calls == 0 and v.last_path == "fast"


def test_fast_text_that_is_not_an_action_falls_back_to_the_full_model():
    full = FakeBackend([seg("Pailawin mo ang red LED.")])
    v, _ = vi(full)
    o = v.process(cmd(fast_transcript=tr("Hey, Cole. Pie la when mo ang red LED.")))
    assert o.text == "Pailawin mo ang red LED." and full.calls == 1 and v.last_path == "full"


def test_followup_audio_is_tried_with_the_fast_model_first():
    full = FakeBackend([seg("should not run")])
    v, fast = vi(full, "Turn on the green LED.")
    o = v.process(cmd(followup=True))
    assert o.text == "Turn on the green LED." and full.calls == 0 and fast.backend.calls == 1


def test_followup_that_the_fast_model_cannot_read_costs_one_extra_pass_then_uses_the_full_model():
    full = FakeBackend([seg("Paandarin mo ang green LED.")])
    v, fast = vi(full, "pa and are in mo")
    o = v.process(cmd(followup=True))
    assert o.text == "Paandarin mo ang green LED." and full.calls == 1 and fast.backend.calls == 1


def test_a_failed_speaker_check_never_reaches_either_model():
    full = FakeBackend([seg("x")])
    fast = Transcriber(CFG, FakeBackend([seg("Turn on the red LED.")]))
    v = VoiceInput(FakeVerifier([Band.FAILED]), AttemptTracker(3), Transcriber(CFG, full), NAMES,
                   fast_transcriber=fast, fast_accept=is_action)
    o = v.process(cmd(fast_transcript=tr("Hey Cole turn on the red LED")))
    assert o.kind is Outcome.REJECTED and full.calls == 0 and fast.backend.calls == 0


def test_without_a_fast_model_nothing_changes():
    full = FakeBackend([seg("Hey Cole, turn on the red light.")])
    v = VoiceInput(FakeVerifier([Band.ACCEPTED]), AttemptTracker(3), Transcriber(CFG, full), NAMES)
    o = v.process(cmd())
    assert o.text == "turn on the red light." and full.calls == 1 and v.last_path == "full"


def test_gate_hands_over_the_small_models_text_without_calling_it_the_full_text():
    g = PhraseGate(fake_pipe(500), FakeTranscriber("Hey, Cole. Turn off the red LED."), ACFG,
                   WakeWordConfig(phrase_join_fragments=True), CMD_NAMES)
    g.reuse_transcript = False
    c = g._judge(utt(10, 60, 3.0))
    assert c is not None and c.transcript is None and c.fast_transcript.text == "Hey, Cole. Turn off the red LED."
    g2 = PhraseGate(fake_pipe(500), FakeTranscriber("Hey, Cole. Turn off the red LED."), ACFG,
                    WakeWordConfig(phrase_join_fragments=True), CMD_NAMES)
    c2 = g2._judge(utt(10, 60, 3.0))
    assert c2.transcript is not None and c2.fast_transcript is None


def test_config_has_the_switch_and_defaults_on():
    assert ASRConfig().fast_command_path is True
