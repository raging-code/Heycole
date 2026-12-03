"""Background jobs that use the PC's microphone: enrol / re-enrol the owner voice, and the recognition test (Part 11G).

Plain Python, no web framework. One job runs at a time, in its own thread, so a dashboard request returns at once
and the page follows progress by asking for the job state.

    jobs = VoiceJobManager(cfg)
    jobs.start_enroll()          # records the enrollment sentences; saves ONLY if the samples agree with each other
    jobs.start_test(attempts=5)  # scores what you say against the saved voiceprint; saves nothing
    jobs.snapshot()              # {"status": "running", "step": "recording", "prompt": "...", ...}
    jobs.cancel()

Rules:
  * Re-enrolling touches voice_auth.db only (plan Sections 4 and 10). The old voiceprint is replaced in ONE transaction
    at the very end, so a cancelled, failed or inconsistent run leaves the old voiceprint exactly as it was.
  * Only embeddings are stored (by the existing store). Recordings are never saved and never leave this module.
  * The recognition test never counts towards the lockout: it only reports scores.
  * Nothing in a snapshot contains audio, an embedding or a file path.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List, Optional

from ..verification.busy import VoiceJobFlag                  # Part 22
from ..verification.config import VerificationConfig
from ..verification.embedder import SpeakerModelMissing, model_present
from ..verification.enroll import EnrollmentSession, run_enrollment
from ..verification.store import VoiceAuthStore, VoiceprintError
from ..verification.verifier import SpeakerVerifier

SAMPLE_TIMEOUT_S = 30.0          # how long to wait for one sentence
MAX_SILENT_TIMEOUTS = 3          # this many sentences in a row with nothing heard -> the microphone is the problem
TEST_TIMEOUT_S = 20.0            # the recognition test ends when nothing is said for this long
MAX_LOG = 40
MAX_ATTEMPTS = 10
ENROLL_END_SILENCE_MS = 1300     # tolerate the pause after "Hey Cole," (same as the command-line enroll)


class JobBusy(RuntimeError):
    """Another voice job is already running."""


class JobRefused(RuntimeError):
    """The job cannot start (no speaker model, nothing enrolled ...). The message is safe to show."""


class _Stop(Exception):
    """Internal: the job was cancelled."""


class _Fail(Exception):
    """Internal: the job failed with a message that is safe to show."""


def _default_pipeline(end_silence_ms: Optional[int] = None):
    from ..audio.config import load_audio_config
    from ..audio.pipeline import AudioPipeline
    acfg = load_audio_config()
    if end_silence_ms:
        acfg.end_silence_ms = end_silence_ms
    return AudioPipeline(acfg)


def _default_embedder(cfg: VerificationConfig):
    from ..verification.embedder import EcapaEmbedder
    return EcapaEmbedder(cfg)


class VoiceJobManager:
    def __init__(self, cfg: VerificationConfig,
                 pipeline_factory: Optional[Callable[[Optional[int]], Any]] = None,
                 embedder_factory: Optional[Callable[[VerificationConfig], Any]] = None,
                 on_finish: Optional[Callable[[Dict[str, Any]], None]] = None,
                 clock: Callable[[], float] = time.time):
        self.cfg = cfg
        self._pipeline_factory = pipeline_factory or _default_pipeline
        self._embedder_factory = embedder_factory or _default_embedder
        self._on_finish = on_finish
        self._clock = clock
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._cancel = threading.Event()
        self._job: Optional[Dict[str, Any]] = None
        self._seq = 0
        self._flag = VoiceJobFlag.beside(cfg.resolve(cfg.voice_auth_db))     # Part 22: tells the voice loop not to count these voices
        self.sample_timeout = SAMPLE_TIMEOUT_S
        self.test_timeout = TEST_TIMEOUT_S

    # ------------------------------------------------------------------ public
    @property
    def store(self) -> VoiceAuthStore:
        return VoiceAuthStore(self.cfg.resolve(self.cfg.voice_auth_db))

    def running(self) -> bool:
        with self._lock:
            return self._job is not None and self._job["status"] == "running"

    def snapshot(self) -> Dict[str, Any]:
        """A copy of the current (or most recent) job. {"status": "idle"} if none has run."""
        with self._lock:
            if self._job is None:
                return {"status": "idle"}
            j = dict(self._job)
            j["log"] = list(j["log"])
            j["samples"] = [dict(s) for s in j["samples"]] if j.get("samples") is not None else None
            j["report"] = dict(j["report"]) if j.get("report") else None
            return j

    def start_enroll(self) -> Dict[str, Any]:
        self._check_ready(need_voiceprint=False)
        return self._launch("enroll", self._run_enroll, {"total": self.cfg.enrollment_samples, "n": 0, "prompt": None})

    def start_test(self, attempts: int = 5) -> Dict[str, Any]:
        attempts = max(1, min(int(attempts), MAX_ATTEMPTS))
        self._check_ready(need_voiceprint=True)
        return self._launch("test", self._run_test, {"total": attempts, "n": 0, "prompt": None, "samples": []},
                            attempts)

    def cancel(self) -> bool:
        """Ask the running job to stop. Returns False if nothing was running."""
        with self._lock:
            if self._job is None or self._job["status"] != "running":
                return False
            self._job["step"] = "stopping"
        self._cancel.set()
        return True

    def shutdown(self, wait: float = 3.0) -> None:
        """Stop any running job (used when the server stops)."""
        self._cancel.set()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(wait)

    def wait(self, timeout: float = 10.0) -> bool:
        """Block until the job thread ends (tests and scripts). True if it ended."""
        t = self._thread
        if t is None:
            return True
        t.join(timeout)
        return not t.is_alive()

    # ------------------------------------------------------------------ internals
    def _check_ready(self, need_voiceprint: bool) -> None:
        if not model_present(self.cfg.resolve(self.cfg.model_dir)):
            raise JobRefused("The speaker model is not downloaded yet. On the PC run: python -m app.verification download")
        if need_voiceprint:
            try:
                enrolled = self.store.is_enrolled()
            except Exception:
                raise JobRefused("The saved voiceprint could not be read. Enrol your voice again.")
            if not enrolled:
                raise JobRefused("No voice is enrolled yet. Enrol first.")

    def _launch(self, kind: str, target: Callable[..., None], extra: Dict[str, Any], *args) -> Dict[str, Any]:
        with self._lock:
            if self._job is not None and self._job["status"] == "running":
                raise JobBusy("a voice job is already running")
            self._seq += 1
            self._cancel = threading.Event()
            self._job = {"id": self._seq, "kind": kind, "status": "running", "step": "starting",
                         "started_at": self._clock(), "finished_at": None, "message": None,
                         "log": [], "report": None, "saved": False, **extra}
            job_id, cancel = self._seq, self._cancel
            self._thread = threading.Thread(target=self._guard, args=(job_id, cancel, target) + args,
                                            name=f"voice-job-{kind}", daemon=True)
            self._thread.start()
        return self.snapshot()

    def _update(self, job_id: int, **fields: Any) -> None:
        with self._lock:
            if self._job is not None and self._job["id"] == job_id:
                self._job.update(fields)

    def _say(self, job_id: int, text: str) -> None:
        text = str(text).strip()
        if not text:
            return
        with self._lock:
            if self._job is not None and self._job["id"] == job_id:
                self._job["log"].append(text[:200])
                del self._job["log"][:-MAX_LOG]

    def _guard(self, job_id: int, cancel: threading.Event, target: Callable[..., None], *args) -> None:
        """Run the job; whatever happens, it ends in done / cancelled / failed, and the microphone is released."""
        kind = "job"
        with self._lock:
            if self._job is not None:
                kind = str(self._job.get("kind", "job"))
        self._flag.begin(kind)                                  # Part 22
        try:
            target(job_id, cancel, *args)
        except _Stop:
            self._update(job_id, status="cancelled", step="stopped", message="Stopped. Nothing was changed.")
        except _Fail as exc:
            self._update(job_id, status="failed", step="failed", message=str(exc))
        except SpeakerModelMissing:
            self._update(job_id, status="failed", step="failed",
                         message="The speaker model could not be loaded. Run: python -m app.verification download")
        except VoiceprintError as exc:
            self._update(job_id, status="failed", step="failed", message=str(exc)[:200])
        except Exception as exc:        # microphone missing, driver errors ...: never leave the job "running" forever
            name = type(exc).__name__
            self._update(job_id, status="failed", step="failed",
                         message=f"The microphone or speaker check failed ({name}). Check the microphone and try again.")
        finally:
            self._flag.end()                                    # Part 22: a few seconds of grace, then voices count again
            self._update(job_id, finished_at=self._clock())
            if self._on_finish is not None:
                try:
                    self._on_finish(self.snapshot())
                except Exception:
                    pass

    def _next_utterance(self, pipe, cancel: threading.Event, timeout_s: float):
        """Wait for one utterance. Returns None on timeout; raises _Stop if cancelled."""
        deadline = time.monotonic() + timeout_s
        while True:
            if cancel.is_set():
                raise _Stop()
            utt = pipe.get_utterance(timeout=0.5)
            if utt is not None:
                return utt
            if time.monotonic() >= deadline:
                return None

    @staticmethod
    def _drain(pipe) -> None:
        for _ in range(200):
            if pipe.get_utterance(timeout=0) is None:
                break

    # ------------------------------------------------------------------ enrol
    def _run_enroll(self, job_id: int, cancel: threading.Event) -> None:
        self._update(job_id, step="loading")
        self._say(job_id, "Loading the speaker model ...")
        emb = self._embedder_factory(self.cfg)
        ensure = getattr(emb, "_ensure", None)
        if ensure is not None:
            ensure()
        if cancel.is_set():
            raise _Stop()
        sess = EnrollmentSession(self.cfg, emb)
        pipe = self._pipeline_factory(ENROLL_END_SILENCE_MS)
        silent = {"n": 0}

        def next_sample(prompt, n, total):
            self._drain(pipe)
            self._update(job_id, step="recording", prompt=prompt, n=n, total=total)
            utt = self._next_utterance(pipe, cancel, self.sample_timeout)
            if utt is None:
                silent["n"] += 1
                if silent["n"] >= MAX_SILENT_TIMEOUTS:
                    raise _Fail("Nothing was heard. Check that the right microphone is selected and not muted.")
                return None
            silent["n"] = 0
            return utt.audio, utt.sample_rate

        pipe.start()
        try:
            rep = run_enrollment(sess, next_sample, lambda m: self._say(job_id, m))
        finally:
            try:
                pipe.stop()
            except Exception:
                pass
        if cancel.is_set():
            raise _Stop()
        report = {"samples": rep.n_samples, "scores": [round(float(x), 3) for x in rep.loo_scores],
                  "min_score": round(rep.min_score, 3), "mean_score": round(rep.mean_score, 3),
                  "consistent": bool(rep.consistent),
                  "suggested_threshold": rep.suggested_threshold, "warnings": list(rep.warnings)}
        self._update(job_id, report=report, prompt=None)
        if not rep.consistent:
            raise _Fail("Not saved: your samples were too different from each other. Sit at your normal distance in a "
                        "quiet room, check the microphone level, and try again. Your old voiceprint is unchanged.")
        self._update(job_id, step="saving")
        sess.save(self.store)                      # voice_auth.db only; one transaction
        self._update(job_id, status="done", step="done", saved=True,
                     message="Voiceprint saved. Restart the voice loop (listen) so it uses the new voice.")

    # ------------------------------------------------------------------ recognition test
    def _run_test(self, job_id: int, cancel: threading.Event, attempts: int) -> None:
        self._update(job_id, step="loading")
        emb = self._embedder_factory(self.cfg)
        ensure = getattr(emb, "_ensure", None)
        if ensure is not None:
            ensure()
        vp = self.store.load()
        if vp is None:
            raise _Fail("No voice is enrolled yet. Enrol first.")
        verifier = SpeakerVerifier(self.cfg, emb, vp)
        pipe = self._pipeline_factory(None)
        pipe.start()
        scores: List[float] = []
        results: List[Dict[str, Any]] = []
        ended_early = False
        try:
            for n in range(1, attempts + 1):
                self._drain(pipe)
                self._update(job_id, step="listening", n=n, prompt="Say anything (a second or more).")
                utt = self._next_utterance(pipe, cancel, self.test_timeout)
                if utt is None:
                    ended_early = True
                    break
                r = verifier.verify(utt.audio, utt.sample_rate)
                item = {"band": r.band.value, "score": None if r.score is None else round(r.score, 3),
                        "accepted": r.accepted,
                        "hint": r.quality.hint() if (r.retry and r.quality is not None) else ""}
                results.append(item)
                if r.score is not None:
                    scores.append(r.score)
                self._update(job_id, samples=list(results), n=n)
        finally:
            try:
                pipe.stop()
            except Exception:
                pass
        report = {"attempts": len(results), "accepted": sum(1 for x in results if x["accepted"]),
                  "threshold": self.cfg.acceptance_threshold,
                  "min_score": round(min(scores), 3) if scores else None,
                  "max_score": round(max(scores), 3) if scores else None,
                  "mean_score": round(sum(scores) / len(scores), 3) if scores else None}
        msg = "Nothing was said for a while, so the test ended." if ended_early else "Test finished."
        self._update(job_id, status="done", step="done", report=report, prompt=None, message=msg)
