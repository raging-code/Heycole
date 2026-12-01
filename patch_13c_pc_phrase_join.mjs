#!/usr/bin/env node
/**
 * Hey Cole - Patch 13c: fix "RETRY: That was too short to recognise your voice" in phrase mode
 *
 * A "Hey Cole ..." fragment cut off by a pause used to be judged alone (too short for the speaker check) and the
 * rest of the sentence was lost. Now a short fragment is joined with the next utterance. Also prints what was heard.
 *
 * Usage (from the repo root, the folder containing pi/, pc/ and docs/):
 *     node patch_13c_pc_phrase_join.mjs            apply
 *     node patch_13c_pc_phrase_join.mjs --dry-run  preview
 *
 * Idempotent. Requires patch 13a. Replaces pc/app/wakeword/phrase_gate.py, adds pc/tests/test_phrase_join.py and
 * docs/PART13C.md, edits pc/app/wakeword/config.py, pc/app/interpreter/__main__.py, pc/config/system.yaml,
 * docs/PROGRESS.md. Read docs/PART13C.md.
 */
import fs from "node:fs";
import path from "node:path";

const DRY = process.argv.includes("--dry-run");
const ROOT = process.cwd();
const FILES = {
 "pc/app/wakeword/phrase_gate.py": "\"\"\"Wake by phrase: \"Hey Cole\" recognised from the transcript, no trained model needed (Part 13a).\n\nopenWakeWord can only hear the phrase it was trained on. Until a hey_cole.onnx exists, this gate listens\nthe other way round: every utterance the microphone pipeline cuts out is transcribed (speech-to-text),\nand only an utterance that STARTS with the wake phrase (\"hey cole\", \"ok cole\", \"cole, ...\") is passed on.\n\n    \"Hey Cole, turn on the red light\"   one breath  -> delivered at once\n    \"Hey Cole\" ... pause ... \"turn on\"  armed for listen_window_seconds, the next utterance is delivered\n\nIt hands the rest of the voice loop the same CommandUtterance the model-based WakeGate does.\n\nPRIVACY: unlike the model gate, this one turns EVERY detected utterance (anyone's voice, before the speaker\ncheck) into text. That text lives in memory only for the phrase check: it is never saved, never sent to the\ndashboard and never printed unless you set wakeword.phrase_debug. Utterances that do not start with the phrase\nare dropped. Once hey_cole.onnx exists, mode \"auto\" switches back to the model gate (no transcription).\n\"\"\"\nfrom __future__ import annotations\n\nimport logging\nimport re\nimport threading\nimport time\nfrom typing import Callable, Iterable, Optional\n\nimport numpy as np\n\nfrom ..audio.segmenter import Utterance\nfrom .detector import WakeEvent\nfrom .gate import CommandUtterance\n\nlog = logging.getLogger(\"heycole.wakeword\")\n\n\ndef match_wake_phrase(text: str, names: Iterable[str]) -> Optional[str]:\n    \"\"\"If `text` starts with the wake phrase, return what follows it (\"\" if nothing). Otherwise None.\"\"\"\n    from ..asr.wake_phrase import strip_wake_phrase      # imported here so `import app.wakeword` stays light\n    clean = (text or \"\").strip()\n    if not clean:\n        return None\n    rest = strip_wake_phrase(clean, names)\n    return rest if rest != clean else None\n\n\ndef join_utterances(first: Utterance, second: Utterance, gap_s: float = 0.2) -> Utterance:\n    \"\"\"Two pieces of one sentence (\"Hey Cole ...\" and \"... turn on the red light\") as one utterance (Part 13c).\"\"\"\n    gap = np.zeros(int(gap_s * first.sample_rate), dtype=np.int16)\n    audio = np.concatenate([np.asarray(first.audio, dtype=np.int16), gap, np.asarray(second.audio, dtype=np.int16)])\n    return Utterance(audio=audio, sample_rate=first.sample_rate, started_at=first.started_at,\n                     duration_s=len(audio) / first.sample_rate, reason=second.reason,\n                     speech_ms=first.speech_ms + second.speech_ms,\n                     start_frame=first.start_frame, end_frame=second.end_frame)\n\n\nclass PhraseGate:\n    def __init__(self, pipeline, transcriber, audio_cfg, cfg, names: Iterable[str],\n                 on_wake: Optional[Callable[[WakeEvent], None]] = None,\n                 on_state: Optional[Callable[[str], None]] = None,\n                 on_ignored: Optional[Callable[[str], None]] = None,\n                 on_heard: Optional[Callable[[str, float], None]] = None):\n        self._pipe = pipeline\n        self._tr = transcriber\n        self._cfg = cfg\n        self._names = list(names)\n        self._frame_s = audio_cfg.frame_ms / 1000\n        self._lock = threading.Lock()\n        self._armed_until = -1\n        self._armed_wake: Optional[WakeEvent] = None\n        self._armed_utt: Optional[Utterance] = None      # the wake fragment, kept when phrase_join_fragments is on\n        self.on_heard = on_heard          # called with (text, seconds) for EVERY transcribed utterance (debug only)\n        self.on_wake = on_wake\n        self.on_state = on_state          # \"idle\" | \"awaiting_command\"\n        self.on_ignored = on_ignored      # called with the text of an utterance that was not for Cole (debug only)\n        self.ignored_utterances = 0\n        pipeline.add_reset_hook(self.reset)\n\n    def reset(self) -> None:\n        with self._lock:\n            self._set_armed(None)\n\n    def _set_armed(self, until_frame: Optional[int], wake: Optional[WakeEvent] = None,\n                   utt: Optional[Utterance] = None) -> None:\n        was = self._armed_until >= 0\n        self._armed_until = -1 if until_frame is None else until_frame\n        self._armed_wake = wake if until_frame is not None else None\n        self._armed_utt = utt if until_frame is not None else None\n        if (until_frame is not None) != was and self.on_state:\n            self.on_state(\"awaiting_command\" if until_frame is not None else \"idle\")\n\n    def _expire(self) -> None:\n        now = self._pipe.segmenter.frames_seen\n        with self._lock:\n            if self._armed_until >= 0 and now > self._armed_until:\n                self._set_armed(None)\n\n    def _ignore(self, text: str = \"\") -> None:\n        self.ignored_utterances += 1\n        if self.on_ignored and text:\n            try:\n                self.on_ignored(text)\n            except Exception:\n                pass\n\n    def _judge(self, utt) -> Optional[CommandUtterance]:\n        with self._lock:\n            if self._armed_until >= 0 and utt.start_frame <= self._armed_until:\n                wake, first = self._armed_wake, self._armed_utt\n                self._set_armed(None)\n                if self._cfg.phrase_join_fragments and first is not None:\n                    # Part 13c: hand on \"Hey Cole ...\" + the rest as ONE utterance. The speaker check gets all of it\n                    # (a short command alone is \"too short to recognise your voice\") and the voice chain removes the\n                    # wake phrase from the text, exactly as for a sentence said in one breath.\n                    return CommandUtterance(join_utterances(first, utt), wake, followup=False,\n                                            seconds_after_wake=utt.duration_s)\n                return CommandUtterance(utt, wake, followup=True, seconds_after_wake=0.0)\n        if utt.duration_s > self._cfg.phrase_max_utterance_seconds:\n            self._ignore()                       # a wake phrase plus a command is short: skip long speech unread\n            return None\n        tr = self._tr.transcribe(utt.audio, utt.sample_rate)      # slow part: outside the lock\n        rest = match_wake_phrase(tr.text, self._names) if tr.ok else None\n        if self.on_heard:\n            try:\n                self.on_heard(tr.text if tr.ok else \"\", utt.duration_s)\n            except Exception:\n                pass\n        if rest is None:\n            self._ignore(tr.text if tr.ok else \"\")\n            return None\n        wake = WakeEvent(score=1.0, frame=utt.start_frame, model=f\"phrase:{self._cfg.phrase}\")\n        log.info(\"Wake phrase heard\")\n        if self.on_wake:\n            self.on_wake(wake)\n        has_words = bool(re.search(r\"\\w\", rest))\n        too_short = (self._cfg.phrase_join_fragments and has_words\n                     and utt.duration_s < self._cfg.phrase_min_command_seconds)\n        if has_words and not too_short:\n            # wake_offset_s stays 0: there is no timing to cut the audio at, so the voice chain transcribes\n            # the whole utterance and removes the wake phrase from the TEXT (asr.wake_phrase_names).\n            return CommandUtterance(utt, wake, followup=False, seconds_after_wake=utt.duration_s)\n        until = utt.end_frame + int(self._cfg.listen_window_seconds / self._frame_s)\n        with self._lock:\n            self._set_armed(until, wake, utt if self._cfg.phrase_join_fragments else None)\n        return None\n\n    def get_command(self, timeout: Optional[float] = None) -> Optional[CommandUtterance]:\n        deadline = None if timeout is None else time.monotonic() + timeout\n        while True:\n            self._expire()\n            remaining = 0.25 if deadline is None else min(0.25, deadline - time.monotonic())\n            if remaining <= 0:\n                return None\n            utt = self._pipe.get_utterance(timeout=remaining)\n            if utt is None:\n                continue\n            cmd = self._judge(utt)\n            if cmd:\n                return cmd\n",
 "pc/tests/test_phrase_join.py": "\"\"\"Part 13c: a short \"Hey Cole ...\" fragment is joined with the next utterance instead of being judged alone.\"\"\"\nimport pytest\n\nfrom app.wakeword import WakeWordConfig, load_wakeword_config\nfrom app.wakeword.config import WakeConfigError\nfrom tests.test_phrase_gate import FakeTranscriber, Rig\nfrom tests.test_wakeword import silence, speech\n\nJOIN = dict(phrase_join_fragments=True, phrase_min_command_seconds=1.0)\n\n\ndef test_short_fragment_with_words_waits_for_the_rest_and_is_joined():\n    t = FakeTranscriber(\"Hey Cole, pailawin mo nga\")            # ~0.8 s: said \"Hey Cole, <start of command>\" and paused\n    r = Rig(t, **JOIN)\n    r.push(silence(5) + speech(14) + silence(60))\n    assert r.gate.get_command(timeout=1.0) is None                # not delivered alone (it would be \"too short\")\n    assert r.states == [\"awaiting_command\"] and len(r.wakes) == 1\n    r.push(silence(5) + speech(30) + silence(60))\n    c = r.gate.get_command(timeout=3)\n    r.stop()\n    assert c is not None and c.followup is False and c.wake_offset_s == 0.0\n    assert c.utterance.duration_s > 1.9                           # both pieces and the gap: long enough for the speaker check\n    assert r.states == [\"awaiting_command\", \"idle\"] and t.calls == 1      # the rest is transcribed by the voice chain\n\n\ndef test_wake_alone_then_command_is_joined():\n    r = Rig(FakeTranscriber(\"Hey Cole.\"), **JOIN)\n    r.push(silence(5) + speech(14) + silence(60))\n    assert r.gate.get_command(timeout=1.0) is None\n    r.push(silence(5) + speech(14) + silence(60))                 # a short command: ~0.8 s on its own\n    c = r.gate.get_command(timeout=3)\n    r.stop()\n    assert c is not None and c.followup is False and c.utterance.duration_s > 1.6\n\n\ndef test_a_long_sentence_in_one_breath_is_delivered_at_once():\n    r = Rig(FakeTranscriber(\"Hey Cole, pailawin mo yung red LED.\"), **JOIN)\n    r.push(silence(5) + speech(40) + silence(60))\n    c = r.gate.get_command(timeout=3)\n    r.stop()\n    assert c is not None and c.followup is False and r.states == []\n\n\ndef test_join_is_off_by_default_and_then_nothing_changes():\n    assert WakeWordConfig().phrase_join_fragments is False and WakeWordConfig().phrase_min_command_seconds == 0.0\n    r = Rig(FakeTranscriber(\"Hey Cole.\"))\n    r.push(silence(5) + speech(14) + silence(60))\n    assert r.gate.get_command(timeout=1.0) is None\n    r.push(silence(5) + speech(30) + silence(60))\n    c = r.gate.get_command(timeout=3)\n    r.stop()\n    assert c is not None and c.followup is True\n\n\ndef test_fragment_is_forgotten_when_the_window_expires():\n    r = Rig(FakeTranscriber(\"Hey Cole, pailawin\", \"hello\"), listen_window_seconds=1.0, **JOIN)\n    r.push(silence(5) + speech(14) + silence(60))\n    assert r.gate.get_command(timeout=1.0) is None\n    r.push(silence(80))\n    assert r.gate.get_command(timeout=1.0) is None and r.states[-1] == \"idle\"\n    r.push(speech(30) + silence(60))                              # too late: must start with the phrase again\n    assert r.gate.get_command(timeout=1.0) is None\n    r.stop()\n\n\ndef test_on_heard_reports_every_transcript_and_a_failure_cannot_break_the_gate():\n    r = Rig(FakeTranscriber(\"hello there\", \"Hey Cole, lights off please\"), **JOIN)\n    heard = []\n    r.gate.on_heard = lambda text, secs: heard.append((text, round(secs, 1)))\n    r.push(silence(5) + speech(30) + silence(60))\n    assert r.gate.get_command(timeout=1.0) is None\n    r.gate.on_heard = lambda text, secs: 1 / 0\n    r.push(silence(5) + speech(40) + silence(60))\n    c = r.gate.get_command(timeout=3)\n    r.stop()\n    assert heard[0][0] == \"hello there\" and c is not None\n\n\ndef test_config_validation(tmp_path):\n    p = tmp_path / \"s.yaml\"\n    p.write_text(\"wakeword:\\n  phrase_min_command_seconds: -1\\n\")\n    with pytest.raises(WakeConfigError):\n        load_wakeword_config(p)\n    p.write_text(\"wakeword:\\n  phrase_join_fragments: true\\n  phrase_min_command_seconds: 1.0\\n\")\n    c = load_wakeword_config(p)\n    assert c.phrase_join_fragments is True and c.phrase_min_command_seconds == 1.0\n",
 "docs/PART13C.md": "# Part 13c - \"RETRY: too short\" in phrase mode\n\nApplied by `patch_13c_pc_phrase_join.mjs`.\n\n## The problem\nIn phrase mode every utterance (a stretch of speech closed by a pause) is judged on its own. If it starts with\n\"Hey Cole\", whatever text follows counts as the whole command, and the speaker check then needs at least\n`verification.min_audio_seconds` (1.0 s) of audio. When the utterance was only a short fragment, for example\n\"Hey Cole, pailawin mo nga\" said before a pause, or \"Hey Cole\" that Whisper turned into extra words, the speaker check\nanswered `RETRY: too short`, and the rest of the sentence was thrown away. That is why the RETRY appeared before\nyou had finished the command.\n\n## What changed\n- `wakeword.phrase_min_command_seconds: 1.0` - a \"Hey Cole ...\" utterance shorter than this is not treated as a\n  complete command. Keep it equal to `verification.min_audio_seconds`.\n- `wakeword.phrase_join_fragments: true` - such a fragment (and \"Hey Cole\" on its own) is kept for\n  `listen_window_seconds`, and the next utterance is joined onto it. The speaker check and Whisper get the whole\n  sentence; the wake phrase is removed from the text as for a sentence said in one breath.\n- `wakeword.phrase_debug: true` is switched on: every transcript is printed as `(heard 0.8 s) \"...\"`, so you can see\n  what Whisper wrote and how long each piece was. Turn it off again when things work (it prints what was said).\n- A RETRY now shows how much audio there was: `RETRY: ... [0.7 s of audio]`.\n\nBoth new settings default to off in the code, so nothing changes unless `system.yaml` turns them on (this patch does).\n\n## Try it\n```powershell\nnode .\\patch_13c_pc_phrase_join.mjs\ncd pc\npytest -q\npython -m app.interpreter listen --dry-run\n```\nSay \"Hey Cole, pailawin mo nga yung red LED\" with the pauses you normally make, then \"Hey Cole\", a pause, and a\nshort command. If it still fails, copy the `(heard ... s) \"...\"` and `RETRY ... [... s of audio]` lines.\n\n## Limits\n- A real command that is really short (\"Hey Cole, off\") is also held back until you say more; it is not run on its own.\n- Joining makes the speaker check and Whisper process a little more audio.\n- Not tried with your voice. Tested with scripted transcripts and synthetic audio only.\n"
};

