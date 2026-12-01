#!/usr/bin/env node
/**
 * Hey Cole - Patch 15: faster replies.
 *  - fast path: an English command the small (base) model already understands as a clear ACTION skips the slow model
 *    (after the speaker check, as before). Anything else still goes to the full model, so Tagalog is unchanged.
 *  - end_silence_ms 900 -> 650: Cole decides you have finished speaking 0.25 s sooner (twice per "Hey Cole ... command")
 *  - listen prints a timing line, and warns when spoken replies are on the slow PowerShell fallback
 * Usage (from the repo root):  node patch_15_pc_faster_replies.mjs   [--dry-run]
 * Idempotent. Edits pc/app/asr, pc/app/wakeword, pc/app/interpreter and pc/config/system.yaml; adds a test and docs/PART15.md.
 */
import fs from "node:fs";
import path from "node:path";

const DRY = process.argv.includes("--dry-run");
const ROOT = process.cwd();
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


const FILES = {
 "pc/tests/test_fast_path.py": "\"\"\"Part 15: the fast path (small model's text is used when it is a clear action; the full model is the fallback).\"\"\"\nimport types\n\nfrom app.asr import Outcome, Transcriber, Transcript, VoiceInput\nfrom app.asr.config import ASRConfig\nfrom app.interpreter import InterpreterConfig, Kind\nfrom app.verification import AttemptTracker, Band\nfrom app.wakeword import PhraseGate, WakeWordConfig\nfrom tests.test_asr import CFG, NAMES, FakeBackend, FakeVerifier, audio, seg\nfrom tests.test_phrase_gate import ACFG, CMD_NAMES, FakeTranscriber\nfrom tests.test_phrase_13e import fake_pipe, utt\n\nICFG = InterpreterConfig()\n\n\ndef is_action(text):\n    from app.interpreter import interpret\n    return interpret(text, ICFG).kind is Kind.ACTION\n\n\ndef tr(text):\n    return Transcript(text, True, \"ok\", 2.0, 0.4)\n\n\ndef cmd(**kw):\n    base = dict(utterance=types.SimpleNamespace(audio=audio(), sample_rate=16000), followup=False)\n    base.update(kw)\n    return types.SimpleNamespace(**base)\n\n\ndef vi(full, fast_text=None):\n    fast = Transcriber(CFG, FakeBackend([seg(fast_text)] if fast_text else []))\n    v = VoiceInput(FakeVerifier([Band.ACCEPTED]), AttemptTracker(3), Transcriber(CFG, full), NAMES,\n                   fast_transcriber=fast, fast_accept=is_action)\n    return v, fast\n\n\ndef test_fast_text_that_is_a_clear_action_skips_the_full_model():\n    full = FakeBackend([seg(\"should not run\")])\n    v, _ = vi(full)\n    o = v.process(cmd(fast_transcript=tr(\"Hey, Cole. Turn off the red LED.\")))\n    assert o.kind is Outcome.COMMAND and o.text == \"Turn off the red LED.\" and full.calls == 0 and v.last_path == \"fast\"\n\n\ndef test_fast_text_that_is_not_an_action_falls_back_to_the_full_model():\n    full = FakeBackend([seg(\"Pailawin mo ang red LED.\")])\n    v, _ = vi(full)\n    o = v.process(cmd(fast_transcript=tr(\"Hey, Cole. Pie la when mo ang red LED.\")))\n    assert o.text == \"Pailawin mo ang red LED.\" and full.calls == 1 and v.last_path == \"full\"\n\n\ndef test_followup_audio_is_tried_with_the_fast_model_first():\n    full = FakeBackend([seg(\"should not run\")])\n    v, fast = vi(full, \"Turn on the green LED.\")\n    o = v.process(cmd(followup=True))\n    assert o.text == \"Turn on the green LED.\" and full.calls == 0 and fast.backend.calls == 1\n\n\ndef test_followup_that_the_fast_model_cannot_read_costs_one_extra_pass_then_uses_the_full_model():\n    full = FakeBackend([seg(\"Paandarin mo ang green LED.\")])\n    v, fast = vi(full, \"pa and are in mo\")\n    o = v.process(cmd(followup=True))\n    assert o.text == \"Paandarin mo ang green LED.\" and full.calls == 1 and fast.backend.calls == 1\n\n\ndef test_a_failed_speaker_check_never_reaches_either_model():\n    full = FakeBackend([seg(\"x\")])\n    fast = Transcriber(CFG, FakeBackend([seg(\"Turn on the red LED.\")]))\n    v = VoiceInput(FakeVerifier([Band.FAILED]), AttemptTracker(3), Transcriber(CFG, full), NAMES,\n                   fast_transcriber=fast, fast_accept=is_action)\n    o = v.process(cmd(fast_transcript=tr(\"Hey Cole turn on the red LED\")))\n    assert o.kind is Outcome.REJECTED and full.calls == 0 and fast.backend.calls == 0\n\n\ndef test_without_a_fast_model_nothing_changes():\n    full = FakeBackend([seg(\"Hey Cole, turn on the red light.\")])\n    v = VoiceInput(FakeVerifier([Band.ACCEPTED]), AttemptTracker(3), Transcriber(CFG, full), NAMES)\n    o = v.process(cmd())\n    assert o.text == \"turn on the red light.\" and full.calls == 1 and v.last_path == \"full\"\n\n\ndef test_gate_hands_over_the_small_models_text_without_calling_it_the_full_text():\n    g = PhraseGate(fake_pipe(500), FakeTranscriber(\"Hey, Cole. Turn off the red LED.\"), ACFG,\n                   WakeWordConfig(phrase_join_fragments=True), CMD_NAMES)\n    g.reuse_transcript = False\n    c = g._judge(utt(10, 60, 3.0))\n    assert c is not None and c.transcript is None and c.fast_transcript.text == \"Hey, Cole. Turn off the red LED.\"\n    g2 = PhraseGate(fake_pipe(500), FakeTranscriber(\"Hey, Cole. Turn off the red LED.\"), ACFG,\n                    WakeWordConfig(phrase_join_fragments=True), CMD_NAMES)\n    c2 = g2._judge(utt(10, 60, 3.0))\n    assert c2.transcript is not None and c2.fast_transcript is None\n\n\ndef test_config_has_the_switch_and_defaults_on():\n    assert ASRConfig().fast_command_path is True\n",
 "docs/PART15.md": "# Part 15 - faster replies\n\nWhere the time went (from a real session): about 0.9 s of silence before Cole decided you had stopped (twice per\n\"Hey Cole ... command\"), 0.5 s to find \"Hey Cole\", then 2.8 s for the big model to transcribe the command, then\nthe spoken reply.\n\nWhat changed\n- **Fast path.** After the speaker check, the small model's text (the one that finds \"Hey Cole\") is used when the\n  rules turn it into a clear ACTION, for example \"Turn off the red LED\". The big model is then skipped (about 2.8 s\n  saved). If the text is not a clear action (Tagalog, a misheard word, a question), the big model runs as before, so\n  Tagalog works exactly as in Part 13e/13f. For a command said after a separate \"Hey Cole\" the small model gets the\n  first try (0.5 s) and the big model runs only if it fails. The speaker check still runs first: audio from another\n  voice is never turned into text. Turn it off with `asr.fast_command_path: false`.\n- **Shorter end-of-speech wait.** `audio.segmenter.end_silence_ms` 900 -> 650. If Cole cuts you off in the middle of a\n  sentence, raise it again (750, 900).\n- **Timing line.** With `phrase_debug: true`, listen prints\n  `timing  listen+check+text 0.9 s (fast), act 0.0, speak 1.1 s`. `listen+check+text` is the speaker check plus\n  speech-to-text; the word in brackets says which way: fast, full or reused.\n- **Slow voice warning.** Without pywin32, spoken replies go through PowerShell, which adds 1-2 s to every reply. listen\n  now says so at start. Fix: `pip install pywin32`.\n\nTrade-off: the small model can mishear more often. A wrong word either gives no action (then the big model runs) or a\nvalid action on the allowlist. If you see wrong lights, set `asr.fast_command_path: false`.\n\nStill slow? Set `asr.cpu_threads` in system.yaml to the number of physical cores of your CPU (0 = library default).\n"
};

