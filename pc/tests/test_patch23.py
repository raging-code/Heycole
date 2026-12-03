"""Part 23: speed - shared models, automatic threads, parallel preload, pre-made replies (no real models needed)."""
import sys
import threading
import time
import types
from pathlib import Path

from app import model_cache
from app.asr.config import ASRConfig
from app.asr.transcriber import FasterWhisperBackend
from app.interpreter import interpret
from app.interpreter.config import InterpreterConfig
from app.startup import common_replies, start_preload
from app.tts.speaker import Speaker
from app.verification.config import VerificationConfig
from app.verification.embedder import EcapaEmbedder


class FakeWhisper:
    made = []

    def __init__(self, path, device="cpu", compute_type="int8", cpu_threads=0):
        time.sleep(0.05)
        self.path, self.cpu_threads = path, cpu_threads
        FakeWhisper.made.append(self)


def with_fake_whisper(fn):
    """Run fn with a fake faster_whisper module and a clean model cache."""
    old = sys.modules.get("faster_whisper")
    mod = types.ModuleType("faster_whisper")
    mod.WhisperModel = FakeWhisper
    sys.modules["faster_whisper"] = mod
    FakeWhisper.made = []
    model_cache.clear()
    try:
        return fn()
    finally:
        model_cache.clear()
        if old is None:
            sys.modules.pop("faster_whisper", None)
        else:
            sys.modules["faster_whisper"] = old


def model_files(tmp_path, size):
    d = tmp_path / ("faster-whisper-" + size)
    d.mkdir(parents=True, exist_ok=True)
    for name in ("config.json", "model.bin", "tokenizer.json", "vocabulary.json"):
        (d / name).write_text("x")


