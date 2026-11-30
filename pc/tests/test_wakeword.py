import numpy as np
import pytest

from app.audio import AudioPipeline, EnergyVad, UtteranceSegmenter
from app.audio.capture import MicStream
from app.audio.config import AudioConfig
from app.wakeword import WakeGate, WakeModelMissing, WakeWordConfig, WakeWordDetector, load_wakeword_config
from app.wakeword.config import WakeConfigError, resolve_model
from app.wakeword.detector import CHUNK

ACFG = AudioConfig(vad_backend="energy", unmute_tail_ms=10)
N = ACFG.frame_samples
FRAME_S = ACFG.frame_ms / 1000


def silence(n=1):
    return [np.zeros(N, np.int16) for _ in range(n)]


def speech(n=1, amp=0.2):
    t = np.arange(N) / 16000
    return [(np.sin(2 * np.pi * 220 * t) * amp * 32767).astype(np.int16) for _ in range(n)]


class ScriptedBackend:
    """Returns scores from a list, one per 1280-sample chunk; 0 afterwards."""
    name = "fake"

    def __init__(self, scores=()):
        self.scores = list(scores)
        self.resets = 0
        self.calls = 0

    def predict(self, chunk):
        assert chunk.shape == (CHUNK,)
        self.calls += 1
        return self.scores.pop(0) if self.scores else 0.0

    def reset(self):
        self.resets += 1


def det(scores, **cfg):
    return WakeWordDetector(WakeWordConfig(**cfg), ScriptedBackend(scores))


# ---------------- detector ----------------
def test_detector_chunks_frames_into_80ms():
    d = det([])
    for i, f in enumerate(silence(5)):    # 5*512 = 2560 -> exactly 2 chunks
        d.process(f, i)
    assert d.backend.calls == 2


def test_detector_fires_on_threshold_and_resets_backend():
    d = det([0.1, 0.2, 0.9])
    events = [e for i, f in enumerate(silence(12)) if (e := d.process(f, i))]
    assert len(events) == 1 and events[0].score == 0.9 and d.backend.resets == 1


def test_detector_cooldown_blocks_retrigger_then_allows():
    d = det([0.9, 0.9, 0.9] + [0.0] * 60 + [0.9], cooldown_seconds=2.0)
    ev = []
    for i, f in enumerate(silence(200)):               # 200 frames = 80 chunks
        if e := d.process(f, i):
            ev.append(e.frame)
    assert len(ev) == 2 and ev[1] - ev[0] >= 62          # 2 s = 62 frames


def test_detector_patience():
    d = det([0.9, 0.1, 0.9, 0.9, 0.9], patience_chunks=3)
    ev = [e for i, f in enumerate(silence(15)) if (e := d.process(f, i))]
    assert len(ev) == 1


def test_detector_below_threshold_never_fires():
    d = det([0.49] * 20)
    assert not [e for i, f in enumerate(silence(40)) if d.process(f, i)]


