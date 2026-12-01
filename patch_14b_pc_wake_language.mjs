#!/usr/bin/env node
/**
 * Hey Cole - Patch 14b: the wake-phrase model listens for English (asr.wake_language: en).
 * Auto-detect on 1 s clips heard "Hey Cole" as Danish / Arabic. Commands keep auto-detect.
 *
 * Usage (from the repo root):  node patch_14b_pc_wake_language.mjs   [--dry-run]
 * Idempotent. Requires patch 14. Edits pc/app/asr/config.py, pc/config/system.yaml, pc/tests/test_wake_model.py.
 */
import fs from "node:fs";
import path from "node:path";

const DRY = process.argv.includes("--dry-run");
const ROOT = process.cwd();
const FILES = {
 "docs/PART14B.md": "# Part 14b - the wake model listens for English\n\nWith `wake_model_size: base` and auto-detect, one-second \"Hey Cole\" clips were guessed to be Danish and Arabic\n(\"Hej, kol!\", Arabic script), so the phrase was never matched. \"Hey Cole\" is always English, so the wake model now\nuses `asr.wake_language: en`. Commands are unaffected: they are read by `model_size` with `language` (auto-detect), so\nTagalog still works. In a one-breath Tagalog sentence the wake model may spell the Tagalog part oddly; that does not matter\nbecause only the start (\"Hey Cole\") is checked and the big model reads the command.\n\nBack to auto-detect for the wake model: `wake_language: null`.\n"
};
const PAIRS = {
 "pc/app/asr/config.py": [
  [
   "    # Commands are still transcribed with model_size, so Tagalog accuracy is unchanged.\n    wake_model_size: str = \"\"\n    wake_initial_prompt: str = \"\"         # \"\" = none (a prompt can make Whisper echo it on very short clips)\n    # Legacy keys from the Part 1 skeleton (Qwen3-ASR / whisper.cpp). Accepted, ignored.\n",
   "    # Commands are still transcribed with model_size, so Tagalog accuracy is unchanged.\n    wake_model_size: str = \"\"\n    wake_language: Optional[str] = \"en\"   # Part 14b: \"Hey Cole\" is English; auto-detect on a 1 s clip guessed Danish / Arabic\n    wake_initial_prompt: str = \"\"         # \"\" = none (a prompt can make Whisper echo it on very short clips)\n    # Legacy keys from the Part 1 skeleton (Qwen3-ASR / whisper.cpp). Accepted, ignored.\n"
  ],
  [
   "    def wake_config(self) -> \"ASRConfig\":\n        \"\"\"The settings for the wake-phrase listener: same as this one, but the smaller model.\"\"\"\n        return dataclasses.replace(self, model_size=self.wake_model_size, initial_prompt=self.wake_initial_prompt)\n\n    def model_path(self) -> Path:\n",
   "    def wake_config(self) -> \"ASRConfig\":\n        \"\"\"The settings for the wake-phrase listener: same as this one, but the smaller model.\"\"\"\n        return dataclasses.replace(self, model_size=self.wake_model_size, initial_prompt=self.wake_initial_prompt,\n                                   language=self.wake_language)\n\n    def model_path(self) -> Path:\n"
  ],
  [
   "    if cfg.model_size.endswith(\".en\") and cfg.language not in (\"en\", None):\n        raise ASRConfigError(f\"asr.model_size '{cfg.model_size}' is English-only; set language: en or use a multilingual model\")\n    if cfg.wake_model_size and cfg.wake_model_size.endswith(\".en\") and cfg.language not in (\"en\",):\n        raise ASRConfigError(f\"asr.wake_model_size '{cfg.wake_model_size}' is English-only; set language: en or use a multilingual model\")\n    if cfg.beam_size < 1:\n",
   "    if cfg.model_size.endswith(\".en\") and cfg.language not in (\"en\", None):\n        raise ASRConfigError(f\"asr.model_size '{cfg.model_size}' is English-only; set language: en or use a multilingual model\")\n    if cfg.wake_model_size and cfg.wake_model_size.endswith(\".en\") and cfg.wake_language != \"en\":\n        raise ASRConfigError(f\"asr.wake_model_size '{cfg.wake_model_size}' is English-only; set language: en or use a multilingual model\")\n    if cfg.beam_size < 1:\n"
  ]
 ],
 "pc/config/system.yaml": [
  [
   "  device: cpu\n  compute_type: int8\n  wake_model_size: base         # Part 14: small model that only listens for \"Hey Cole\" (faster). \"\" = use model_size. Run: python -m app.asr download\n  beam_size: 1                  # 1 = fastest, 5 = slightly more accurate\n",
   "  device: cpu\n  compute_type: int8\n  wake_language: en             # Part 14b: the wake model always listens for English \"Hey Cole\" (auto-detect heard Danish/Arabic)\n  wake_model_size: base         # Part 14: small model that only listens for \"Hey Cole\" (faster). \"\" = use model_size. Run: python -m app.asr download\n  beam_size: 1                  # 1 = fastest, 5 = slightly more accurate\n"
  ]
 ],
 "pc/tests/test_wake_model.py": [
  [
   "    w = c.wake_config()\n    assert (c.model_size, w.model_size, w.initial_prompt) == (\"small\", \"base\", \"\")\n    assert w.language is None and w.beam_size == c.beam_size and w.model_path().name == \"faster-whisper-base\"\n\n\ndef test_english_only_wake_model_needs_english(tmp_path):\n    p = tmp_path / \"s.yaml\"\n    p.write_text(\"asr:\\n  model_size: small\\n  language: null\\n  wake_model_size: base.en\\n\")\n    with pytest.raises(ASRConfigError):\n        load_asr_config(p)\n",
   "    w = c.wake_config()\n    assert (c.model_size, w.model_size, w.initial_prompt) == (\"small\", \"base\", \"\")\n    assert w.language == \"en\" and w.beam_size == c.beam_size and w.model_path().name == \"faster-whisper-base\"\n\n\ndef test_english_only_wake_model_needs_english(tmp_path):\n    p = tmp_path / \"s.yaml\"\n    p.write_text(\"asr:\\n  model_size: small\\n  language: null\\n  wake_model_size: base.en\\n  wake_language: tl\\n\")\n    with pytest.raises(ASRConfigError):\n        load_asr_config(p)\n"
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

if (!fs.existsSync(p("pc/app/asr/config.py"))) die("pc/app/asr/config.py not found. Run from the repo root, after patch 14.");
console.log("Patch 14b: wake language" + (DRY ? "  [dry run]" : "") + "\n");
for (const [rel, content] of Object.entries(FILES)) write(rel, content);
for (const [rel, pairs] of Object.entries(PAIRS)) editPairs(rel, "Part 14b", pairs);
addAfterLine("docs/PROGRESS.md", "| 14b ", /^\| 14 .*$/m, () => ["| 14b  | PC: wake model listens for English | Applied (docs/PART14B.md) |"]);
console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warned ? "\nSome edits were skipped: see the WARN lines above." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n  cd pc\n  pytest -q\n  python -m app.interpreter listen --dry-run\n");
