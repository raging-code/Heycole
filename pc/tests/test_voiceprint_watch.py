import numpy as np

from app.verification import AttemptTracker, Band, SpeakerVerifier, VerificationConfig, VoiceAuthStore
from app.verification.embedder import normalize
from app.verification.watch import VoiceprintWatcher

SR = 16000
RNG = np.random.default_rng(7)
CFG = VerificationConfig()


def voice(freq, seconds=2.0, amp=0.2, noise=0.01):
    t = np.arange(int(SR * seconds)) / SR
    x = sum(np.sin(2 * np.pi * freq * k * t) / k for k in (1, 2, 3)) * amp
    return (x + RNG.normal(0, noise, len(t))).astype(np.float32)


class FakeEmbedder:
    model_id = "fake:v1"

    def embed(self, audio, sample_rate):
        spec = np.abs(np.fft.rfft(audio[: SR]))[:2000]
        return normalize(np.add.reduceat(spec, np.arange(0, 2000, 20)))


def enrol(store, freq=220):
    emb = FakeEmbedder()
    clips = [voice(freq) for _ in range(5)]
    store.save_enrollment([emb.embed(c, SR) for c in clips], [2.0] * 5, emb.model_id)


def setup(tmp_path, enrolled=True):
    store = VoiceAuthStore(tmp_path / "voice_auth.db")
    if enrolled:
        enrol(store)
    verifier = SpeakerVerifier(CFG, FakeEmbedder(), store.load())
    tracker = AttemptTracker(3)
    return store, verifier, tracker, VoiceprintWatcher(store, verifier, tracker)


def test_unchanged_voiceprint_is_silent(tmp_path):
    store, verifier, tracker, watch = setup(tmp_path)
    assert watch.sync() is None
    assert verifier.verify(voice(220), SR).band is Band.ACCEPTED


def test_deleting_the_voice_stops_recognising_it_without_a_restart(tmp_path):
    store, verifier, tracker, watch = setup(tmp_path)
    assert verifier.verify(voice(220), SR).accepted
    store.clear()                                   # what the dashboard "delete voice" does
    assert "deleted" in watch.sync()
    assert verifier.verify(voice(220), SR).band is Band.NOT_ENROLLED
    assert watch.sync() is None                     # said once, not on every command


def test_enrolling_while_running_is_picked_up(tmp_path):
    store, verifier, tracker, watch = setup(tmp_path, enrolled=False)
    assert verifier.verify(voice(220), SR).band is Band.NOT_ENROLLED
    enrol(store)
    assert "changed" in watch.sync()
    assert verifier.verify(voice(220), SR).accepted


def test_three_strangers_lock_and_a_change_clears_the_lock(tmp_path):
    store, verifier, tracker, watch = setup(tmp_path)
    for _ in range(3):
        r = verifier.verify(voice(900), SR)
        assert r.band is Band.FAILED
        tracker.record(r)
    assert tracker.locked
    store.clear()
    watch.sync()
    assert not tracker.locked and tracker.consecutive_failures == 0


def test_wrong_model_or_unreadable_store_fails_closed(tmp_path):
    store, verifier, tracker, watch = setup(tmp_path)

    emb = FakeEmbedder()
    store.save_enrollment([emb.embed(voice(220), SR) for _ in range(3)], [2.0] * 3, "old-model:v0")
    assert "active model" in watch.sync()
    assert verifier.voiceprint is None

    class Broken:
        def load(self):
            raise RuntimeError("disk error")

    store2, verifier2, tracker2, watch2 = setup(tmp_path / "b")
    watch2.store = Broken()
    assert "unreadable" in watch2.sync()
    assert verifier2.voiceprint is None
    assert verifier2.verify(voice(220), SR).band is Band.NOT_ENROLLED
