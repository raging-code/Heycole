#!/usr/bin/env node
/**
 * Hey Cole - Patch 14: a smaller, faster speech model that only listens for "Hey Cole".
 *
 * `listen` transcribed every utterance with the big model (~2.8 s each). Now asr.wake_model_size (base) does the wake
 * check and the big model only reads commands, so commands keep their Tagalog accuracy.
 *
 * Usage (from the repo root):  node patch_14_pc_fast_wake_model.mjs   [--dry-run]
 * Then:  cd pc ; python -m app.asr download   (fetches the small extra model, about 150 MB)
 * Idempotent. Requires patches 13a-13f. Edits 5 files under pc/, adds a test and docs/PART14.md.
 */
import fs from "node:fs";
import path from "node:path";

const DRY = process.argv.includes("--dry-run");
const ROOT = process.cwd();
const FILES = {
 "pc/tests/test_wake_model.py": "\"\"\"Part 14: a smaller model that only listens for \"Hey Cole\"; commands still use the full model.\"\"\"\nimport types\n\nimport numpy as np\nimport pytest\n\nfrom app.asr import ASRConfig, ASRConfigError, Outcome, Transcriber, VoiceInput, load_asr_config\nfrom app.verification import AttemptTracker, Band\nfrom app.wakeword import PhraseGate, WakeWordConfig\nfrom app.audio.segmenter import Utterance\nfrom tests.test_asr import CFG, NAMES, FakeBackend, FakeVerifier, audio, seg\nfrom tests.test_phrase_gate import ACFG, CMD_NAMES, FakeTranscriber\nfrom tests.test_phrase_13e import fake_pipe, utt\n\n\ndef test_default_is_unchanged_and_yaml_is_read(tmp_path):\n    assert ASRConfig().wake_model_size == \"\"\n    p = tmp_path / \"s.yaml\"\n    p.write_text(\"asr:\\n  model_size: small\\n  language: null\\n  wake_model_size: base\\n\")\n    c = load_asr_config(p)\n    w = c.wake_config()\n    assert (c.model_size, w.model_size, w.initial_prompt) == (\"small\", \"base\", \"\")\n    assert w.language is None and w.beam_size == c.beam_size and w.model_path().name == \"faster-whisper-base\"\n\n\ndef test_english_only_wake_model_needs_english(tmp_path):\n    p = tmp_path / \"s.yaml\"\n    p.write_text(\"asr:\\n  model_size: small\\n  language: null\\n  wake_model_size: base.en\\n\")\n    with pytest.raises(ASRConfigError):\n        load_asr_config(p)\n\n\ndef test_repo_system_yaml_loads():\n    assert load_asr_config().wake_config().model_size == load_asr_config().wake_model_size\n\n\ndef gate_for(reuse):\n    g = PhraseGate(fake_pipe(0), FakeTranscriber(\"Hey Cole, pailawin mo ang red LED.\"), ACFG, WakeWordConfig(), CMD_NAMES)\n    g.reuse_transcript = reuse\n    return g\n\n\ndef test_gate_hands_on_its_text_only_when_it_is_the_same_model():\n    assert gate_for(True)._judge(utt(0, 40, 2.0)).transcript is not None\n    assert gate_for(False)._judge(utt(0, 40, 2.0)).transcript is None      # the full model reads the command instead\n\n\ndef test_command_is_then_transcribed_by_the_full_model():\n    b = FakeBackend([seg(\"Hey Cole, pailawin mo ang red LED.\")])\n    vi = VoiceInput(FakeVerifier([Band.ACCEPTED]), AttemptTracker(3), Transcriber(CFG, b), NAMES)\n    c = gate_for(False)._judge(utt(0, 40, 2.0))\n    o = vi.process(types.SimpleNamespace(utterance=c.utterance, followup=c.followup, transcript=c.transcript,\n                                         command_audio=c.command_audio))\n    assert o.kind is Outcome.COMMAND and o.text == \"pailawin mo ang red LED.\" and b.calls == 1\n",
 "docs/PART14.md": "# Part 14 - a fast model for \"Hey Cole\"\n\nApplied by `patch_14_pc_fast_wake_model.mjs`.\n\nEvery utterance used to be transcribed by the `small` model just to find out whether it starts with \"Hey Cole\". `small`\nalways processes a fixed 30 s window, so even a 1 s clip took about 2.8 s. Now a smaller model, `asr.wake_model_size: base`,\ndoes that check, and `small` only reads the command.\n\n- \"Hey Cole\" ... pause ... command: the small model reads only the command (once).\n- One breath (\"Hey Cole, pailawin mo ...\"): `base` finds the wake phrase, then `small` reads the sentence. The `base`\n  text is NOT used for the command, so Tagalog accuracy stays the same as before.\n- Nothing else changes: speaker check, interpreter and allowlist are the same.\n\nSetup (once, needs internet, about 150 MB):\n\n    cd pc\n    python -m app.asr download        # also fetches the wake model\n    python -m app.asr status          # shows both models\n\nIf \"Hey Cole\" is missed too often, `base` is hearing it badly: set `wake_model_size: small` (the old behaviour, slower)\nor `tiny` (faster, less accurate). `wake_model_size: \"\"` also restores the old behaviour. Compare the\n`(heard ..., transcribed in ... s)` lines. A command is always read by `model_size`, so the wake model does not affect\nwhat the interpreter understands.\n"
};
const PAIRS = {
 "pc/app/asr/config.py": [
  [
   "\nimport os\nfrom dataclasses import dataclass, field, fields\nfrom pathlib import Path\n",
   "\nimport os\nimport dataclasses\nfrom dataclasses import dataclass, field, fields\nfrom pathlib import Path\n"
  ],
  [
   "    wake_trim_after_s: float = 0.10       # ...and this far after it\n    model_dir: str = \"./data/models/asr/\"\n    # Legacy keys from the Part 1 skeleton (Qwen3-ASR / whisper.cpp). Accepted, ignored.\n    primary_model: Optional[str] = None\n    fallback_model: Optional[str] = None\n\n    def model_path(self) -> Path:\n",
   "    wake_trim_after_s: float = 0.10       # ...and this far after it\n    model_dir: str = \"./data/models/asr/\"\n    # Part 14: a smaller, faster model that only listens for the wake phrase (\"\" = use model_size for everything).\n    # Commands are still transcribed with model_size, so Tagalog accuracy is unchanged.\n    wake_model_size: str = \"\"\n    wake_initial_prompt: str = \"\"         # \"\" = none (a prompt can make Whisper echo it on very short clips)\n    # Legacy keys from the Part 1 skeleton (Qwen3-ASR / whisper.cpp). Accepted, ignored.\n    primary_model: Optional[str] = None\n    fallback_model: Optional[str] = None\n\n    def wake_config(self) -> \"ASRConfig\":\n        \"\"\"The settings for the wake-phrase listener: same as this one, but the smaller model.\"\"\"\n        return dataclasses.replace(self, model_size=self.wake_model_size, initial_prompt=self.wake_initial_prompt)\n\n    def model_path(self) -> Path:\n"
  ],
  [
   "    if cfg.model_size.endswith(\".en\") and cfg.language not in (\"en\", None):\n        raise ASRConfigError(f\"asr.model_size '{cfg.model_size}' is English-only; set language: en or use a multilingual model\")\n    if cfg.beam_size < 1:\n        raise ASRConfigError(\"asr.beam_size must be at least 1\")\n",
   "    if cfg.model_size.endswith(\".en\") and cfg.language not in (\"en\", None):\n        raise ASRConfigError(f\"asr.model_size '{cfg.model_size}' is English-only; set language: en or use a multilingual model\")\n    if cfg.wake_model_size and cfg.wake_model_size.endswith(\".en\") and cfg.language not in (\"en\",):\n        raise ASRConfigError(f\"asr.wake_model_size '{cfg.wake_model_size}' is English-only; set language: en or use a multilingual model\")\n    if cfg.beam_size < 1:\n        raise ASRConfigError(\"asr.beam_size must be at least 1\")\n"
  ]
 ],
 "pc/app/asr/__main__.py": [
  [
   "    print(f\"Downloading faster-whisper '{cfg.model_size}' into {cfg.model_path()} ...\")\n    FasterWhisperBackend(cfg).download()\n    print(\"Done.\")\n    return 0\n",
   "    print(f\"Downloading faster-whisper '{cfg.model_size}' into {cfg.model_path()} ...\")\n    FasterWhisperBackend(cfg).download()\n    if cfg.wake_model_size and cfg.wake_model_size != cfg.model_size:      # Part 14: the small wake-phrase model\n        wcfg = cfg.wake_config()\n        print(f\"Downloading faster-whisper '{wcfg.model_size}' (wake phrase) into {wcfg.model_path()} ...\")\n        FasterWhisperBackend(wcfg).download()\n    print(\"Done.\")\n    return 0\n"
  ],
  [
   "    print(f\"Model    : faster-whisper {cfg.model_size}  ({cfg.device}, {cfg.compute_type}, beam {cfg.beam_size})  ->  \"\n          + (\"present\" if ok else \"NOT downloaded (run: python -m app.asr download)\"))\n    print(f\"Language : {cfg.language or 'auto-detect'}\")\n    return 0\n",
   "    print(f\"Model    : faster-whisper {cfg.model_size}  ({cfg.device}, {cfg.compute_type}, beam {cfg.beam_size})  ->  \"\n          + (\"present\" if ok else \"NOT downloaded (run: python -m app.asr download)\"))\n    if cfg.wake_model_size and cfg.wake_model_size != cfg.model_size:      # Part 14\n        wok = model_present(cfg.wake_config().model_path())\n        print(f\"Wake     : faster-whisper {cfg.wake_model_size}  ->  \" + (\"present\" if wok else \"NOT downloaded (run: python -m app.asr download)\"))\n    print(f\"Language : {cfg.language or 'auto-detect'}\")\n    return 0\n"
  ]
 ],
 "pc/app/wakeword/phrase_gate.py": [
  [
   "        self.on_ignored = on_ignored      # called with the text of an utterance that was not for Cole (debug only)\n        self.ignored_utterances = 0\n        self.last_transcribe_s = 0.0      # Part 13e: how long the last transcription took (shown with phrase_debug)\n        pipeline.add_reset_hook(self.reset)\n",
   "        self.on_ignored = on_ignored      # called with the text of an utterance that was not for Cole (debug only)\n        self.ignored_utterances = 0\n        self.reuse_transcript = True      # Part 14: False when this gate uses a smaller model than the commands do\n        self.last_transcribe_s = 0.0      # Part 13e: how long the last transcription took (shown with phrase_debug)\n        pipeline.add_reset_hook(self.reset)\n"
  ],
  [
   "            # wake_offset_s stays 0: there is no timing to cut the audio at, so the voice chain transcribes\n            # the whole utterance and removes the wake phrase from the TEXT (asr.wake_phrase_names).\n            return CommandUtterance(utt, wake, followup=False, seconds_after_wake=utt.duration_s, transcript=tr)\n        until = utt.end_frame + int(self._cfg.listen_window_seconds / self._frame_s)\n        with self._lock:\n",
   "            # wake_offset_s stays 0: there is no timing to cut the audio at, so the voice chain transcribes\n            # the whole utterance and removes the wake phrase from the TEXT (asr.wake_phrase_names).\n            return CommandUtterance(utt, wake, followup=False, seconds_after_wake=utt.duration_s,\n                                    transcript=tr if self.reuse_transcript else None)\n        until = utt.end_frame + int(self._cfg.listen_window_seconds / self._frame_s)\n        with self._lock:\n"
  ]
 ],
 "pc/app/interpreter/__main__.py": [
  [
   "        ev.wake(rep, event)\n\n    if phrase_mode:\n        gate = PhraseGate(pipe, transcriber, acfg, wcfg, scfg.wake_phrase_names, on_wake=on_wake,\n                          on_heard=((lambda t, d: print(f'  (heard {d:.1f} s, transcribed in {gate.last_transcribe_s:.1f} s) \"{t}\"'))\n                                    if wcfg.phrase_debug else None))\n    else:\n        gate = WakeGate(pipe, det, acfg, on_wake=on_wake)\n    vi = (VoiceInput(verifier, tracker, transcriber, scfg.wake_phrase_names, trim=scfg.wake_trim,\n                     trim_before_s=scfg.wake_trim_before_s, trim_after_s=scfg.wake_trim_after_s)\n",
   "        ev.wake(rep, event)\n\n    wake_tr = transcriber\n    if phrase_mode and scfg.wake_model_size and scfg.wake_model_size != scfg.model_size:   # Part 14: a faster model just for \"Hey Cole\"\n        wake_tr = Transcriber(scfg.wake_config())\n        print(f\"Loading wake-phrase model ({scfg.wake_model_size}) ...\")\n        print(f\"  ready in {wake_tr.warmup():.1f} s\")\n    if phrase_mode:\n        gate = PhraseGate(pipe, wake_tr, acfg, wcfg, scfg.wake_phrase_names, on_wake=on_wake,\n                          on_heard=((lambda t, d: print(f'  (heard {d:.1f} s, transcribed in {gate.last_transcribe_s:.1f} s) \"{t}\"'))\n                                    if wcfg.phrase_debug else None))\n    else:\n        gate = WakeGate(pipe, det, acfg, on_wake=on_wake)\n    if phrase_mode:\n        gate.reuse_transcript = wake_tr is transcriber      # the small model's text is only good enough to find \"Hey Cole\"\n    vi = (VoiceInput(verifier, tracker, transcriber, scfg.wake_phrase_names, trim=scfg.wake_trim,\n                     trim_before_s=scfg.wake_trim_before_s, trim_after_s=scfg.wake_trim_after_s)\n"
  ]
 ],
 "pc/config/system.yaml": [
  [
   "  device: cpu\n  compute_type: int8\n  beam_size: 1                  # 1 = fastest, 5 = slightly more accurate\n  wake_phrase_names: [cole, coal, kohl, col, jarvis]   # how the wake word may be transcribed (stripped from commands)\n",
   "  device: cpu\n  compute_type: int8\n  wake_model_size: base         # Part 14: small model that only listens for \"Hey Cole\" (faster). \"\" = use model_size. Run: python -m app.asr download\n  beam_size: 1                  # 1 = fastest, 5 = slightly more accurate\n  wake_phrase_names: [cole, coal, kohl, col, jarvis]   # how the wake word may be transcribed (stripped from commands)\n"
  ]
 ]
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

if (!fs.existsSync(p("pc/app/asr/config.py"))) die("pc/app/asr/config.py not found. Run from the repo root, after patch 13f.");
console.log("Patch 14: fast wake model" + (DRY ? "  [dry run]" : "") + "\n");
for (const [rel, content] of Object.entries(FILES)) write(rel, content);
for (const [rel, pairs] of Object.entries(PAIRS)) editPairs(rel, "Part 14", pairs);
addAfterLine("docs/PROGRESS.md", "| 14 ", /^\| 13f .*$/m, () => [
  "| 14   | PC: small fast model for the wake phrase | Applied (docs/PART14.md; run python -m app.asr download) |",
]);

console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warned ? "\nSome edits were skipped: see the WARN lines above." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n  cd pc\n  python -m app.asr download\n  python -m app.asr status\n  pytest -q\n  python -m app.interpreter listen --dry-run\n");
