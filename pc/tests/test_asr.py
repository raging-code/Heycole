import types

import numpy as np
import pytest

from app.asr import (ASRConfig, ASRConfigError, ASRModelMissing, Outcome, RawSegment, Transcriber,
                     VoiceInput, load_asr_config, strip_wake_phrase)
from app.asr.__main__ import main as cli_main
from app.asr.transcriber import FasterWhisperBackend, model_present
from app.asr.wavfile import read_wav_16k
from app.audio.wavio import save_wav
from app.verification import AttemptTracker, Band, VerificationResult
from app.verification.quality import QualityReport

SR = 16000
CFG = ASRConfig()


def audio(seconds=1.5, amp=0.1):
    t = np.arange(int(SR * seconds)) / SR
    return (np.sin(2 * np.pi * 220 * t) * amp * 32767).astype(np.int16)


def seg(text, nsp=0.01, lp=-0.3, cr=1.2):
    return RawSegment(text, nsp, lp, cr)


class FakeBackend:
    def __init__(self, segments=(), lang="en"):
        self.segments, self.lang, self.calls, self.last_audio = list(segments), lang, 0, None

    def transcribe(self, a, cfg):
        self.calls += 1
        self.last_audio = a
        return list(self.segments), self.lang


# ---------------- config ----------------
def test_config_defaults_and_yaml(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("asr:\n  model_size: base.en\n  beam_size: 5\n  primary_model: qwen3-asr-0.6b\n"
                 "  fallback_model: whisper.cpp\n  model_dir: ./data/models/asr/\n", encoding="utf-8-sig")
    c = load_asr_config(p)
    assert (c.model_size, c.beam_size, c.language) == ("base.en", 5, "en")
    assert c.model_path().name == "faster-whisper-base.en"


def test_repo_system_yaml_loads():
    assert load_asr_config().engine == "faster-whisper"


@pytest.mark.parametrize("body", [
    "asr:\n  modle_size: small\n", "asr:\n  engine: qwen\n", "asr:\n  model_size: small.en\n  language: fr\n",
    "asr:\n  beam_size: 0\n", "asr:\n  no_speech_threshold: 0\n", "asr:\n  wake_phrase_names: []\n"])
def test_config_rejects_bad(tmp_path, body):
    p = tmp_path / "s.yaml"
    p.write_text(body)
    with pytest.raises(ASRConfigError):
        load_asr_config(p)


# ---------------- transcriber ----------------
def test_transcribe_joins_segments_and_converts_int16():
    b = FakeBackend([seg(" Hey Cole, "), seg("turn on  the red light. ")])
    tr = Transcriber(CFG, b).transcribe(audio(), SR)
    assert tr.ok and tr.text == "Hey Cole, turn on the red light." and tr.language == "en"
    assert b.last_audio.dtype == np.float32 and abs(b.last_audio).max() <= 1.0


def test_too_short_audio_never_reaches_model():
    b = FakeBackend([seg("x")])
    tr = Transcriber(CFG, b).transcribe(audio(0.1), SR)
    assert not tr.ok and tr.reason == "too_short" and b.calls == 0


def test_non_speech_segments_are_dropped():
    b = FakeBackend([seg("Thank you.", nsp=0.9, lp=-1.5)])
    tr = Transcriber(CFG, b).transcribe(audio(), SR)
    assert not tr.ok and tr.reason == "no_speech"


def test_one_threshold_alone_does_not_drop_a_segment():
    keep_a = Transcriber(CFG, FakeBackend([seg("blink the led", nsp=0.9, lp=-0.2)])).transcribe(audio(), SR)
    keep_b = Transcriber(CFG, FakeBackend([seg("blink the led", nsp=0.1, lp=-1.5)])).transcribe(audio(), SR)
    assert keep_a.ok and keep_b.ok


def test_repetition_hallucination_rejected():
    tr = Transcriber(CFG, FakeBackend([seg("la la la la la la", cr=3.5)])).transcribe(audio(), SR)
    assert not tr.ok and tr.reason == "hallucination"


def test_empty_and_wrong_rate():
    assert Transcriber(CFG, FakeBackend([])).transcribe(audio(), SR).reason == "no_speech"
    with pytest.raises(ValueError):
        Transcriber(CFG, FakeBackend()).transcribe(audio(), 8000)


def test_warmup_runs_the_backend():
    b = FakeBackend([])
    Transcriber(CFG, b).warmup()
    assert b.calls == 1


def test_missing_model_gives_clear_error(tmp_path):
    cfg = ASRConfig(model_dir=str(tmp_path / "none"))
    assert not model_present(cfg.model_path())
    with pytest.raises(ASRModelMissing, match="download"):
        Transcriber(cfg).transcribe(audio(), SR)


def test_model_present_needs_all_files(tmp_path):
    for f in ("config.json", "model.bin", "tokenizer.json"):
        (tmp_path / f).write_bytes(b"x")
    assert not model_present(tmp_path)
    (tmp_path / "vocabulary.json").write_bytes(b"x")
    assert model_present(tmp_path)


# ---------------- wake phrase stripping ----------------
NAMES = ["cole", "coal", "kohl", "col", "jarvis"]


@pytest.mark.parametrize("text,expected", [
    ("Hey Cole, turn on the red light.", "turn on the red light."),
    ("hey coal turn on the light", "turn on the light"),
    ("Hey, Cole. Blink the green light", "Blink the green light"),
    ("Okay Cole blink", "blink"),
    ("Hey Jarvis, all lights off", "all lights off"),
    ("Cole, make it beep", "make it beep"),
    ("turn on the red light", "turn on the red light"),
    ("They cole it a day", "They cole it a day"),
    ("Hey Cole.", ""),
    ("hey cole", ""),
    ("  Hey Cole,   beep twice ", "beep twice"),
    ("Hey Colette, hello", "Hey Colette, hello"),
])
def test_strip_wake_phrase(text, expected):
    assert strip_wake_phrase(text, NAMES) == expected


def test_strip_only_at_start():
    assert strip_wake_phrase("please say hey cole to me", NAMES) == "please say hey cole to me"


# ---------------- voice input chain ----------------
class FakeVerifier:
    def __init__(self, bands):
        self.bands, self.calls = list(bands), 0

    def verify_utterance(self, utt):
        self.calls += 1
        b = self.bands.pop(0)
        if b is Band.VERY_LOW:
            return VerificationResult(b, None, QualityReport(False, "too_quiet", 1.5, 0.001, 0.0))
        return VerificationResult(b, None if b is Band.NOT_ENROLLED else 0.5, None)


def command(followup=False):
    return types.SimpleNamespace(utterance=types.SimpleNamespace(audio=audio(), sample_rate=SR), followup=followup)


def chain(bands, segments=(seg("Hey Cole, turn on the red light."),)):
    backend = FakeBackend(segments)
    return VoiceInput(FakeVerifier(bands), AttemptTracker(3), Transcriber(CFG, backend), NAMES), backend


def test_chain_accepted_returns_stripped_command():
    vi, b = chain([Band.ACCEPTED])
    o = vi.process(command())
    assert o.kind is Outcome.COMMAND and o.text == "turn on the red light." and b.calls == 1


def test_chain_followup_text_is_not_stripped():
    vi, _ = chain([Band.ACCEPTED], [seg("Cole's light, on")])
    assert vi.process(command(followup=True)).text == "Cole's light, on"


def test_chain_never_transcribes_unverified_voices():
    vi, b = chain([Band.FAILED, Band.VERY_LOW, Band.NOT_ENROLLED])
    kinds = [vi.process(command()).kind for _ in range(3)]
    assert kinds == [Outcome.REJECTED, Outcome.RETRY, Outcome.NOT_ENROLLED] and b.calls == 0


def test_chain_very_low_does_not_count_and_hint_is_spoken():
    vi, _ = chain([Band.VERY_LOW])
    o = vi.process(command())
    assert o.kind is Outcome.RETRY and "louder" in o.hint
    assert vi.tracker.consecutive_failures == 0


def test_chain_locks_after_three_failures_then_owner_unlocks():
    vi, b = chain([Band.FAILED, Band.FAILED, Band.FAILED, Band.FAILED, Band.ACCEPTED])
    kinds = [vi.process(command()).kind for _ in range(4)]
    assert kinds == [Outcome.REJECTED, Outcome.REJECTED, Outcome.LOCKED, Outcome.LOCKED] and b.calls == 0
    o = vi.process(command())
    assert o.kind is Outcome.COMMAND and not o.locked and b.calls == 1


def test_chain_no_speech_when_transcript_empty_or_only_wake_phrase():
    vi, _ = chain([Band.ACCEPTED], [])
    assert vi.process(command()).kind is Outcome.NO_SPEECH
    vi, _ = chain([Band.ACCEPTED], [seg("Hey Cole.")])
    assert vi.process(command()).kind is Outcome.NO_SPEECH


# ---------------- wav + cli ----------------
def test_read_wav_roundtrip_and_resample(tmp_path):
    a = audio(1.0)
    save_wav(tmp_path / "a.wav", a, SR)
    got, rate = read_wav_16k(tmp_path / "a.wav")
    assert rate == SR and np.array_equal(got, a)
    save_wav(tmp_path / "b.wav", a[::2], 8000)
    got, rate = read_wav_16k(tmp_path / "b.wav")
    assert rate == SR and abs(len(got) - SR) <= 1


def test_cli_status_and_missing_model(tmp_path, monkeypatch, capsys):
    cfg = tmp_path / "s.yaml"
    cfg.write_text(f"asr:\n  model_dir: '{(tmp_path / 'm').as_posix()}'\n")
    monkeypatch.setenv("HEYCOLE_SYSTEM_CONFIG", str(cfg))
    assert cli_main(["status"]) == 0 and "NOT downloaded" in capsys.readouterr().out
    save_wav(tmp_path / "a.wav", audio(), SR)
    assert cli_main(["file", str(tmp_path / "a.wav")]) == 1
    assert "download" in capsys.readouterr().out
