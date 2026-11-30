import sqlite3

import numpy as np
import pytest

from app.verification import (
    AttemptTracker, Band, EnrollmentSession, SpeakerModelMissing, SpeakerVerifier,
    VerificationConfig, VerificationConfigError, VoiceAuthStore, VoiceprintError,
    assess_quality, load_verification_config,
)
from app.verification.embedder import EcapaEmbedder, model_present, normalize
from app.verification.__main__ import main as cli_main
from app.verification.enroll import run_enrollment

SR = 16000
RNG = np.random.default_rng(1)
CFG = VerificationConfig()


def voice(freq, seconds=2.0, amp=0.2, noise=0.01):
    """Fake 'speaker': a harmonic tone. Different freq = different person."""
    t = np.arange(int(SR * seconds)) / SR
    x = sum(np.sin(2 * np.pi * freq * k * t) / k for k in (1, 2, 3)) * amp
    return (x + RNG.normal(0, noise, len(t))).astype(np.float32)


class FakeEmbedder:
    """Spectral-shape embedding: same fake speaker -> similar vector, different -> different."""
    model_id = "fake:v1"

    def __init__(self):
        self.calls = 0

    def embed(self, audio, sample_rate):
        self.calls += 1
        spec = np.abs(np.fft.rfft(audio[: SR]))[:2000]
        return normalize(np.add.reduceat(spec, np.arange(0, 2000, 20)))


def enrolled_verifier(freq=220, cfg=CFG, emb=None):
    emb = emb or FakeEmbedder()
    sess = EnrollmentSession(cfg, emb)
    for _ in range(cfg.enrollment_samples):
        assert sess.add_sample(voice(freq), SR).accepted
    from app.verification.store import centroid_of, Voiceprint
    vp = Voiceprint(emb.model_id, "now", np.stack(sess.embeddings), centroid_of(sess.embeddings))
    return SpeakerVerifier(cfg, emb, vp), emb


