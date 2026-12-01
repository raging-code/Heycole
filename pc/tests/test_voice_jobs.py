"""Part 11G: voice enrol / recognition-test jobs (plain Python: fake microphone and fake speaker model, no web framework)."""
import json
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from app.verification.config import VerificationConfig
from app.verification.store import VoiceAuthStore
from app.voice_jobs import JobBusy, JobRefused, VoiceJobManager

OWNER = np.array([1, 2, 3, 4, 5, 6, 7, 8], dtype=np.float32)
OWNER_B = np.array([1.1, 2.0, 2.9, 4.1, 5.0, 5.9, 7.1, 8.0], dtype=np.float32)    # the owner on another day
STRANGER = np.array([1, -1, 1, -1, 1, -1, 1, -1], dtype=np.float32)


def utt(vec, seconds=2.0, level=0.5):
    """Fake audio: the 'voice' is the 8 numbers, repeated. FakeEmbedder reads them back."""
    n = int(16000 * seconds) // 8 * 8
    v = np.asarray(vec, dtype=np.float32)
    return SimpleNamespace(audio=np.repeat(v / np.abs(v).max() * level, n // 8), sample_rate=16000)


class FakeEmbedder:
    model_id = "fake:model"

    def __init__(self):
        self.loaded = False

    def _ensure(self):
        self.loaded = True

    def embed(self, audio, sample_rate):
        return np.asarray(audio, dtype=np.float32).reshape(8, -1).mean(axis=1)


class FakePipe:
    """A microphone that plays back a list of utterances, then hears silence."""

    def __init__(self, items):
        self.items = list(items)
        self.started = self.stopped = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def get_utterance(self, timeout=0.0):
        if not timeout:                      # the job's "drop anything stale" call: the script is not stale
            return None
        if self.items:
            return self.items.pop(0)
        time.sleep(min(timeout or 0, 0.005))
        return None


def make(tmp_path, items=(), fast=True, **kw):
    model = tmp_path / "model"
    model.mkdir(exist_ok=True)
    for f in ("hyperparams.yaml", "embedding_model.ckpt"):
        (model / f).write_text("x")
    cfg = VerificationConfig(model_dir=str(model), voice_auth_db=str(tmp_path / "va.db"))
    pipes = []

    def pipeline_factory(end_silence_ms):
        pipes.append(FakePipe(items))
        pipes[-1].end_silence_ms = end_silence_ms
        return pipes[-1]

    finished = []
    mgr = VoiceJobManager(cfg, pipeline_factory=pipeline_factory, embedder_factory=lambda c: FakeEmbedder(),
                          on_finish=finished.append, **kw)
    if fast:
        mgr.sample_timeout = 0.05
        mgr.test_timeout = 0.05
    return mgr, cfg, pipes, finished


def enrolled(mgr, vec=OWNER_B):
    emb = FakeEmbedder()
    mgr.store.save_enrollment([emb.embed(utt(vec).audio, 16000)] * 3, [2.0] * 3, emb.model_id)


def finish(mgr):
    assert mgr.wait(10)
    return mgr.snapshot()


# ------------------------------------------------------------------ enrol
def test_enrol_saves_a_voiceprint_and_reports_scores(tmp_path):
    mgr, cfg, pipes, finished = make(tmp_path, [utt(OWNER)] * 5, fast=False)
    assert mgr.start_enroll()["status"] in ("running", "done")
    j = finish(mgr)
    assert j["status"] == "done" and j["saved"] is True
    assert j["report"]["consistent"] is True and j["report"]["samples"] == 5 and len(j["report"]["scores"]) == 5
    vp = VoiceAuthStore(cfg.resolve(cfg.voice_auth_db)).load()
    assert vp is not None and vp.n_samples == 5
    assert pipes[0].started and pipes[0].stopped
    assert pipes[0].end_silence_ms == 1300                   # tolerates the pause after "Hey Cole,"
    assert len(finished) == 1 and finished[0]["status"] == "done"


def test_snapshot_is_plain_json_with_no_audio_or_paths(tmp_path):
    mgr, cfg, _, _ = make(tmp_path, [utt(OWNER)] * 5, fast=False)
    mgr.start_enroll()
    text = json.dumps(finish(mgr))                           # must be serialisable: no arrays
    assert str(tmp_path) not in text and "va.db" not in text and "model" not in text.lower().replace("speaker model", "")


def test_one_odd_sample_is_replaced_automatically(tmp_path):
    mgr, cfg, _, _ = make(tmp_path, [utt(OWNER), utt(OWNER), utt(STRANGER), utt(OWNER), utt(OWNER), utt(OWNER)],
                          fast=False)
    mgr.start_enroll()
    j = finish(mgr)
    assert j["status"] == "done" and j["saved"] and j["report"]["consistent"]
    assert any("replacement" in line for line in j["log"])


def test_inconsistent_samples_are_not_saved_and_the_old_voiceprint_survives(tmp_path):
    odd = [utt(OWNER), utt(STRANGER)] * 20                    # never settles, so every round fails
    mgr, cfg, _, _ = make(tmp_path, odd, fast=False)
    enrolled(mgr)
    before = mgr.store.load()
    mgr.start_enroll()
    j = finish(mgr)
    assert j["status"] == "failed" and j["saved"] is False and "unchanged" in j["message"]
    assert j["report"] is not None and j["report"]["consistent"] is False
    after = mgr.store.load()
    assert after.enrolled_at == before.enrolled_at and np.allclose(after.centroid, before.centroid)


def test_cancel_stops_and_changes_nothing(tmp_path):
    mgr, cfg, pipes, finished = make(tmp_path, [], fast=False)
    mgr.sample_timeout = 30
    enrolled(mgr)
    before = mgr.store.load()
    mgr.start_enroll()
    for _ in range(400):
        if mgr.snapshot().get("step") == "recording":
            break
        time.sleep(0.01)
    assert mgr.cancel() is True
    j = finish(mgr)
    assert j["status"] == "cancelled" and j["saved"] is False
    assert mgr.store.load().enrolled_at == before.enrolled_at
    assert pipes[0].stopped                                   # the microphone is always released
    assert mgr.cancel() is False                              # nothing left to cancel


def test_silent_microphone_fails_with_a_clear_message(tmp_path):
    mgr, cfg, pipes, _ = make(tmp_path, [])
    mgr.start_enroll()
    j = finish(mgr)
    assert j["status"] == "failed" and "Nothing was heard" in j["message"]
    assert not mgr.store.is_enrolled() and pipes[0].stopped


def test_quiet_samples_are_asked_again_not_saved(tmp_path):
    items = [utt(OWNER, level=0.0005)] * 2 + [utt(OWNER)] * 5
    mgr, cfg, _, _ = make(tmp_path, items, fast=False)
    mgr.start_enroll()
    j = finish(mgr)
    assert j["status"] == "done"
    assert any("barely hear" in line for line in j["log"])


def test_microphone_failure_never_leaves_the_job_running(tmp_path):
    mgr, cfg, _, finished = make(tmp_path)

    def broken(_):
        raise OSError("no such device: C:\\secret\\path")
    mgr._pipeline_factory = broken
    mgr.start_enroll()
    j = finish(mgr)
    assert j["status"] == "failed" and "OSError" in j["message"] and "secret" not in j["message"]
    assert mgr.running() is False and len(finished) == 1


def test_model_failure_message_is_safe(tmp_path):
    mgr, cfg, _, _ = make(tmp_path)

    class Boom(FakeEmbedder):
        def _ensure(self):
            from app.verification.embedder import SpeakerModelMissing
            raise SpeakerModelMissing("C:\\Users\\me\\model is missing")
    mgr._embedder_factory = lambda c: Boom()
    mgr.start_enroll()
    j = finish(mgr)
    assert j["status"] == "failed" and "C:\\" not in j["message"] and "download" in j["message"]


# ------------------------------------------------------------------ refusals
def test_refused_without_the_speaker_model(tmp_path):
    mgr, cfg, _, _ = make(tmp_path)
    for f in (tmp_path / "model").iterdir():
        f.unlink()
    with pytest.raises(JobRefused, match="download"):
        mgr.start_enroll()
    with pytest.raises(JobRefused):
        mgr.start_test()
    assert mgr.snapshot() == {"status": "idle"}


def test_test_refused_when_nobody_is_enrolled(tmp_path):
    mgr, cfg, _, _ = make(tmp_path)
    with pytest.raises(JobRefused, match="enrolled"):
        mgr.start_test()
    assert not (tmp_path / "va.db").exists() or not mgr.store.is_enrolled()


def test_only_one_job_at_a_time(tmp_path):
    mgr, cfg, _, _ = make(tmp_path, [], fast=False)
    mgr.sample_timeout = 30
    mgr.start_enroll()
    with pytest.raises(JobBusy):
        mgr.start_enroll()
    enrolled(mgr)
    with pytest.raises(JobBusy):
        mgr.start_test()
    mgr.cancel()
    finish(mgr)
    mgr.start_test()                                          # free again
    mgr.cancel()
    finish(mgr)


# ------------------------------------------------------------------ recognition test
def test_recognition_test_scores_and_saves_nothing(tmp_path):
    mgr, cfg, pipes, _ = make(tmp_path, [utt(OWNER_B), utt(STRANGER), utt(OWNER_B, level=0.0005)])
    enrolled(mgr)
    before = mgr.store.load()
    mgr.start_test(attempts=5)
    j = finish(mgr)
    assert j["status"] == "done" and j["kind"] == "test"
    bands = [s["band"] for s in j["samples"]]
    assert bands == ["accepted", "failed", "very_low"]
    assert j["samples"][0]["accepted"] and not j["samples"][1]["accepted"]
    assert j["samples"][2]["hint"] and j["samples"][2]["score"] is None
    r = j["report"]
    assert r["attempts"] == 3 and r["accepted"] == 1 and r["threshold"] == cfg.acceptance_threshold
    assert r["min_score"] < cfg.acceptance_threshold <= r["max_score"]
    assert "nothing was said" in j["message"].lower()
    after = mgr.store.load()
    assert after.enrolled_at == before.enrolled_at and np.allclose(after.centroid, before.centroid)
    assert pipes[0].stopped


def test_test_attempts_are_limited_to_what_was_asked(tmp_path):
    mgr, cfg, _, _ = make(tmp_path, [utt(OWNER_B)] * 8)
    enrolled(mgr)
    snap = mgr.start_test(attempts=2)
    assert snap["total"] == 2
    j = finish(mgr)
    assert j["report"]["attempts"] == 2 and j["message"] == "Test finished."
    mgr2, *_ = make(tmp_path, [])
    assert mgr2.start_test(attempts=999)["total"] == 10       # capped
    finish(mgr2)
    assert mgr2.start_test(attempts=0)["total"] == 1          # never zero
    finish(mgr2)


def test_voiceprint_from_another_model_fails_cleanly(tmp_path):
    mgr, cfg, _, _ = make(tmp_path, [utt(OWNER_B)])
    emb = FakeEmbedder()
    mgr.store.save_enrollment([emb.embed(utt(OWNER).audio, 16000)] * 3, [2.0] * 3, "some:other-model")
    mgr.start_test()
    j = finish(mgr)
    assert j["status"] == "failed" and "re-enroll" in j["message"]


def test_shutdown_stops_a_running_job(tmp_path):
    mgr, cfg, pipes, _ = make(tmp_path, [], fast=False)
    mgr.sample_timeout = 30
    mgr.start_enroll()
    for _ in range(400):
        if mgr.snapshot().get("step") == "recording":
            break
        time.sleep(0.01)
    t0 = time.monotonic()
    mgr.shutdown(wait=5)
    assert time.monotonic() - t0 < 5 and mgr.running() is False
    assert pipes and pipes[0].stopped


def test_a_new_job_replaces_the_old_result(tmp_path):
    mgr, cfg, _, _ = make(tmp_path, [utt(OWNER)] * 10, fast=False)
    mgr.start_enroll()
    first = finish(mgr)
    mgr.start_test(attempts=1)
    second = finish(mgr)
    assert second["id"] == first["id"] + 1 and second["kind"] == "test"