if (!fs.existsSync(p("pc/config/system.yaml"))) die("pc/config/system.yaml not found. Run from the repo root.");
console.log("Patch 15: faster replies" + (DRY ? "  [dry run]" : "") + "\n");
for (const [rel, content] of Object.entries(FILES)) write(rel, content);

editPairs("pc/app/wakeword/gate.py", "fast_transcript", [[
"    command_audio: object = None # Part 13e: joined \"Hey Cole ...\" + rest: only the REST is transcribed (audio of the rest)\n",
"    command_audio: object = None # Part 13e: joined \"Hey Cole ...\" + rest: only the REST is transcribed (audio of the rest)\n    fast_transcript: object = None  # Part 15: text from the small wake model; used after the speaker check when it is a clear action\n"]]);

editPairs("pc/app/wakeword/phrase_gate.py", "fast_transcript", [[
"                                    transcript=tr if self.reuse_transcript else None)",
"                                    transcript=tr if self.reuse_transcript else None,\n                                    fast_transcript=None if self.reuse_transcript else tr)"]]);

editPairs("pc/app/asr/config.py", "fast_command_path", [[
"    wake_initial_prompt: str = \"\"",
"    fast_command_path: bool = True        # Part 15: use the small model's text for a command when it is a clear action (skips the slow model)\n    wake_initial_prompt: str = \"\""]]);