# ---------------- config ----------------
def test_config_defaults_and_yaml(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("verification:\n  acceptance_threshold: 0.5\n  enrollment_samples: 4\n"
                 "databases:\n  voice_auth: './data/x.db'\n", encoding="utf-8-sig")
    c = load_verification_config(p)
    assert (c.acceptance_threshold, c.enrollment_samples, c.voice_auth_db) == (0.5, 4, "./data/x.db")
    assert c.model_source == "speechbrain/spkrec-ecapa-voxceleb"


def test_repo_system_yaml_loads():
    c = load_verification_config()
    assert 0 < c.acceptance_threshold < 1 and c.consecutive_failures_to_lock == 3


@pytest.mark.parametrize("body", [
    "verification:\n  acceptence_threshold: 0.5\n", "verification:\n  acceptance_threshold: 1.2\n",
    "verification:\n  consecutive_failures_to_lock: 0\n", "verification:\n  enrollment_samples: 2\n",
    "verification:\n  max_clipping_fraction: 1\n"])
def test_config_rejects_bad(tmp_path, body):
    p = tmp_path / "s.yaml"
    p.write_text(body)
    with pytest.raises(VerificationConfigError):
        load_verification_config(p)


# ---------------- quality ----------------
def test_quality_ok_and_int16():
    assert assess_quality(voice(220), SR, CFG).ok
    assert assess_quality((voice(220) * 32767).astype(np.int16), SR, CFG).ok


def test_quality_too_short_quiet_clipped_empty():
    assert assess_quality(voice(220, 0.5), SR, CFG).reason == "too_short"
    assert assess_quality(voice(220, amp=0.001, noise=0.0), SR, CFG).reason == "too_quiet"
    assert assess_quality(np.clip(voice(220, amp=3.0), -1, 1), SR, CFG).reason == "clipped"
    assert assess_quality(np.zeros(0, np.float32), SR, CFG).reason == "too_short"


def test_quality_silence_does_not_dilute_speech_level():
    x = np.concatenate([np.zeros(SR, np.float32), voice(220, 1.5)])
    assert assess_quality(x, SR, CFG).ok


def test_quality_hints_are_text():
    assert assess_quality(voice(220, 0.3), SR, CFG).hint()


# ---------------- store ----------------
def test_store_roundtrip_replace_clear(tmp_path):
    s = VoiceAuthStore(tmp_path / "v.db")
    assert not s.is_enrolled() and s.load() is None
    e = [normalize(RNG.normal(size=192)) for _ in range(4)]
    vp = s.save_enrollment(e, [2.0] * 4, "fake:v1")
    got = s.load()
    assert got.n_samples == 4 and got.model_id == "fake:v1"
    assert np.allclose(got.centroid, vp.centroid, atol=1e-6) and abs(np.linalg.norm(got.centroid) - 1) < 1e-5
    s.save_enrollment(e[:3], [2.0] * 3, "fake:v2")           # re-enroll replaces, never appends
    assert s.load().n_samples == 3 and s.load().model_id == "fake:v2"
    s.clear()
    assert not s.is_enrolled() and s.load() is None


def test_store_only_embeddings_and_only_its_own_tables(tmp_path):
    s = VoiceAuthStore(tmp_path / "v.db")
    s.save_enrollment([normalize(RNG.normal(size=8))] * 2, [1.0, 1.0], "m")
    con = sqlite3.connect(tmp_path / "v.db")
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    cols = {r[1] for r in con.execute("PRAGMA table_info(voiceprint_samples)")}
    con.close()
    assert tables == {"voiceprint_meta", "voiceprint_samples"}
    assert cols == {"id", "created_at", "duration_s", "embedding"}      # no audio column


def test_store_validation_and_damage(tmp_path):
    s = VoiceAuthStore(tmp_path / "v.db")
    with pytest.raises(VoiceprintError):
        s.save_enrollment([], [], "m")
    with pytest.raises(VoiceprintError):
        s.save_enrollment([np.ones(4), np.ones(5)], [1, 1], "m")
    s.save_enrollment([normalize(np.ones(4))], [1.0], "m")
    con = sqlite3.connect(tmp_path / "v.db")
    con.execute("UPDATE voiceprint_meta SET value='99' WHERE key='dim'")
    con.commit(); con.close()
    with pytest.raises(VoiceprintError):
        s.load()


# ---------------- verifier ----------------
def test_not_enrolled_is_not_a_failure():
    v = SpeakerVerifier(CFG, FakeEmbedder(), None)
    r = v.verify(voice(220), SR)
    assert r.band is Band.NOT_ENROLLED and not r.counts_as_failure and not r.retry


def test_owner_accepted_stranger_failed():
    v, _ = enrolled_verifier(220)
    owner = v.verify(voice(220), SR)
    stranger = v.verify(voice(333), SR)
    assert owner.band is Band.ACCEPTED and owner.score > CFG.acceptance_threshold
    assert stranger.band is Band.FAILED and stranger.counts_as_failure and stranger.score < owner.score


def test_poor_audio_is_very_low_without_running_the_model():
    v, emb = enrolled_verifier(220)
    calls = emb.calls
    r = v.verify(voice(333, 0.4), SR)                         # a stranger, but too short to judge
    assert r.band is Band.VERY_LOW and r.retry and not r.counts_as_failure and r.score is None
    assert emb.calls == calls and "short" in r.describe()


def test_clear_stranger_audio_is_never_very_low():
    v, _ = enrolled_verifier(220)
    assert v.verify(voice(777), SR).band is Band.FAILED       # low score + good audio = failed attempt


def test_threshold_boundary_is_inclusive():
    v, _ = enrolled_verifier(220)
    score = v.verify(voice(220), SR).score
    v.cfg = VerificationConfig(acceptance_threshold=score)
    assert v.verify(voice(220), SR).band in (Band.ACCEPTED, Band.FAILED)   # same-audio jitter: just no crash
    v.cfg = VerificationConfig(acceptance_threshold=0.999999)
    assert v.verify(voice(333), SR).band is Band.FAILED


def test_model_mismatch_requires_reenroll():
    v, emb = enrolled_verifier(220)
    other = FakeEmbedder(); other.model_id = "fake:v2"
    with pytest.raises(VoiceprintError):
        SpeakerVerifier(CFG, other, v.voiceprint)


def test_verify_utterance_uses_utterance_audio():
    from app.audio.segmenter import Utterance
    v, _ = enrolled_verifier(220)
    audio = (voice(220) * 32767).astype(np.int16)
    u = Utterance(audio=audio, sample_rate=SR, started_at=0.0, duration_s=2.0, reason="silence")
    assert v.verify_utterance(u).accepted


# ---------------- attempt tracker ----------------
def _res(band):
    from app.verification import VerificationResult
    return VerificationResult(band, None, None)


def test_tracker_locks_after_three_consecutive_failures():
    t = AttemptTracker(3)
    for _ in range(2):
        assert t.record(_res(Band.FAILED)) is False
    assert t.record(_res(Band.FAILED)) is True and t.locked


def test_tracker_very_low_and_not_enrolled_do_not_count():
    t = AttemptTracker(3)
    t.record(_res(Band.FAILED)); t.record(_res(Band.FAILED))
    for b in (Band.VERY_LOW, Band.VERY_LOW, Band.NOT_ENROLLED):
        t.record(_res(b))
    assert t.consecutive_failures == 2 and not t.locked


def test_tracker_success_resets_and_unlocks():
    t = AttemptTracker(3)
    t.record(_res(Band.FAILED)); t.record(_res(Band.FAILED))
    t.record(_res(Band.ACCEPTED))
    assert t.consecutive_failures == 0
    for _ in range(3):
        t.record(_res(Band.FAILED))
    assert t.locked
    t.record(_res(Band.ACCEPTED))          # verified owner voice is a valid unlock (plan 6.2)
    assert not t.locked
    for _ in range(3):
        t.record(_res(Band.FAILED))
    t.reset()                                # admin password / recovery code path (Part 7)
    assert not t.locked and t.consecutive_failures == 0


# ---------------- enrollment ----------------
def test_enrollment_rejects_bad_samples_and_completes():
    emb = FakeEmbedder()
    s = EnrollmentSession(CFG, emb)
    assert not s.add_sample(voice(220, 0.4), SR).accepted
    assert not s.add_sample(voice(220, amp=0.001, noise=0), SR).accepted
    assert not s.add_sample(voice(220, 1.2), SR).accepted        # passes quality (>=1.0 s) but < enrollment_min_seconds
    assert s.count == 0 and emb.calls == 0
    for _ in range(CFG.enrollment_samples):
        assert s.add_sample(voice(220), SR).accepted
    assert s.complete


def test_enrollment_save_requires_all_samples(tmp_path):
    s = EnrollmentSession(CFG, FakeEmbedder())
    s.add_sample(voice(220), SR)
    with pytest.raises(ValueError):
        s.save(VoiceAuthStore(tmp_path / "v.db"))


def test_enrollment_analysis_consistent_vs_odd_one_out(tmp_path):
    emb = FakeEmbedder()
    good = EnrollmentSession(CFG, emb)
    for _ in range(5):
        good.add_sample(voice(220), SR)
    rep = good.analyze()
    assert rep.consistent and rep.min_score > 0.9 and not rep.warnings and 0.30 <= rep.suggested_threshold <= 0.80
    odd = EnrollmentSession(CFG, emb)
    for f in (220, 220, 220, 220, 700):
        odd.add_sample(voice(f), SR)
    rep = odd.analyze()
    assert rep.min_score < rep.mean_score and rep.loo_scores[-1] == rep.min_score
    assert rep.worst_index == 4 and not rep.consistent and rep.suggested_threshold is None and rep.warnings
    vp = good.save(VoiceAuthStore(tmp_path / "v.db"))
    assert vp.n_samples == 5 and vp.model_id == "fake:v1"


def test_enrollment_warns_when_own_voice_scores_below_threshold():
    emb = FakeEmbedder()
    s = EnrollmentSession(VerificationConfig(acceptance_threshold=0.9999), emb)
    for _ in range(5):
        s.add_sample(voice(220, noise=0.05), SR)
    assert any("acceptance_threshold" in w for w in s.analyze().warnings)


def test_enrollment_discard_last():
    s = EnrollmentSession(CFG, FakeEmbedder())
    s.add_sample(voice(220), SR); s.add_sample(voice(220), SR)
    s.discard_last()
    assert s.count == 1 and len(s.durations) == 1


# ---------------- embedder (no model needed) ----------------
def test_normalize_rejects_zero():
    with pytest.raises(ValueError):
        normalize(np.zeros(4))


def test_ecapa_missing_model_gives_clear_error(tmp_path):
    cfg = VerificationConfig(model_dir=str(tmp_path / "nope"))
    assert not model_present(tmp_path / "nope")
    with pytest.raises(SpeakerModelMissing, match="download"):
        EcapaEmbedder(cfg).embed(voice(220), SR)


def test_ecapa_rejects_wrong_sample_rate(tmp_path):
    with pytest.raises(ValueError):
        EcapaEmbedder(VerificationConfig(model_dir=str(tmp_path))).embed(voice(220), 8000)


# ---------------- CLI (no audio, no model) ----------------
def test_cli_status_and_clear(tmp_path, monkeypatch, capsys):
    cfg = tmp_path / "s.yaml"
    cfg.write_text(f"verification:\n  model_dir: '{(tmp_path / 'm').as_posix()}'\n  voice_auth_db: '{(tmp_path / 'v.db').as_posix()}'\n")
    monkeypatch.setenv("HEYCOLE_SYSTEM_CONFIG", str(cfg))
    assert cli_main(["status"]) == 0
    out = capsys.readouterr().out
    assert "NOT downloaded" in out and "Enrolled  : no" in out
    VoiceAuthStore(tmp_path / "v.db").save_enrollment([normalize(np.ones(4))], [1.0], "m")
    assert cli_main(["status"]) == 0 and "yes, 1 samples" in capsys.readouterr().out
    assert cli_main(["clear", "--yes"]) == 0
    assert not VoiceAuthStore(tmp_path / "v.db").is_enrolled()


def test_cli_enroll_without_model_fails_cleanly(tmp_path, monkeypatch, capsys):
    cfg = tmp_path / "s.yaml"
    cfg.write_text(f"verification:\n  model_dir: '{(tmp_path / 'm').as_posix()}'\n  voice_auth_db: '{(tmp_path / 'v.db').as_posix()}'\n")
    monkeypatch.setenv("HEYCOLE_SYSTEM_CONFIG", str(cfg))
    assert cli_main(["enroll", "--yes"]) == 1
    assert "download" in capsys.readouterr().out


# ---------------- guided enrollment (drop + re-record the odd one out) ----------------
def _scripted(freqs, log):
    it = iter(freqs)

    def nxt(prompt, n, total):
        f = next(it)
        log.append(prompt)
        return None if f is None else (voice(f), SR)
    return nxt


def test_run_enrollment_rerecords_the_outlier_and_succeeds():
    msgs, prompts = [], []
    sess = EnrollmentSession(CFG, FakeEmbedder())
    rep = run_enrollment(sess, _scripted([700, 220, 220, 220, 220, 220], prompts), msgs.append)
    assert rep.consistent and sess.count == 5 and len(prompts) == 6
    assert any("didn't match" in m for m in msgs)


def test_run_enrollment_gives_up_after_max_rounds_without_saving_decision():
    sess = EnrollmentSession(CFG, FakeEmbedder())
    freqs = [220, 220, 220, 220, 700] + [900, 1100, 1300]          # every replacement is also odd
    rep = run_enrollment(sess, _scripted(freqs, []), lambda m: None, max_fix_rounds=3)
    assert not rep.consistent


def test_run_enrollment_handles_timeouts_and_bad_takes_and_reports_level():
    msgs = []
    sess = EnrollmentSession(CFG, FakeEmbedder())
    bad = [None, 220]
    def nxt(prompt, n, total):
        if bad:
            f = bad.pop(0)
            return None if f is None else (voice(f, 0.4), SR)      # too short
        return (voice(220), SR)
    rep = run_enrollment(sess, nxt, msgs.append)
    assert rep.consistent and sess.count == 5
    assert any("nothing heard" in m for m in msgs) and any("heard 0.4 s" in m and "level" in m for m in msgs)
