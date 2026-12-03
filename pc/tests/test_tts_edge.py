"""Part 19: the natural voice (edge-tts) with a Windows-voice fallback. No internet, no audio device, no edge-tts needed."""
import sys
import types

import pytest

from app.tts import Speaker, TTSConfig, TTSConfigError, load_tts_config
from app.tts import speaker as speaker_mod


@pytest.fixture(autouse=True)
def _cache(tmp_path, monkeypatch):
    monkeypatch.setenv("HEYCOLE_TTS_CACHE", str(tmp_path / "cache"))


class FakeEdge:
    """Stands in for the edge_tts module; counts how often the internet would have been used."""
    def __init__(self, fail=False):
        self.calls, self.fail, self.last = 0, fail, None
        outer = self

        class Communicate:
            def __init__(self, text, voice, rate="+0%", volume="+0%"):
                outer.last = (text, voice, rate, volume)

            async def save(self, path):
                outer.calls += 1
                if outer.fail:
                    raise OSError("no internet")
                with open(path, "wb") as f:
                    f.write(b"ID3" + b"x" * 1000)
        self.mod = types.SimpleNamespace(Communicate=Communicate)


@pytest.fixture
def edge(monkeypatch):
    fe = FakeEdge()
    monkeypatch.setitem(sys.modules, "edge_tts", fe.mod)
    return fe


def make(monkeypatch, **cfg):
    sp = Speaker(TTSConfig(engine="edge", **cfg), printer=lambda *_: None)
    sp._backend = "edge"
    played, windows = [], []
    monkeypatch.setattr(speaker_mod, "play_mp3", lambda p: played.append(p))
    sp._speak_windows_voice = windows.append
    return sp, played, windows


def test_config_accepts_the_edge_engine_and_names_the_voice(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text('tts:\n  engine: edge\n  edge_voice: "en-US-AndrewMultilingualNeural"\n')
    c = load_tts_config(p, overrides={})
    assert c.engine == "edge" and c.edge_voice == "en-US-AndrewMultilingualNeural"


@pytest.mark.parametrize("body", ["tts:\n  engine: edge\n  edge_voice: \"a'; b\"\n", "tts:\n  engine: edge\n  edge_voice: ''\n"])
def test_config_rejects_a_bad_voice_name(tmp_path, body):
    p = tmp_path / "s.yaml"
    p.write_text(body)
    with pytest.raises(TTSConfigError):
        load_tts_config(p, overrides={})


def test_speaks_with_the_natural_voice(edge, monkeypatch):
    sp, played, windows = make(monkeypatch)
    sp.say("Red light on.")
    assert len(played) == 1 and windows == [] and edge.calls == 1
    assert edge.last[1] == "en-US-AndrewMultilingualNeural"


def test_a_repeated_sentence_comes_from_the_cache(edge, monkeypatch):
    sp, played, _ = make(monkeypatch)
    sp.say("Red light on.")
    sp.say("Red light on.")
    sp.say("Green light on.")
    assert edge.calls == 2 and len(played) == 3


def test_a_different_voice_or_speed_is_a_different_cached_sentence(edge, monkeypatch):
    make(monkeypatch)[0].say("Hi.")
    make(monkeypatch, rate=3)[0].say("Hi.")
    assert edge.calls == 2
    assert edge.last[2] == "+9%"


def test_no_internet_falls_back_to_the_windows_voice(monkeypatch):
    fe = FakeEdge(fail=True)
    monkeypatch.setitem(sys.modules, "edge_tts", fe.mod)
    sp, played, windows = make(monkeypatch)
    sp.say("Red light on.")
    assert played == [] and windows == ["Red light on."]


def test_a_cached_sentence_still_works_offline(edge, monkeypatch):
    sp, played, _ = make(monkeypatch)
    sp.say("Red light on.")
    edge.fail = True                                    # the internet goes away
    sp.say("Red light on.")
    assert len(played) == 2


def test_an_audio_player_error_falls_back_to_the_windows_voice(edge, monkeypatch):
    sp, played, windows = make(monkeypatch)
    monkeypatch.setattr(speaker_mod, "play_mp3", lambda p: (_ for _ in ()).throw(RuntimeError("no device")))
    sp.say("Hi.")
    assert windows == ["Hi."]


class _Mic:
    def __init__(self, log): self.log = log
    def set_muted(self, v): self.log.append(("muted", v))


class _Seg:
    def reset(self): pass


class _Cfg:
    unmute_tail_ms = 0


class _Pipe:
    def __init__(self, log):
        self.mic, self.segmenter, self.cfg, self._reset_hooks = _Mic(log), _Seg(), _Cfg(), []


def test_the_sentence_is_made_before_the_microphone_is_muted(monkeypatch):
    log = []
    fe = FakeEdge()
    orig = fe.mod.Communicate.save

    async def save(self, path):
        log.append("download")
        await orig(self, path)
    fe.mod.Communicate.save = save
    monkeypatch.setitem(sys.modules, "edge_tts", fe.mod)
    sp = Speaker(TTSConfig(engine="edge"), pipeline=_Pipe(log), printer=lambda *_: None)
    sp._backend = "edge"
    monkeypatch.setattr(speaker_mod, "play_mp3", lambda p: log.append("play"))
    sp.say("Hi.")
    assert log == ["download", ("muted", True), "play", ("muted", False)]


def test_missing_edge_tts_uses_the_windows_voice(monkeypatch):
    monkeypatch.setitem(sys.modules, "edge_tts", None)          # makes "import edge_tts" fail
    monkeypatch.setattr(sys, "platform", "win32")
    sp = Speaker(TTSConfig(engine="edge"), printer=lambda *_: None)
    monkeypatch.setattr(sp, "_init_sapi", lambda: "powershell")
    assert sp._init_backend() == "powershell"


def test_the_sapi_engine_is_unchanged(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    sp = Speaker(TTSConfig(engine="sapi"), printer=lambda *_: None)
    monkeypatch.setattr(sp, "_init_sapi", lambda: "pywin32")
    assert sp._init_backend() == "pywin32"


def test_the_cache_keeps_only_the_newest_files(edge, monkeypatch):
    monkeypatch.setattr(speaker_mod, "CACHE_KEEP", 3)
    sp, _, _ = make(monkeypatch)
    for i in range(6):
        sp.say(f"Sentence {i}.")
    assert len(list(speaker_mod.cache_dir().glob("*.mp3"))) == 3
