#!/usr/bin/env node
/**
 * Hey Cole - Patch 13d: print the voice score in `python -m app.interpreter listen`
 *
 * "REJECTED: I don't recognise that voice." now comes with the number behind it, so the threshold can be tuned.
 * Display only: who is accepted does not change.
 *
 * Usage (from the repo root):  node patch_13d_pc_show_voice_score.mjs   [--dry-run]
 * Idempotent. Requires patch 06 and 09c. Edits pc/app/interpreter/__main__.py, adds docs/PART13D.md.
 */
import fs from "node:fs";
import path from "node:path";

const DRY = process.argv.includes("--dry-run");
const ROOT = process.cwd();
const FILES = {
 "docs/PART13D.md": "# Part 13d - show the voice score in `listen`\n\nApplied by `patch_13d_pc_show_voice_score.mjs`.\n\n`listen` said `REJECTED: I don't recognise that voice.` without the number behind it, so there was no way to tell\n\"just under the threshold\" from \"nowhere near\". Now every speaker check prints a line before the result:\n\n    voice score 0.36 (accepted at 0.40 or more, 2.1 s of audio)\n\nHow to read it (ECAPA scores; see docs/PART6.md):\n- Your own voice usually lands between about 0.4 and 0.8. Slightly under the threshold, for example 0.30-0.39:\n  the threshold is a little strict for your mic and room. Re-enroll in your normal speaking position, or lower\n  `verification.acceptance_threshold` a bit. Every step down makes it easier for someone else to be accepted.\n- Far under (below about 0.2): a different microphone or input device than at enrollment, a very quiet or noisy take,\n  or enrollment done with very different speech. Check `audio.input_device`, then re-enroll.\n- Compare with `python -m app.verification test`, which scores a single utterance. If `test` scores you much higher\n  than `listen` does, the difference is the joined \"Hey Cole\" + command audio from Part 13c.\n\nNothing about who is accepted changes: only the printing.\n"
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


if (!fs.existsSync(p("pc/app/interpreter/__main__.py"))) die("\"pc/app/interpreter/__main__.py\" not found. Run from the repo root.");
console.log("Patch 13d: show the voice score" + (DRY ? "  [dry run]" : "") + "\n");
for (const [rel, content] of Object.entries(FILES)) write(rel, content);

editPairs("pc/app/interpreter/__main__.py", "voice score", [
  ["                o = vi.process(cmd)\n                ev.voice_check(rep, o)\n",
   "                o = vi.process(cmd)\n                ev.voice_check(rep, o)\n" +
   "                vr = o.verification\n" +
   "                if vr.score is not None:       # Part 13d: the number behind ACCEPTED / REJECTED\n" +
   "                    secs = f\", {vr.quality.duration_s:.1f} s of audio\" if vr.quality else \"\"\n" +
   "                    print(f\"  voice score {vr.score:.2f} (accepted at {vcfg.acceptance_threshold:.2f} or more{secs})\")\n"],
]);

addAfterLine("docs/PROGRESS.md", "13d", /^\| 13c .*$/m, () => [
  "| 13d  | PC: print the voice score in listen | Applied (docs/PART13D.md) |",
]);

console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warned ? "\nSome edits were skipped: see the WARN lines above." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n  cd pc\n  python -m app.interpreter listen --dry-run\n" +
  "Read docs/PART13D.md for how to read the score.\n");
