#!/usr/bin/env node
/**
 * Hey Cole - Patch 22: enrolling a voice must not count towards the 3-unrecognised-voices lock.
 *
 * Why it happened: every enrolment sentence starts with "Hey Cole,". The running voice loop (python -m app.interpreter
 * listen) hears the same microphone, wakes on it, fails the voice check (nothing enrolled yet, or a different
 * voiceprint) and counts each sentence as an unrecognised voice. Five sentences = locked before you finish.
 *
 * What this patch does:
 *  - While an enrol or a recognition test is running (dashboard buttons, or python -m app.verification enroll / test),
 *    it writes a small "voice job active" flag file next to voice_auth.db (pc/data/voice_job_active.json) and keeps it
 *    fresh while the job runs.
 *  - The voice loop checks that flag before every voice check. While it is active the loop does NOT check the voice,
 *    does NOT count a failure, does NOT beep, and does NOT run any command (so "Hey Cole, turn on the red light" said
 *    during enrolment does not switch the light on). Failures counted just before enrolment started are forgiven.
 *  - After the job ends the pause lasts a few more seconds (so the tail of the last sentence is not counted either).
 *  - If a job crashes or the PC is switched off mid-enrol, the flag expires by itself after 15 s.
 *  - An existing lock is never lifted by this: only the admin password does that.
 *
 * Usage (from the repo root):  node patch_22_pc_no_lock_while_enrolling.mjs   [--dry-run]
 * Needs patches up to 21. Idempotent. PC only (nothing changes on the Pi, no frontend rebuild).
 * Afterwards restart:  python -m app.dashboard_backend   and   python -m app.interpreter listen
 */
import fs from "node:fs";
import path from "node:path";

const DRY = process.argv.includes("--dry-run");
const ROOT = process.cwd();
const p = (...a) => path.join(ROOT, ...a);
const log = (tag, msg) => console.log("  " + tag.padEnd(9) + " " + msg);

const readText = (f) => fs.readFileSync(f, "utf8").replace(/^\uFEFF/, "");
const eolOf = (s) => (s.includes("\r\n") ? "\r\n" : "\n");
const toEol = (s, eol) => s.replace(/\r\n/g, "\n").replace(/\n/g, eol);
function write(rel, content) {
  const file = p(rel);
  const exists = fs.existsSync(file);
  if (exists && readText(file).replace(/\r\n/g, "\n") === content) return log("same", rel);
  log(exists ? "update" : "create", rel);
  if (DRY) return;
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, content);
}
// Replace text pairs in an existing file (LF or CRLF). All anchors must be found, otherwise nothing is changed.
let warned = false;
function editPairs(rel, marker, pairs) {
  const file = p(rel);
  if (!fs.existsSync(file)) { warned = true; return log("skip", rel + " (missing)"); }
  const cur = readText(file);
  if (cur.includes(marker)) return log("same", rel + " (already patched)");
  const eol = eolOf(cur);
  let next = cur;
  for (const [from, to] of pairs) {
    const a = toEol(from, eol);
    if (!next.includes(a)) { warned = true; return log("WARN", rel + ": expected text not found, nothing changed in this file"); }
    next = next.replace(a, () => toEol(to, eol));
  }
  log("update", rel);
  if (!DRY) fs.writeFileSync(file, next);
}
// Add lines after the first line matching one of the regexes (tried in order).
function addAfterLine(rel, marker, res, makeLines) {
  const file = p(rel);
  if (!fs.existsSync(file)) { warned = true; return log("skip", rel + " (missing)"); }
  const cur = readText(file);
  if (cur.includes(marker)) return log("same", rel + " (already patched)");
  const re = res.find((r) => r.test(cur));
  if (!re) { warned = true; return log("WARN", rel + ": anchor line not found, nothing changed"); }
  const eol = eolOf(cur);
  log("update", rel);
  if (!DRY) fs.writeFileSync(file, cur.replace(re, (line) => [line, ...makeLines()].join(eol)));
}
function appendBlock(rel, marker, lines) {
  const file = p(rel);
  const cur = fs.existsSync(file) ? readText(file) : "";
  if (cur.includes(marker)) return log("same", rel + " (already patched)");
  const eol = cur ? eolOf(cur) : "\n";
  log(cur ? "update" : "create", rel);
  if (!DRY) fs.writeFileSync(file, cur + (cur && !/\n$/.test(cur) ? eol : "") + lines.join(eol) + eol);
}

if (!fs.existsSync(p("pc", "app", "interpreter", "__main__.py"))) {
  console.error("\nERROR: run this from the repo root (the folder that contains pc/ and pi/).");
  process.exit(1);
}
if (!fs.existsSync(p("pc", "app", "credentials", "lock.py"))) {
  console.log("  NOTE      patch 21 (pc/app/credentials/lock.py) is not applied here; apply patches 19 to 21 first.");
}

