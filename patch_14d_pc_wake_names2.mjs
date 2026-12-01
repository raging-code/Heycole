#!/usr/bin/env node
/**
 * Hey Cole - Patch 14d: accept "goal", "gold", "cold" as the wake name (the base model writes them for "Cole").
 * Usage (from the repo root):  node patch_14d_pc_wake_names2.mjs   [--dry-run]
 * Idempotent. Edits pc/config/system.yaml (asr.wake_phrase_names), adds a test and docs/PART14D.md.
 */
import fs from "node:fs";
import path from "node:path";

const DRY = process.argv.includes("--dry-run");
const ROOT = process.cwd();
const FILES = {
 "pc/tests/test_wake_names2.py": "\"\"\"Part 14d: the base wake model also writes \"goal\", \"gold\", \"cold\" for \"Cole\" (seen in a real session).\"\"\"\nfrom app.asr import load_asr_config\nfrom app.wakeword import match_wake_phrase\n\n\ndef test_repo_names_include_the_mishearings():\n    names = load_asr_config().wake_phrase_names\n    for n in (\"goal\", \"gold\", \"cold\"):\n        assert n in names\n    for text in (\"Hey, goal.\", \"Hey, Gold.\", \"hey cold\", \"Hey Gold, turn on the red light\"):\n        assert match_wake_phrase(text, names) is not None, text\n\n\ndef test_no_greeting_and_longer_words_do_not_wake():\n    names = load_asr_config().wake_phrase_names\n    for text in (\"very cold\", \"Hey, go, will\", \"it is cold today\", \"the gold ring\", \"Hey Golden, hi\", \"Hey Colder\"):\n        assert match_wake_phrase(text, names) is None, text\n",
 "docs/PART14D.md": "# Part 14d - three more mishearings of \"Cole\"\n\nThe fast base wake model sometimes writes \"Hey, goal.\" / \"Hey, Gold.\" / \"Hey, Cold.\" for \"Hey Cole\", so you had to repeat yourself.\nAdded to `asr.wake_phrase_names`: goal, gold, cold. Not added: \"go, will\" and \"very cold\" (no \"Hey\", too far from the name).\nAnyone who is not you is still stopped by the speaker check. Rare cost: a sentence that starts with \"Hey cold\" or \"Gold,\" now wakes Cole.\n\nIf it wakes too often by accident, delete those three names from `pc/config/system.yaml`.\nIf it still misses, try `wake_model_size: small` (slower, about 2.8 s) or `wake_initial_prompt` (see docs/PART14.md).\n"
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

if (!fs.existsSync(p("pc/config/system.yaml"))) die("pc/config/system.yaml not found. Run from the repo root.");
console.log("Patch 14d: more wake name spellings" + (DRY ? "  [dry run]" : "") + "\n");
for (const [rel, content] of Object.entries(FILES)) write(rel, content);
editRegex("pc/config/system.yaml", "Part 14d", [
  [/^(\s*)wake_phrase_names:\s*\[[^\]]*\][^\n]*/m, (m) => m[1] + "wake_phrase_names: [cole, coal, kohl, col, jarvis, coll, kol, kole, cohl, goal, gold, cold]   # Part 14c/14d: how the wake word may be transcribed (stripped from commands)"],
]);
addAfterLine("docs/PROGRESS.md", "| 14d ", /^\| 14c .*$/m, () => ["| 14d  | PC: goal / gold / cold as wake name spellings | Applied (docs/PART14D.md) |"]);
console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warned ? "\nSome edits were skipped: see the WARN lines above." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n  cd pc\n  pytest -q\n  python -m app.interpreter listen --dry-run\n");