editPairs("pc/app/asr/chain.py", "fast_accept", [
[
"                 trim: bool = True, trim_before_s: float = 0.30, trim_after_s: float = 0.10):\n        self.verifier = verifier\n",
"                 trim: bool = True, trim_before_s: float = 0.30, trim_after_s: float = 0.10,\n                 fast_transcriber=None, fast_accept=None):\n        self.verifier = verifier\n        self.fast_transcriber = fast_transcriber   # Part 15: small model tried first (after the speaker check)\n        self.fast_accept = fast_accept             # Part 15: fn(text) -> True when that text is a clear action\n        self.last_path = \"full\"                    # Part 15: \"fast\" | \"full\" | \"reused\" (for the timing line)\n"],
[
"        if tr is None:\n            tr = self.transcriber.transcribe(audio, utt.sample_rate)\n        if not tr.ok:",
"        self.last_path = \"reused\" if tr is not None else \"full\"\n        if tr is None:\n            tr = self._fast(cmd, audio, utt.sample_rate)\n            if tr is not None:\n                self.last_path = \"fast\"\n        if tr is None:\n            tr = self.transcriber.transcribe(audio, utt.sample_rate)\n        if not tr.ok:"],
[
"        return out(Outcome.COMMAND, \"\", text=text, tr=tr)",
"        return out(Outcome.COMMAND, \"\", text=text, tr=tr)\n\n    def _fast(self, cmd, audio, sample_rate):\n        \"\"\"Part 15: the small model's transcript, but only when it is a clear action; otherwise None (use the full model).\n        Runs after the speaker check, so audio from another voice is never transcribed.\"\"\"\n        if self.fast_transcriber is None or self.fast_accept is None:\n            return None\n        ft = getattr(cmd, \"fast_transcript\", None)\n        if ft is None:\n            ft = self.fast_transcriber.transcribe(audio, sample_rate)\n        if not getattr(ft, \"ok\", False):\n            return None\n        text = ft.text if getattr(cmd, \"followup\", False) else strip_wake_phrase(ft.text, self.wake_names)\n        try:\n            return ft if text and self.fast_accept(text) else None\n        except Exception:\n            return None"]]);

