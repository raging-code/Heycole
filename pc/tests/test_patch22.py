"""Part 22: enrolling a voice must not count towards the lock (the voice loop pauses while a voice job runs)."""
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from app.verification.busy import GRACE_S, RUNNING_TTL_S, VoiceJobFlag
from app.verification.config import VerificationConfig
from app.voice_jobs import VoiceJobManager

OWNER = np.array([1, 2, 3, 4, 5, 6, 7, 8], dtype=np.float32)


def utt(vec, seconds=2.0, level=0.5):
    n = int(16000 * seconds) // 8 * 8
    v = np.asarray(vec, dtype=np.float32)
    return SimpleNamespace(audio=np.repeat(v / np.abs(v).max() * level, n // 8), sample_rate=16000)


class FakeEmbedder:
    model_id = "fake:model"

    def _ensure(self):
        pass

    def embed(self, audio, sample_rate):
        return np.asarray(audio, dtype=np.float32).reshape(8, -1).mean(axis=1)


class SpyPipe:
    """A microphone that plays utterances and records whether the voice-job flag was active while it was listened to."""

    def __init__(self, items, flag_path):
        self.items = list(items)
        self.flag = VoiceJobFlag(flag_path)
        self.seen = []

    def start(self):
        pass

    def stop(self):
        pass

    def get_utterance(self, timeout=0.0):
        if not timeout:
            return None
        self.seen.append(self.flag.active())
        if self.items:
            return self.items.pop(0)
        time.sleep(0.005)
        return None


def old(path, seconds):
    t = time.time() - seconds
    os.utime(path, (t, t))


# ------------------------------------------------------------------ the flag
def test_flag_is_off_by_default(tmp_path):
    assert VoiceJobFlag.beside(tmp_path / "va.db").active() is False


def test_flag_is_on_while_running_and_stays_on_for_a_short_grace(tmp_path):
    f = VoiceJobFlag.beside(tmp_path / "va.db")
    f.begin("enroll")
    assert f.active()
    f.end()
    assert f.active()                                     # the tail of the last sentence is still ignored
    assert json.loads(f.path.read_text())["state"] == "ended"
    old(f.path, GRACE_S + 1)
    assert not f.active()


def test_a_crashed_job_expires_by_itself(tmp_path):
    f = VoiceJobFlag(tmp_path / "voice_job_active.json", beat_s=999)
    f.begin("enroll")
    old(f.path, RUNNING_TTL_S + 1)                        # the job died: nobody refreshes the file any more
    assert not f.active()
    f.end()


def test_the_heartbeat_keeps_a_long_job_active(tmp_path):
    f = VoiceJobFlag(tmp_path / "voice_job_active.json", beat_s=0.05)
    f.begin("enroll")
    old(f.path, 10)
    time.sleep(0.3)
    assert f.active()
    f.end()


def test_a_missing_or_damaged_flag_never_raises(tmp_path):
    f = VoiceJobFlag(tmp_path / "nope" / "x.json")
    f.end()                                               # no begin, no file: nothing happens
    assert not f.active()
    g = VoiceJobFlag(tmp_path / "bad.json")
    g.path.write_text("{ not json")
    assert g.active()                                     # fresh and unreadable = being rewritten right now
    old(g.path, 60)
    assert not g.active()


# ------------------------------------------------------------------ the dashboard's jobs set it
def make(tmp_path, items):
    model = tmp_path / "model"
    model.mkdir()
    for name in ("hyperparams.yaml", "embedding_model.ckpt"):
        (model / name).write_text("x")
    cfg = VerificationConfig(model_dir=str(model), voice_auth_db=str(tmp_path / "va.db"))
    pipes = []

    def factory(end_silence_ms):
        pipes.append(SpyPipe(items, Path(cfg.resolve(cfg.voice_auth_db)).with_name("voice_job_active.json")))
        return pipes[-1]

    mgr = VoiceJobManager(cfg, pipeline_factory=factory, embedder_factory=lambda c: FakeEmbedder())
    mgr.sample_timeout = 0.05
    return mgr, cfg, pipes


def test_the_voice_loop_and_the_job_use_the_same_flag_file(tmp_path):
    mgr, cfg, _ = make(tmp_path, [])
    assert mgr._flag.path == VoiceJobFlag.beside(cfg.resolve(cfg.voice_auth_db)).path


def test_enrolment_marks_itself_active_while_it_listens(tmp_path):
    mgr, cfg, pipes = make(tmp_path, [utt(OWNER)] * 5)
    mgr.sample_timeout = 5
    mgr.start_enroll()
    assert mgr.wait(10)
    assert mgr.snapshot()["status"] == "done"
    assert pipes[0].seen and all(pipes[0].seen)           # the voice loop would have been paused for every sentence
    flag = VoiceJobFlag.beside(cfg.resolve(cfg.voice_auth_db))
    assert flag.active()                                  # grace period after the end
    assert json.loads(flag.path.read_text())["state"] == "ended"


def test_a_failed_job_still_ends_the_flag(tmp_path):
    mgr, cfg, _ = make(tmp_path, [])                      # nothing is ever said: the job fails
    mgr.start_enroll()
    assert mgr.wait(10)
    assert mgr.snapshot()["status"] == "failed"
    flag = VoiceJobFlag.beside(cfg.resolve(cfg.voice_auth_db))
    assert json.loads(flag.path.read_text())["state"] == "ended"
    old(flag.path, GRACE_S + 1)
    assert not flag.active()


# ------------------------------------------------------------------ the voice loop honours it
def test_the_voice_loop_checks_the_flag_before_it_checks_the_voice():
    src = (Path(__file__).resolve().parents[1] / "app" / "interpreter" / "__main__.py").read_text(encoding="utf-8")
    flag_at = src.index("jobflag.active()")
    assert flag_at < src.index("o = vi.process(cmd)")      # paused before any voice check, failure count or command
    block = src[flag_at:src.index("o = vi.process(cmd)")]
    assert "continue" in block and "tracker.locked" in block
