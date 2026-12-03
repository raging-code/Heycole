import pytest

from app.tts import Speaker, TTSConfig, TTSConfigError, load_tts_config


def test_prints_when_speech_is_disabled():
    out = []
    Speaker(TTSConfig(enabled=False), printer=out.append).say("Red light on.")
    assert out == ["[say] Red light on."]


def test_empty_text_says_nothing():
    out = []
    Speaker(TTSConfig(enabled=False), printer=out.append).say("   ")
    assert out == []


def test_failure_falls_back_to_printing():
    out = []
    sp = Speaker(TTSConfig(), printer=out.append)
    sp._backend = "pywin32"

    class Boom:
        def Speak(self, t):
            raise RuntimeError("no audio device")
    sp._voice = Boom()
    sp.say("Beep.")
    assert out == ["[say] Beep."]


class _Mic:
    def __init__(self): self.calls = []
    def set_muted(self, v): self.calls.append(v)


class _Seg:
    resets = 0
    def reset(self): _Seg.resets += 1


class _Cfg:
    unmute_tail_ms = 0


class _Pipe:
    def __init__(self):
        self.mic, self.segmenter, self.cfg, self._reset_hooks = _Mic(), _Seg(), _Cfg(), []


def test_mic_is_muted_while_speaking_then_released():
    pipe, spoken = _Pipe(), []
    sp = Speaker(TTSConfig(), pipeline=pipe)
    sp._backend = "pywin32"

    class V:
        def Speak(self, t): spoken.append((t, list(pipe.mic.calls)))
    sp._voice = V()
    sp.say("Red light on.")
    assert spoken == [("Red light on.", [True])]      # muted before speaking
    assert pipe.mic.calls == [True, False]            # and released afterwards


def test_mic_released_even_if_speech_fails():
    pipe = _Pipe()
    sp = Speaker(TTSConfig(), pipeline=pipe, printer=lambda *_: None)
    sp._backend = "powershell"
    sp._speak_powershell = lambda t: (_ for _ in ()).throw(RuntimeError("x"))
    sp.say("hi")
    assert pipe.mic.calls[-1] is False


def test_config_loads_from_repo_and_ignores_old_piper_keys(tmp_path):
    assert load_tts_config().engine in ("sapi", "edge")      # Part 19: the repo file uses the natural voice
    p = tmp_path / "s.yaml"
    p.write_text('tts:\n  engine: "piper"\n  voice_dir: "./x"\n')
    assert load_tts_config(p).engine == "sapi"


@pytest.mark.parametrize("body", ["tts:\n  rate: 99\n", "tts:\n  volume: 500\n", "tts:\n  engine: espeak\n"])
def test_config_rejects_bad(tmp_path, body):
    p = tmp_path / "s.yaml"
    p.write_text(body)
    with pytest.raises(TTSConfigError):
        load_tts_config(p)
