#!/usr/bin/env node
/**
 * Hey Cole - Patch 19: the running voice loop follows the voiceprint on disk.
 *
 * Bug: `python -m app.interpreter listen` loaded the voiceprint ONCE at start. Deleting the voice on the dashboard
 * only emptied voice_auth.db, so the loop kept the old voiceprint in memory and kept recognising you until restarted.
 *
 * Fix:
 *  - new app/verification/watch.py (VoiceprintWatcher): before every voice check, re-read voice_auth.db. If the voice was
 *    deleted -> nobody is accepted (NOT_ENROLLED, no command runs). If a voice was (re-)enrolled -> it is used straight away.
 *    A damaged or wrong-model voiceprint also means "nobody is accepted". The failure counter is reset on any change.
 *  - listen no longer quits at start when no voice is enrolled: it stays up, refuses every voice, and picks the
 *    voiceprint up as soon as you enrol (no restart).
 *  - hold-to-talk (which skips the voice check) is refused while Cole is LOCKED, so the lock cannot be walked around.
 *  - lock after 3 unrecognised voices is already built (verification.consecutive_failures_to_lock: 3); it now also
 *    works for a voiceprint enrolled/changed while listen is running. Not changed: unclear audio never counts as a failure.
 *
 * Usage (from the repo root):  node patch_19_pc_voiceprint_follow_disk.mjs   [--dry-run]
 * Needs patches up to 18. Idempotent.
 */
import fs from "node:fs";
import path from "node:path";

const DRY = process.argv.includes("--dry-run");
const ROOT = process.cwd();
const p = (...a) => path.join(ROOT, ...a);
const log = (tag, msg) => console.log("  " + tag.padEnd(9) + " " + msg);

const readText = (f) => fs.readFileSync(f, "utf8").replace(/^﻿/, "");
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
// Add lines after the first line matching a regex.
function addAfterLine(rel, marker, re, makeLines) {
  const file = p(rel);
  if (!fs.existsSync(file)) { warned = true; return log("skip", rel + " (missing)"); }
  const cur = readText(file);
  if (cur.includes(marker)) return log("same", rel + " (already patched)");
  if (!re.test(cur)) { warned = true; return log("WARN", rel + ": anchor line not found, nothing changed"); }
  const eol = eolOf(cur);
  log("update", rel);
  if (!DRY) fs.writeFileSync(file, cur.replace(re, (line, i) => [line, ...makeLines(i)].join(eol)));
}

if (!fs.existsSync(p("pc", "app", "interpreter", "__main__.py"))) {
  console.error("\nERROR: run this from the repo root (the folder that contains pc/ and pi/).");
  process.exit(1);
}

// ---------------------------------------------------------------- new module
write("pc/app/verification/watch.py", `"""Part 19: keep the running voice loop in step with the voiceprint stored on disk.

The voice loop used to read the voiceprint once, at start. Deleting the voice on the dashboard only empties
voice_auth.db, so the loop went on recognising the old voice until it was restarted. VoiceprintWatcher.sync() is
called before every voice check and makes the in-memory verifier match the database:

    voice deleted        -> verifier.voiceprint = None   (every voice is NOT_ENROLLED: no command runs)
    voice (re-)enrolled  -> the new voiceprint is used at once
    unreadable / wrong model -> treated as "not enrolled" (fail closed)

The failed-attempt counter and any lock are reset whenever the stored voiceprint changes.
"""
from __future__ import annotations

from typing import Optional


class VoiceprintWatcher:
    def __init__(self, store, verifier, tracker=None):
        self.store = store
        self.verifier = verifier
        self.tracker = tracker
        self._sig = self._signature(verifier.voiceprint)

    @staticmethod
    def _signature(vp):
        return None if vp is None else (vp.enrolled_at, vp.model_id, vp.n_samples)

    def sync(self) -> Optional[str]:
        """Re-read the voiceprint. Returns a short sentence when something changed, otherwise None."""
        problem = ""
        try:
            cur = self.store.load()
        except Exception as exc:   # damaged database, locked file ...: fail closed
            cur, problem = None, f"voiceprint unreadable ({exc})"
        sig = ("error", problem) if problem else self._signature(cur)
        if sig == self._sig:
            return None
        self._sig = sig
        if cur is not None and cur.model_id != self.verifier.embedder.model_id:
            problem = (f"voiceprint was made with '{cur.model_id}' but the active model is "
                       f"'{self.verifier.embedder.model_id}'")
            cur = None
        self.verifier.voiceprint = cur
        if self.tracker is not None:
            self.tracker.reset()
        if problem:
            return problem + ": no voice is accepted until you enrol again"
        if cur is None:
            return "voiceprint deleted: no voice is accepted until you enrol again"
        return "voiceprint changed: the new voice is in use"
`);

// ---------------------------------------------------------------- test
write("pc/tests/test_voiceprint_watch.py", `import numpy as np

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
`);