// ================================================================ the flag file
write("pc/app/verification/busy.py", `"""Part 22: tells the running voice loop that a voice job (enrol / recognition test) is in progress.

Every enrolment sentence starts with "Hey Cole,", so the voice loop (python -m app.interpreter listen) wakes on it and
would count each one as an unrecognised voice. The job marks itself with a small file next to voice_auth.db; the voice
loop checks it before every voice check and, while it is active, neither checks, counts, beeps nor runs a command.

    flag = VoiceJobFlag.beside(cfg.resolve(cfg.voice_auth_db))     # pc/data/voice_job_active.json
    flag.begin("enroll")      # job starts: the file is kept fresh by a small background thread
    flag.end()                # job ends: a short grace period follows (the tail of the last sentence)
    flag.active()             # the voice loop asks

If the job dies without calling end(), the flag expires by itself after RUNNING_TTL_S seconds. Every file problem is
swallowed: a flag that cannot be written must never break enrolment.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

RUNNING_TTL_S = 15.0     # a "running" flag that has not been refreshed for this long is stale (crashed job)
GRACE_S = 5.0            # after the job ends, keep ignoring voices this long
BEAT_S = 2.0             # how often a running job refreshes the file


class VoiceJobFlag:
    def __init__(self, path, clock=time.time, beat_s: float = BEAT_S):
        self.path = Path(path)
        self._clock = clock
        self._beat_s = beat_s
        self._stop = None
        self._thread = None

    @classmethod
    def beside(cls, voice_auth_db) -> "VoiceJobFlag":
        return cls(Path(voice_auth_db).with_name("voice_job_active.json"))

    # ------------------------------------------------------------------ the voice loop asks
    def active(self) -> bool:
        try:
            age = self._clock() - os.path.getmtime(self.path)
        except OSError:
            return False
        age = max(age, 0.0)
        try:
            state = json.loads(self.path.read_text(encoding="utf-8")).get("state")
        except Exception:
            state = "running"          # being rewritten at this very moment: treat as running
        return age < (RUNNING_TTL_S if state == "running" else GRACE_S)

    # ------------------------------------------------------------------ the job tells
    def _write(self, state: str, kind: str) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps({"state": state, "kind": kind}), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass

    def begin(self, kind: str = "enroll") -> None:
        self._stop_beat()
        self._write("running", kind)
        stop = threading.Event()
        self._stop = stop

        def beat() -> None:
            while not stop.wait(self._beat_s):
                try:
                    os.utime(self.path, None)
                except OSError:
                    pass

        self._thread = threading.Thread(target=beat, name="voice-job-flag", daemon=True)
        self._thread.start()

    def _stop_beat(self) -> None:
        if self._stop is not None:
            self._stop.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(1.0)
        self._stop = None
        self._thread = None

    def end(self) -> None:
        """The job is over (done, failed or cancelled). The voice loop keeps ignoring voices for GRACE_S seconds."""
        self._stop_beat()
        if self.path.exists():
            self._write("ended", "")
`);

// ================================================================ the dashboard's voice jobs (enrol + recognition test)
editPairs("pc/app/voice_jobs/manager.py", "VoiceJobFlag", [
  ["from ..verification.config import VerificationConfig\n",
   "from ..verification.busy import VoiceJobFlag                  # Part 22\nfrom ..verification.config import VerificationConfig\n"],
  ["        self.sample_timeout = SAMPLE_TIMEOUT_S\n",
   "        self._flag = VoiceJobFlag.beside(cfg.resolve(cfg.voice_auth_db))     # Part 22: tells the voice loop not to count these voices\n        self.sample_timeout = SAMPLE_TIMEOUT_S\n"],
  ["        try:\n            target(job_id, cancel, *args)\n        except _Stop:",
   "        kind = \"job\"\n        with self._lock:\n            if self._job is not None:\n                kind = str(self._job.get(\"kind\", \"job\"))\n        self._flag.begin(kind)                                  # Part 22\n        try:\n            target(job_id, cancel, *args)\n        except _Stop:"],
  ["        finally:\n            self._update(job_id, finished_at=self._clock())",
   "        finally:\n            self._flag.end()                                    # Part 22: a few seconds of grace, then voices count again\n            self._update(job_id, finished_at=self._clock())"],
]);

// ================================================================ the command line: python -m app.verification enroll / test
editPairs("pc/app/verification/__main__.py", "VoiceJobFlag", [
  ["from .enroll import EnrollmentSession, run_enrollment\n",
   "from .enroll import EnrollmentSession, run_enrollment\nfrom .busy import VoiceJobFlag                                # Part 22\n"],
  ["    pipe.start()\n    try:\n        rep = run_enrollment(sess, next_sample, print)",
   "    flag = VoiceJobFlag.beside(cfg.resolve(cfg.voice_auth_db))    # Part 22: the running voice loop must not count these voices\n    flag.begin(\"enroll\")\n    pipe.start()\n    try:\n        rep = run_enrollment(sess, next_sample, print)"],
  ["    finally:\n        pipe.stop()\n",
   "    finally:\n        flag.end()                                                # Part 22\n        pipe.stop()\n"],
  ["    scores = []\n    pipe.start()\n",
   "    scores = []\n    flag = VoiceJobFlag.beside(cfg.resolve(cfg.voice_auth_db))    # Part 22\n    flag.begin(\"test\")\n    pipe.start()\n"],
  ["    finally:\n        pipe.stop()\n",
   "    finally:\n        flag.end()                                                # Part 22\n        pipe.stop()\n"],
]);

