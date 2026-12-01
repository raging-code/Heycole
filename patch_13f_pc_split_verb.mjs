#!/usr/bin/env node
/** Hey Cole - Patch 13f: "panda rin" / "pa ander in" read as "turn on". Usage: node patch_13f_pc_split_verb.mjs [--dry-run]. Idempotent. Requires 13e. */
import fs from "node:fs";
import path from "node:path";
const DRY = process.argv.includes("--dry-run");
const ROOT = process.cwd();
const FILES = {"docs/PART13F.md": "# Part 13f - split-word \"paandarin\"\n\nWhisper wrote \"Panda rin mo ang red na yung ilaw\". `panda rin`, `pa ander in` and `pandarin` now read as \"turn on\". The word \"panda\" alone is untouched.\n\nSpeed: each clip takes ~2.8 s to transcribe because small processes a fixed 30 s window. Try `asr.cpu_threads` = your physical core count; see PART13E.md.\n"};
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
if (!fs.existsSync(p("pc/app/interpreter/tagalog.py"))) die("pc/app/interpreter/tagalog.py not found. Run from the repo root.");
console.log("Patch 13f" + (DRY ? "  [dry run]" : "") + "\n");
for (const [rel, content] of Object.entries(FILES)) write(rel, content);
editPairs("pc/app/interpreter/tagalog.py", "Part 13f", [["|\\bsindih(?:an|in)\\b|\\bpasindih(?:an|in)\\b|\\bipasindi\\b|\\bpa ?andar(?:in)?\\b\", \"turn on\"),", "|\\bsindih(?:an|in)\\b|\\bpasindih(?:an|in)\\b|\\bipasindi\\b|\\bpa ?andar(?:in)?\\b\"\n     r\"|\\bpa?n ?da ?rin\\b|\\bpa ?and?er ?in\\b\", \"turn on\"),     # Part 13f: \"panda rin\", \"pa ander in\" (split by Whisper)"]]);
addAfterLine("docs/PROGRESS.md", "13f", /^\| 13e .*$/m, () => ["| 13f  | PC: split-word paandarin | Applied (docs/PART13F.md) |"]);
console.log("\nDone." + (warned ? " Some edits were skipped: see WARN." : "") + "\n");