const p = (...a) => path.join(ROOT, ...a);
const log = (tag, msg) => console.log("  " + tag.padEnd(9) + " " + msg);
function die(msg) { console.error("\nERROR: " + msg); process.exit(1); }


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
    if (!next.includes(a)) { warned = true; return log("WARN", rel + ": expected text not found, nothing changed in this file (see docs/PART13A.md)"); }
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
  if (!re.test(cur)) { warned = true; return log("WARN", rel + ": anchor line not found, nothing changed (see docs/PART13A.md)"); }
  const eol = eolOf(cur);
  log("update", rel);
  if (!DRY) fs.writeFileSync(file, cur.replace(re, (line, i) => [line, ...makeLines(i)].join(eol)));
}


// Regex edits to an existing file (LF or CRLF). All patterns must match, otherwise nothing is changed in the file.
function editRegex(rel, marker, pairs) {
  const file = p(rel);
  if (!fs.existsSync(file)) { warned = true; return log("skip", rel + " (missing)"); }
  const cur = readText(file);
  if (cur.includes(marker)) return log("same", rel + " (already patched)");
  const eol = eolOf(cur);
  let next = cur;
  for (const [re, to] of pairs) {
    if (!re.test(next)) { warned = true; return log("WARN", rel + ": expected line " + re + " not found, nothing changed in this file (see docs/PART13B.md)"); }
    next = next.replace(re, (...m) => to(m).split("\n").join(eol));
  }
  log("update", rel);
  if (!DRY) fs.writeFileSync(file, next);
}