editPairs("pc/app/interpreter/__main__.py", "fast_accept", [
["import asyncio\nimport sys\n", "import asyncio\nimport sys\nimport time\n"],
[
"    vi = (VoiceInput(verifier, tracker, transcriber, scfg.wake_phrase_names, trim=scfg.wake_trim,\n                     trim_before_s=scfg.wake_trim_before_s, trim_after_s=scfg.wake_trim_after_s)\n          if verifier else None)\n",
"    fast_tr = None                  # Part 15: the small model also gets the first try at a command\n    if scfg.fast_command_path and scfg.wake_model_size and scfg.wake_model_size != scfg.model_size:\n        if wake_tr is not transcriber:\n            fast_tr = wake_tr\n        else:\n            fast_tr = Transcriber(scfg.wake_config())\n            print(f\"Loading fast model ({scfg.wake_model_size}) ...\")\n            print(f\"  ready in {fast_tr.warmup():.1f} s\")\n    vi = (VoiceInput(verifier, tracker, transcriber, scfg.wake_phrase_names, trim=scfg.wake_trim,\n                     trim_before_s=scfg.wake_trim_before_s, trim_after_s=scfg.wake_trim_after_s,\n                     fast_transcriber=fast_tr,\n                     fast_accept=lambda t: understand(t, cfg, store).kind is Kind.ACTION)\n          if verifier else None)\n"],
[
"    speaker = Speaker(tcfg, pipeline=pipe)\n",
"    speaker = Speaker(tcfg, pipeline=pipe)\n    if tcfg.enabled and sys.platform.startswith(\"win\") and speaker._init_backend() == \"powershell\":\n        print(\"  Note: spoken replies are slow (the PowerShell fallback adds 1-2 s to each). Fix: pip install pywin32\")\n"],
[
"            if vi:\n                o = vi.process(cmd)\n",
"            t_cmd = time.perf_counter()\n            t_proc = 0.0\n            if vi:\n                o = vi.process(cmd)\n                t_proc = time.perf_counter() - t_cmd\n"],
["            result = understand(text, cfg, store)\n", "            t_act0 = time.perf_counter()\n            result = understand(text, cfg, store)\n"],
["            ev.result(rep, result, reply, client is None)\n", "            t_act = time.perf_counter() - t_act0\n            ev.result(rep, result, reply, client is None)\n"],
[
"            speaker.say(reply)\n            ev.idle(rep)\n",
"            t_say = time.perf_counter()\n            speaker.say(reply)\n            if wcfg.phrase_debug:\n                path = getattr(vi, \"last_path\", \"-\") if vi else \"no voice check\"\n                print(f\"  timing  listen+check+text {t_proc:.1f} s ({path}), act {t_act:.1f} s, speak {time.perf_counter() - t_say:.1f} s\")\n            ev.idle(rep)\n"]]);

editRegex("pc/config/system.yaml", "Part 15", [
 [/^(\s*)wake_model_size:[^\n]*/m, (m) => m[0] + "\n" + m[1] + "fast_command_path: true     # Part 15: a clear English action heard by the small model skips the slow model (false = always use model_size)"],
 [/^(\s*)end_silence_ms:[^\n]*/m, (m) => m[1] + "end_silence_ms: 650       # Part 15: 900 -> 650 (reply sooner); raise if sentences get cut off"],
]);
addAfterLine("docs/PROGRESS.md", "| 15 ", /^\| 14d .*$/m, () => ["| 15   | PC: faster replies (fast path, shorter silence, timing line) | Applied (docs/PART15.md) |"]);
console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warned ? "\nSome edits were skipped: see the WARN lines above." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n  cd pc\n  pytest -q\n  python -m app.interpreter listen --dry-run\n");