# ---------------- config ----------------
def test_config_defaults_and_yaml(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("wakeword:\n  phrase: 'hey cole'\n  threshold: 0.6\n  cooldown_seconds: 3\n")
    c = load_wakeword_config(p)
    assert (c.threshold, c.cooldown_seconds, c.placeholder_model) == (0.6, 3, "hey_jarvis")


@pytest.mark.parametrize("body", ["wakeword:\n  thresold: 0.5\n", "wakeword:\n  threshold: 1.5\n",
                                  "wakeword:\n  inference_framework: tf\n", "wakeword:\n  patience_chunks: 0\n"])
def test_config_rejects_bad(tmp_path, body):
    p = tmp_path / "s.yaml"
    p.write_text(body)
    with pytest.raises(WakeConfigError):
        load_wakeword_config(p)


def test_resolve_model_prefers_custom_then_placeholder_then_error(tmp_path):
    custom = tmp_path / "hey_cole.onnx"
    cfg = WakeWordConfig(model_path=str(custom))
    assert resolve_model(cfg)[1] is True                  # file absent -> placeholder
    custom.write_bytes(b"x")
    spec, placeholder, _ = resolve_model(cfg)
    assert spec == str(custom) and placeholder is False
    with pytest.raises(WakeModelMissing):
        resolve_model(WakeWordConfig(model_path=str(tmp_path / "nope.onnx"), placeholder_model=""))


# ---------------- segmenter frame indices ----------------
def test_utterance_frame_indices_match_global_counter():
    seg = UtteranceSegmenter(EnergyVad(ACFG), ACFG)
    frames = silence(20) + speech(30) + silence(40)
    out = [u for f in frames if (u := seg.feed(f))]
    u = out[0]
    assert seg.frames_seen == 90
    assert u.end_frame - u.start_frame + 1 == len(u.audio) // N
    assert u.start_frame == 20 - ACFG.frames(ACFG.pre_roll_ms) + 3   # onset detected after 3 speech frames
    assert 49 <= u.end_frame <= 55


# ---------------- gate (end-to-end through the real pipeline) ----------------
class FakeStream:
    def __init__(self, **kw): pass
    def start(self): pass
    def stop(self): pass
    def close(self): pass


class Rig:
    def __init__(self, wake_chunks, **wcfg):
        self.mic = MicStream(ACFG, stream_factory=lambda **k: FakeStream())
        self.pipe = AudioPipeline(ACFG, vad=EnergyVad(ACFG), mic=self.mic, speaker=None)
        self.backend = ScriptedBackend()
        self.detector = WakeWordDetector(WakeWordConfig(**wcfg), self.backend)
        self.wakes, self.states = [], []
        self.gate = WakeGate(self.pipe, self.detector, ACFG, on_wake=self.wakes.append, on_state=self.states.append)
        self.pipe.start()

    def push(self, frames, wake_on_chunk=None):
        """Feed frames; wake_on_chunk=k makes the k-th chunk (counted from now) score 0.9."""
        if wake_on_chunk is not None:
            self.backend.scores = [0.0] * (wake_on_chunk - 1) + [0.9]
        for f in frames:
            self.mic._callback(f.reshape(-1, 1), N, None, None)

    def stop(self):
        self.pipe.stop()


def test_gate_wake_and_command_in_one_breath():
    r = Rig(None)
    r.push(silence(10) + speech(40) + silence(40), wake_on_chunk=6)   # wake ~0.5 s into 1.3 s of speech
    cmd = r.gate.get_command(timeout=3)
    r.stop()
    assert cmd is not None and cmd.followup is False and cmd.seconds_after_wake >= 0.6
    assert len(r.wakes) == 1


def test_gate_ignores_speech_without_wake_word():
    r = Rig(None)
    r.push(silence(5) + speech(30) + silence(40))
    assert r.gate.get_command(timeout=1.0) is None
    r.stop()
    assert r.gate.ignored_utterances == 1


def test_gate_wake_word_alone_then_followup():
    r = Rig(None)
    r.push(silence(5) + speech(14) + silence(40), wake_on_chunk=5)          # "hey cole" only
    assert r.gate.get_command(timeout=1.0) is None
    assert r.states == ["awaiting_command"]
    r.push(silence(5) + speech(30) + silence(40))                            # the command, no wake word
    cmd = r.gate.get_command(timeout=3)
    r.stop()
    assert cmd is not None and cmd.followup is True
    assert r.states == ["awaiting_command", "idle"]


def test_gate_followup_window_expires():
    r = Rig(None, listen_window_seconds=1.0)
    r.push(silence(5) + speech(14) + silence(40), wake_on_chunk=5)
    assert r.gate.get_command(timeout=1.0) is None
    r.push(silence(60))                                                       # > 1 s of quiet
    assert r.gate.get_command(timeout=1.0) is None
    assert r.states[-1] == "idle"
    r.push(speech(30) + silence(40))                                          # late command is ignored
    assert r.gate.get_command(timeout=1.0) is None
    r.stop()


def test_gate_reset_after_speak_clears_state():
    r = Rig(None)
    r.push(silence(5) + speech(14) + silence(40), wake_on_chunk=5)
    r.gate.get_command(timeout=1.0)
    assert r.states == ["awaiting_command"]
    r.gate.reset()
    assert r.states[-1] == "idle" and r.backend.resets >= 1


@pytest.mark.asyncio
async def test_gate_async():
    import asyncio
    r = Rig(None)
    r.push(silence(10) + speech(40) + silence(40), wake_on_chunk=6)
    cmd = await asyncio.wait_for(r.gate.next_command(), 4)
    r.stop()
    assert cmd.followup is False


# ---------------- real openWakeWord (skipped unless installed + models downloaded) ----------------
def test_real_openwakeword_silence_scores_low():
    pytest.importorskip("openwakeword")
    from app.wakeword.detector import OpenWakeWordBackend
    try:
        b = OpenWakeWordBackend("hey_jarvis", "onnx")
    except WakeModelMissing:
        pytest.skip("models not downloaded (python -m app.wakeword download)")
    scores = [b.predict(np.zeros(CHUNK, np.int16)) for _ in range(10)]
    assert max(scores) < 0.2
    b.reset()