for (const need of ["pc/app/wakeword/phrase_gate.py", "pc/app/wakeword/config.py", "pc/app/interpreter/__main__.py", "pc/config/system.yaml"]) {
  if (!fs.existsSync(p(need))) die("\"" + need + "\" not found. Run from the repo root, with patch 13a applied.");
}

console.log("Patch 13c: join short wake fragments" + (DRY ? "  [dry run]" : "") + "\n");
for (const [rel, content] of Object.entries(FILES)) write(rel, content);

editPairs("pc/app/wakeword/config.py", "phrase_join_fragments", [
  ["    phrase_debug: bool = False              # phrase mode: print what was heard when it was NOT the wake phrase\n",
   "    phrase_debug: bool = False              # phrase mode: print what was heard when it was NOT the wake phrase\n" +
   "    phrase_min_command_seconds: float = 0.0     # phrase mode: a \"Hey Cole ...\" utterance shorter than this is not a complete command (Part 13c)\n" +
   "    phrase_join_fragments: bool = False         # phrase mode: join \"Hey Cole ...\" with the next utterance (Part 13c)\n"],
  ["        raise WakeConfigError(\"wakeword.phrase_max_utterance_seconds must be positive\")\n",
   "        raise WakeConfigError(\"wakeword.phrase_max_utterance_seconds must be positive\")\n" +
   "    if cfg.phrase_min_command_seconds < 0:\n" +
   "        raise WakeConfigError(\"wakeword.phrase_min_command_seconds must not be negative\")\n"],
]);