# ------------------------------------------------------------------ model cache
def test_a_model_is_loaded_once_even_when_two_threads_ask_at_once():
    model_cache.clear()
    calls = []

    def loader():
        calls.append(1)
        time.sleep(0.1)
        return object()

    got = []
    ts = [threading.Thread(target=lambda: got.append(model_cache.get_shared("k", loader))) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(calls) == 1 and len({id(x) for x in got}) == 1
    model_cache.clear()


def test_a_failed_load_is_not_cached():
    model_cache.clear()
    n = {"i": 0}

    def loader():
        n["i"] += 1
        if n["i"] == 1:
            raise RuntimeError("boom")
        return "ok"

    try:
        model_cache.get_shared("bad", loader)
        assert False
    except RuntimeError:
        pass
    assert model_cache.get_shared("bad", loader) == "ok"
    model_cache.clear()


def test_automatic_thread_count_stays_in_range():
    assert 2 <= model_cache.auto_threads(2, 8) <= 8
    assert 4 <= model_cache.auto_threads(4, 8) <= 8


# ------------------------------------------------------------------ Whisper
def test_two_listeners_on_the_same_model_share_one_copy_and_get_automatic_threads(tmp_path):
    def run():
        model_files(tmp_path, "base")
        wake = ASRConfig(model_size="base", language="en", model_dir=str(tmp_path), initial_prompt="")
        fast = ASRConfig(model_size="base", language="en", model_dir=str(tmp_path), initial_prompt="LED")
        a, b = FasterWhisperBackend(wake)._ensure(), FasterWhisperBackend(fast)._ensure()
        assert a is b and len(FakeWhisper.made) == 1
        assert 4 <= a.cpu_threads <= 8

    with_fake_whisper(run)


def test_a_thread_count_you_set_is_used_as_it_is(tmp_path):
    def run():
        model_files(tmp_path, "base")
        cfg = ASRConfig(model_size="base", language="en", model_dir=str(tmp_path), cpu_threads=3)
        assert FasterWhisperBackend(cfg)._ensure().cpu_threads == 3

    with_fake_whisper(run)


def test_different_model_sizes_are_separate_copies(tmp_path):
    def run():
        model_files(tmp_path, "base")
        model_files(tmp_path, "small")
        a = FasterWhisperBackend(ASRConfig(model_size="base", language="en", model_dir=str(tmp_path)))._ensure()
        b = FasterWhisperBackend(ASRConfig(model_size="small", language="en", model_dir=str(tmp_path)))._ensure()
        assert a is not b and len(FakeWhisper.made) == 2

    with_fake_whisper(run)


def test_preload_fills_the_cache_in_the_background(tmp_path):
    def run():
        model_files(tmp_path, "base")
        model_files(tmp_path, "small")
        cfg = ASRConfig(model_size="small", language=None, model_dir=str(tmp_path), wake_model_size="base")
        threads = start_preload(cfg, None, phrase_mode=True)
        assert len(threads) == 2
        [t.join(5) for t in threads]
        made = len(FakeWhisper.made)
        FasterWhisperBackend(cfg)._ensure()                       # the normal path now finds both loaded
        FasterWhisperBackend(cfg.wake_config())._ensure()
        assert made == 2 and len(FakeWhisper.made) == 2

    with_fake_whisper(run)


def test_preload_skips_the_wake_model_when_a_wake_word_model_is_used(tmp_path):
    def run():
        model_files(tmp_path, "small")
        cfg = ASRConfig(model_size="small", language=None, model_dir=str(tmp_path), wake_model_size="base")
        threads = start_preload(cfg, None, phrase_mode=False)
        [t.join(5) for t in threads]
        assert len(threads) == 1 and len(FakeWhisper.made) == 1

    with_fake_whisper(run)


def test_a_missing_model_does_not_break_preload(tmp_path):
    def run():
        cfg = ASRConfig(model_size="small", language=None, model_dir=str(tmp_path))
        [t.join(5) for t in start_preload(cfg, None, phrase_mode=True)]      # nothing raised, nothing loaded
        assert FakeWhisper.made == []

    with_fake_whisper(run)


# ------------------------------------------------------------------ speaker model
def test_speaker_model_thread_setting():
    auto = EcapaEmbedder(VerificationConfig())._threads()
    assert 2 <= auto <= 8
    assert EcapaEmbedder(VerificationConfig(cpu_threads=3))._threads() == 3
    assert VerificationConfig().cpu_threads == 0


def test_the_speaker_model_is_shared_between_embedders(tmp_path):
    model_cache.clear()
    (tmp_path / "hyperparams.yaml").write_text("x")
    (tmp_path / "embedding_model.ckpt").write_text("x")
    cfg = VerificationConfig(model_dir=str(tmp_path))
    loads = []

    class Fake(EcapaEmbedder):
        def _load(self, source):
            loads.append(source)
            self._clf = object()
            return self._clf

    a, b = Fake(cfg), Fake(cfg)
    assert a._ensure() is b._ensure() and len(loads) == 1
    model_cache.clear()


# ------------------------------------------------------------------ spoken replies
def test_the_pre_made_replies_match_what_the_interpreter_says():
    cfg = InterpreterConfig()
    made = set(common_replies(cfg))
    for phrase in ("turn on the red light", "turn off the green light", "blink the yellow light",
                   "turn on all the lights", "turn off all lights", "beep the buzzer", "toggle the red light"):
        r = interpret(phrase, cfg)
        assert r.reply in made, (phrase, r.reply)
    assert "Done." in made and len(made) == len(common_replies(cfg))


class FakeSpeaker(Speaker):
    def __init__(self, backend, fail_on=None):
        super().__init__(cfg=types.SimpleNamespace(enabled=True, engine="edge", rate=3, volume=100, voice="", edge_voice="x"))
        self.backend, self.fail_on, self.made = backend, fail_on, []

    def _init_backend(self):
        return self.backend

    def _edge_file(self, text):
        if text == self.fail_on:
            raise RuntimeError("offline")
        self.made.append(text)
        return Path("x.mp3")


def test_prewarm_makes_every_sentence_and_stops_quietly_when_offline():
    s = FakeSpeaker("edge")
    s.prewarm(["A.", "B.", "C."])
    assert s.made == ["A.", "B.", "C."]
    s = FakeSpeaker("edge", fail_on="B.")
    s.prewarm(["A.", "B.", "C."])
    assert s.made == ["A."]                                   # offline: no error, no more tries


def test_prewarm_does_nothing_for_the_windows_voice():
    s = FakeSpeaker("pywin32")
    s.prewarm(["A."])
    assert s.made == []


# ------------------------------------------------------------------ wiring
def test_the_voice_loop_starts_the_preload_before_it_loads_the_speech_model():
    src = (Path(__file__).resolve().parents[1] / "app" / "interpreter" / "__main__.py").read_text(encoding="utf-8")
    assert src.index("start_preload(") < src.index("transcriber = Transcriber(scfg)")
    assert "warmup" in src and "tts-prewarm" in src