// ================================================================ the voice loop
editPairs("pc/app/interpreter/__main__.py", "VoiceJobFlag", [
  ["    from ..credentials.lock import LockState                # Part 21\n",
   "    from ..credentials.lock import LockState                # Part 21\n    from ..verification.busy import VoiceJobFlag            # Part 22\n"],
  ["    lockfile = LockState.beside(unlock.store.path)           # Part 21: the dashboard shows its lock screen from this file\n",
   "    lockfile = LockState.beside(unlock.store.path)           # Part 21: the dashboard shows its lock screen from this file\n" +
   "    jobflag = VoiceJobFlag.beside(vcfg.resolve(vcfg.voice_auth_db)) if verifier else None    # Part 22: enrol / test running?\n" +
   "    job_note = False\n"],
  ["            if vi and (not via_ptt or a.ptt_verify):         # Part 18: the button skips the voice check (see --ptt-verify)\n",
   "            if vi and (not via_ptt or a.ptt_verify):         # Part 18: the button skips the voice check (see --ptt-verify)\n" +
   "                if jobflag is not None and jobflag.active():     # Part 22: enrolling / testing a voice right now\n" +
   "                    if not job_note:\n" +
   "                        job_note = True\n" +
   "                        print(\"  (enrol / voice test is running: the voice check is paused. Nothing is counted, beeped or sent.)\")\n" +
   "                    if tracker is not None and not tracker.locked:\n" +
   "                        tracker.reset()                          # forgive anything counted just before enrolment started\n" +
   "                    ev.idle(rep)\n" +
   "                    continue\n" +
   "                job_note = False\n"],
]);

// ================================================================ tests
write("pc/tests/test_patch22.py", `"""Part 22: enrolling a voice must not count towards the lock (the voice loop pauses while a voice job runs)."""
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
`);

// ================================================================ .gitignore + docs
appendBlock(".gitignore", "voice_job_active", ["", "# Flag that pauses the lock while a voice is being enrolled (Part 22)", "pc/data/voice_job_active.json", "pc/data/voice_job_active.json.tmp"]);

write("docs/PART22.md", `# Part 22 - enrolling must not count towards the lock

## The problem

Every enrolment sentence starts with "Hey Cole,". The running voice loop (\`python -m app.interpreter listen\`) hears the same
microphone, wakes on it, fails the voice check (nothing enrolled yet, or a different voice) and counted each sentence as an
unrecognised voice. Five sentences meant the third one locked Cole, in the middle of enrolling.

## The fix

- While an **enrol** or a **recognition test** runs (dashboard buttons, or \`python -m app.verification enroll\` / \`test\`),
  it keeps a small flag file, \`pc/data/voice_job_active.json\`, next to \`voice_auth.db\`.
- Before every voice check the voice loop looks at that flag. While it is on, the loop **does not check the voice, does not
  count a failure, does not beep and does not run any command**. It prints one line:
  \`(enrol / voice test is running: the voice check is paused ...)\`.
- Failures counted just before the enrolment started are forgiven (unless Cole is already locked).
- After the job ends the pause lasts about 5 more seconds, so the tail of the last sentence is not counted either.
  That means: after "Voiceprint saved", wait a few seconds before your first command.
- A crashed job or a switched-off PC cannot leave the pause on: the flag expires by itself after 15 s without a heartbeat.
- An existing lock is never lifted by this. Only the admin password unlocks.

## After applying

Restart \`python -m app.dashboard_backend\` and \`python -m app.interpreter listen\`. No frontend rebuild, nothing on the Pi.
To test: with \`listen\` running, enrol (or delete the voice and enrol again) and say all the sentences. The listen window shows
the "paused" line, the buzzer stays quiet and Cole does not lock. Then say "Hey Cole" three times with a voice that is not
enrolled: it still locks.
`);
addAfterLine("docs/PROGRESS.md", "| 22 ", [/^\| 21 .*$/m, /^\| 20 .*$/m, /^\| 19 .*$/m], () =>
  ["| 22   | PC: enrolling / voice test no longer counts towards the 3-unrecognised-voices lock | Applied (docs/PART22.md) |"]);

console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warned ? "\nSome edits were skipped: see the WARN lines above." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n  cd pc\n  pytest -q tests/test_patch22.py tests/test_voice_jobs.py\n" +
  "  (restart BOTH:  python -m app.dashboard_backend   and   python -m app.interpreter listen)\n");