editPairs("pc/app/interpreter/__main__.py", "on_heard", [
  ["                          on_ignored=((lambda t: print(f'  (not the wake phrase) \"{t}\"')) if wcfg.phrase_debug else None))",
   "                          on_heard=((lambda t, d: print(f'  (heard {d:.1f} s) \"{t}\"')) if wcfg.phrase_debug else None))"],
  ["                    print(f\"  {o.kind.value.upper()}: {o.hint}\")",
   "                    q = o.verification.quality\n" +
   "                    extra = f\" [{q.duration_s:.1f} s of audio]\" if o.kind is Outcome.RETRY and q else \"\"\n" +
   "                    print(f\"  {o.kind.value.upper()}: {o.hint}{extra}\")"],
]);

editRegex("pc/config/system.yaml", "phrase_join_fragments", [
  [/^([ \t]*)phrase_debug:[ \t]*(?:true|false)\b.*$/m, (m) =>
    m[1] + "phrase_debug: true                # Part 13c: print every transcript as (heard N s) \"...\". Set false when it works (it prints what was said)\n" +
    m[1] + "phrase_min_command_seconds: 1.0    # Part 13c: a \"Hey Cole ...\" utterance shorter than this is not a complete command; keep = verification.min_audio_seconds\n" +
    m[1] + "phrase_join_fragments: true        # Part 13c: join \"Hey Cole ...\" with the next utterance instead of failing with RETRY"],
]);

addAfterLine("docs/PROGRESS.md", "13c", /^\| 13b .*$/m, () => [
  "| 13c  | PC: join short \"Hey Cole ...\" fragments (fixes RETRY too short) | Applied (docs/PART13C.md) |",
]);

console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warned ? "\nSome edits were skipped: see the WARN lines above." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n" +
  "  cd pc\n" +
  "  pytest -q\n" +
  "  python -m app.interpreter listen --dry-run\n" +
  "Say the command with your normal pauses. It prints (heard N s) \"...\" for every piece; paste those lines if it still fails.\n" +
  "Read docs/PART13C.md.\n");
