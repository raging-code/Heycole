import threading
import time

import numpy as np
import pytest

from app.audio import AudioPipeline, EnergyVad, UtteranceSegmenter, load_audio_config
from app.audio.capture import MicStream
from app.audio.config import AudioConfig, AudioConfigError, validate
from app.audio.devices import DeviceInfo, DeviceNotFound, resolve_device
from app.audio.speaker import make_tone
from app.audio.wavio import save_wav

CFG = AudioConfig(vad_backend="energy", unmute_tail_ms=10)
N = CFG.frame_samples
RNG = np.random.default_rng(0)


def silence(frames=1):
    return [np.zeros(N, np.int16) for _ in range(frames)]


def speech(frames=1, amp=0.2):
    t = np.arange(N) / 16000
    return [(np.sin(2 * np.pi * 220 * t) * amp * 32767).astype(np.int16) for _ in range(frames)]


def run(seg, frames):
    return [u for f in frames if (u := seg.feed(f))]


def new_seg(cfg=CFG):
    return UtteranceSegmenter(EnergyVad(cfg), cfg)


# ---------- config ----------
def test_config_defaults_and_frame_size():
    assert CFG.frame_samples == 512 and CFG.frames(300) == 9


def test_load_config_reads_yaml(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("audio:\n  input_device: 'Blue'\n  vad:\n    backend: energy\n    threshold: 0.4\n"
                 "  segmenter:\n    end_silence_ms: 500\n")
    c = load_audio_config(p)
    assert (c.input_device, c.vad_backend, c.vad_threshold, c.end_silence_ms) == ("Blue", "energy", 0.4, 500)


def test_load_config_missing_section_uses_defaults(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("pi_connection:\n  host: x\n")
    assert load_audio_config(p).sample_rate == 16000


@pytest.mark.parametrize("bad", [{"sample_rate": 44100}, {"frame_ms": 20}, {"vad_backend": "x"}, {"vad_threshold": 2}])
def test_config_validation(bad):
    with pytest.raises(AudioConfigError):
        validate(AudioConfig(**bad))


def test_unknown_key_rejected(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("audio:\n  smaple_rate: 16000\n")
    with pytest.raises(AudioConfigError):
        load_audio_config(p)


# ---------- devices ----------
DEVS = [
    DeviceInfo(0, "Microsoft Sound Mapper - Input", "MME", 2, 0, False, False),
    DeviceInfo(1, "Microphone (Blue Yeti)", "MME", 2, 0, True, False),
    DeviceInfo(2, "Speakers (Realtek)", "MME", 0, 2, False, True),
    DeviceInfo(3, "Microphone (Blue Yeti)", "Windows WASAPI", 2, 0, False, False),
]


def test_resolve_device():
    assert resolve_device(None, "input", DEVS) is None
    assert resolve_device("2", "output", DEVS) == 2
    assert resolve_device(1, "input", DEVS) == 1
    assert resolve_device("yeti", "input", DEVS) == 1          # prefers default host API
    assert resolve_device("realtek", "output", DEVS) == 2


@pytest.mark.parametrize("spec,kind", [("nothing", "input"), (2, "input"), ("99", "output"), ("yeti", "output")])
def test_resolve_device_errors(spec, kind):
    with pytest.raises(DeviceNotFound):
        resolve_device(spec, kind, DEVS)


# ---------- VAD ----------
def test_energy_vad():
    v = EnergyVad(CFG)
    assert v.speech_prob(silence()[0]) == 0
    assert v.speech_prob(speech(1, 0.2)[0]) >= 0.5
    assert v.speech_prob(speech(1, 0.001)[0]) < 0.5


# ---------- segmenter ----------
def test_single_utterance_with_preroll_and_trim():
    seg = new_seg()
    out = run(seg, silence(20) + speech(30) + silence(40))
    assert len(out) == 1
    u = out[0]
    assert u.reason == "silence" and u.audio.dtype == np.int16
    # 9 preroll frames (incl. the 3 speech frames used for onset) + 30 speech + <=5 trailing silence frames
    assert 36 * N <= len(u.audio) <= 45 * N
    assert u.speech_ms == 30 * 32
    assert not seg.speaking


def test_click_is_discarded():
    seg = new_seg()
    assert run(seg, silence(10) + speech(4) + silence(40)) == []   # 128 ms < min_speech_ms 250


def test_brief_pause_inside_speech_does_not_split():
    seg = new_seg()
    out = run(seg, silence(5) + speech(15) + silence(8) + speech(15) + silence(40))   # 256 ms gap < 700 ms
    assert len(out) == 1


def test_two_utterances():
    seg = new_seg()
    out = run(seg, speech(20) + silence(40) + speech(20) + silence(40))
    assert len(out) == 2


def test_max_length_cut():
    cfg = AudioConfig(vad_backend="energy", max_utterance_seconds=1.0)
    seg = new_seg(cfg)
    out = run(seg, speech(80))
    assert len(out) >= 1 and out[0].reason == "max_length" and out[0].duration_s <= 1.1


def test_noise_below_threshold_never_triggers():
    seg = new_seg()
    noise = [(RNG.normal(0, 30, N)).astype(np.int16) for _ in range(200)]
    assert run(seg, noise) == []


def test_reset_clears_state():
    seg = new_seg()
    run(seg, speech(10))
    assert seg.speaking
    seg.reset()
    assert not seg.speaking


# ---------- mic stream ----------
class FakeStream:
    def __init__(self, **kw):
        self.kw = kw
        self.started = self.closed = False

    def start(self):
        self.started = True

    def stop(self):
        pass

    def close(self):
        self.closed = True


def make_mic(**kw):
    holder = {}

    def factory(**k):
        holder["s"] = FakeStream(**k)
        return holder["s"]

    return MicStream(CFG, stream_factory=factory, **kw), holder


def push(mic, frames):
    for f in frames:
        mic._callback(f.reshape(-1, 1), N, None, None)


def test_mic_requests_correct_stream_format():
    mic, h = make_mic()
    mic.start()
    kw = h["s"].kw
    assert (kw["samplerate"], kw["channels"], kw["dtype"], kw["blocksize"]) == (16000, 1, "int16", 512)
    assert h["s"].started
    mic.stop()
    assert h["s"].closed


def test_mic_queue_and_mute():
    mic, _ = make_mic()
    push(mic, speech(3))
    assert mic.read(0.01) is not None
    mic.set_muted(True)            # clears queue
    push(mic, speech(3))
    assert mic.read(0.01) is None
    mic.set_muted(False)
    push(mic, speech(1))
    assert mic.read(0.01).shape == (N,)


def test_mic_overflow_drops_oldest_not_newest():
    mic, _ = make_mic(max_queue_frames=3)
    frames = [np.full(N, i, np.int16) for i in range(6)]
    push(mic, frames)
    assert mic.dropped_frames == 3
    assert [int(mic.read(0.01)[0]) for _ in range(3)] == [3, 4, 5]


# ---------- pipeline ----------
class FakeSpeaker:
    def __init__(self):
        self.played = []
        self.mic_muted_during_play = None

    def play(self, audio, sr, blocking=True):
        self.mic_muted_during_play = self.mic.muted
        self.played.append((len(audio), sr))


def test_pipeline_end_to_end_and_half_duplex():
    mic, _ = make_mic()
    sp = FakeSpeaker()
    sp.mic = mic
    levels = []
    pipe = AudioPipeline(CFG, vad=EnergyVad(CFG), mic=mic, speaker=sp,
                         on_level=lambda *a: levels.append(a))
    pipe.start()
    push(mic, silence(10) + speech(25) + silence(40))
    utt = pipe.get_utterance(timeout=2)
    assert utt is not None and utt.duration_s > 0.8 and levels
    pipe.speak(utt.audio, 16000)
    assert sp.mic_muted_during_play is True and not mic.muted and sp.played
    push(mic, speech(25) + silence(40))                  # still works after speaking
    assert pipe.get_utterance(timeout=2) is not None
    pipe.stop()


@pytest.mark.asyncio
async def test_pipeline_async_next_utterance():
    mic, _ = make_mic()
    pipe = AudioPipeline(CFG, vad=EnergyVad(CFG), mic=mic, speaker=FakeSpeaker())
    pipe.start()
    threading.Timer(0.1, push, (mic, silence(5) + speech(25) + silence(40))).start()
    import asyncio
    utt = await asyncio.wait_for(pipe.next_utterance(), 3)
    assert utt.duration_s > 0.5
    pipe.stop()


# ---------- helpers ----------
def test_tone_and_wav(tmp_path):
    tone = make_tone(440, 0.5)
    assert tone.dtype == np.int16 and len(tone) == 8000 and abs(int(tone[0])) < 50
    p = save_wav(tmp_path / "x" / "t.wav", tone, 16000)
    import wave
    with wave.open(str(p)) as w:
        assert (w.getnchannels(), w.getframerate(), w.getnframes()) == (1, 16000, 8000)


# ---------- Silero (skipped unless installed) ----------
def test_silero_loads_and_rejects_silence_and_noise():
    pytest.importorskip("silero_vad")
    from app.audio.vad import SileroVad
    v = SileroVad(AudioConfig())
    assert v.speech_prob(np.zeros(N, np.int16)) < 0.2
    noise = (RNG.normal(0, 200, N)).astype(np.int16)
    assert 0.0 <= v.speech_prob(noise) < 0.5
    with pytest.raises(ValueError):
        v.speech_prob(np.zeros(100, np.int16))
    v.reset()