// ---------------------------------------------------------------- listen loop
editPairs("pc/app/interpreter/__main__.py", "VoiceprintWatcher", [
  ["    from ..credentials import UnlockWatcher\n    from ..ptt import PttSignal, PushToTalk",
   "    from ..credentials import UnlockWatcher\n    from ..verification.watch import VoiceprintWatcher    # Part 19\n    from ..ptt import PttSignal, PushToTalk"],
  ["    verifier = tracker = None\n    if not a.no_verify:",
   "    verifier = tracker = vwatch = None\n    if not a.no_verify:"],
  ["        vp = VoiceAuthStore(vcfg.resolve(vcfg.voice_auth_db)).load()\n" +
   "        if vp is None:\n" +
   "            print(\"No voiceprint yet: run  python -m app.verification enroll  (or use --no-verify).\")\n" +
   "            return 1\n" +
   "        verifier = SpeakerVerifier(vcfg, EcapaEmbedder(vcfg), vp)\n" +
   "        verifier.embedder._ensure()\n" +
   "        tracker = AttemptTracker(vcfg.consecutive_failures_to_lock)\n",
   "        vstore = VoiceAuthStore(vcfg.resolve(vcfg.voice_auth_db))\n" +
   "        vp = vstore.load()\n" +
   "        if vp is None:       # Part 19: stay up, but accept no voice until one is enrolled (no restart needed)\n" +
   "            print(\"No voiceprint enrolled: Cole will not obey any voice until you enrol one (dashboard, or  python -m app.verification enroll).\")\n" +
   "        verifier = SpeakerVerifier(vcfg, EcapaEmbedder(vcfg), vp)\n" +
   "        verifier.embedder._ensure()\n" +
   "        tracker = AttemptTracker(vcfg.consecutive_failures_to_lock)\n" +
   "        vwatch = VoiceprintWatcher(vstore, verifier, tracker)     # Part 19: follows enrol / delete on the dashboard\n"],
  ["                o = vi.process(cmd)\n",
   "                note = vwatch.sync() if vwatch else None         # Part 19: voice deleted / enrolled since the last command?\n" +
   "                if note:\n" +
   "                    print(f\"\\n  [voice] {note}\")\n" +
   "                o = vi.process(cmd)\n"],
  ["            else:\n                ev.voice_check_skipped(rep)\n",
   "            else:\n" +
   "                if via_ptt and tracker is not None and tracker.locked:     # Part 19: the button must not walk around the lock\n" +
   "                    print(\"  LOCKED: hold-to-talk is off while locked. Unlock with the admin password or the owner's voice.\")\n" +
   "                    ev.idle(rep)\n" +
   "                    continue\n" +
   "                ev.voice_check_skipped(rep)\n"],
]);

// ---------------------------------------------------------------- docs
write("docs/PART19.md", `# Part 19 - the voice loop follows the voiceprint on disk

## The bug

\`python -m app.interpreter listen\` read the voiceprint once, when it started. Deleting your voice on the dashboard only
emptied \`voice_auth.db\`, so the running loop still held the old voiceprint in memory and kept recognising you until you
restarted it.

## What changed

- Before every voice check the loop re-reads \`voice_auth.db\` (\`app/verification/watch.py\`).
  - **Voice deleted** -> nobody is accepted. The reply is \`NOT_ENROLLED\`, no command runs, nothing is sent to the Pi.
  - **Voice enrolled / re-enrolled** -> used straight away. No restart.
  - Unreadable database or a voiceprint from another model -> treated as "not enrolled" (fail closed).
  - Any change clears the failed-attempt counter and any lock.
- \`listen\` no longer quits at start when nothing is enrolled. It stays up and refuses every voice until you enrol.
- Hold-to-talk skips the voice check, so it is refused while Cole is **locked** (otherwise the lock could be bypassed).

## Locking (unchanged, for reference)

\`verification.consecutive_failures_to_lock: 3\` in \`pc/config/system.yaml\`. Three clear-audio voices in a row that are not
the owner -> LOCKED. Unclear audio (too short, quiet, distorted) is a retry and never counts. While locked, the admin
password (dashboard or \`python -m app.credentials\`) unlocks, and so does the owner's voice being recognised.
With no voice enrolled, nobody is "the owner", so those attempts show as \`NOT_ENROLLED\` and do not count towards a lock.

## Check it

\`\`\`
cd pc
pytest -q tests/test_voiceprint_watch.py
python -m app.interpreter listen --dry-run
# say "Hey Cole, turn on LED 1" -> accepted
# dashboard -> Voice -> delete voice, then say it again -> NOT_ENROLLED: Your voice is not enrolled yet.
\`\`\`
`);
addAfterLine("docs/PROGRESS.md", "| 19 ", /^\| 18 .*$/m, () => ["| 19   | PC: voice loop follows the voiceprint on disk (delete = nobody accepted, no restart) | Applied (docs/PART19.md) |"]);

console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warned ? "\nSome edits were skipped: see the WARN lines above." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n  cd pc\n  pytest -q tests/test_voiceprint_watch.py tests/test_verification.py tests/test_interpreter.py\n" +
  "  python -m app.interpreter listen          (restart it once so it loads the new code)\n");
