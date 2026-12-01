#!/usr/bin/env node
/**
 * Hey Cole - Patch 16: wake word spellings written as ONE word ("HECOL", "Hekohl", "FECOL"), and a diagnostic for the
 * slow path: when the small model's command text is not used, listen prints what it heard.
 * Usage (from the repo root):  node patch_16_pc_fused_wake_and_diagnostic.mjs   [--dry-run]
 * Idempotent. Edits pc/app/asr/wake_phrase.py, chain.py, pc/app/interpreter/__main__.py; adds a test and docs/PART16.md.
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
 "pc/tests/test_wake_fused.py": "\"\"\"Part 16: \"Hey Cole\" written as one word, and the fast path remembers what the small model heard.\"\"\"\nimport types\n\nfrom app.asr import Transcriber, Transcript, VoiceInput, strip_wake_phrase\nfrom app.verification import AttemptTracker, Band\nfrom app.wakeword import match_wake_phrase\nfrom tests.test_asr import CFG, FakeBackend, FakeVerifier, audio, seg\n\nNAMES = [\"cole\", \"coal\", \"kohl\", \"col\", \"jarvis\", \"coll\", \"kol\", \"kole\", \"cohl\", \"goal\", \"gold\", \"cold\"]\n\n\ndef test_greeting_and_name_written_as_one_word_wake_cole():\n    for text in (\"HECOL\", \"Hekohl.\", \"FECOL\", \"Hecole\", \"hey cole\", \"HEYCOLE turn on the red light\"):\n        assert match_wake_phrase(text, NAMES) is not None, text\n    assert strip_wake_phrase(\"Hecole turn on the red LED\", NAMES) == \"turn on the red LED\"\n\n\ndef test_ordinary_words_still_do_not_wake():\n    for text in (\"They cole it a day\", \"hello colleen\", \"he called me\", \"heal the cold\", \"Hey Colder\", \"very cold\", \"cold\"):\n        assert match_wake_phrase(text, NAMES) is None, text\n\n\ndef test_the_fast_text_that_was_not_used_is_remembered():\n    full = FakeBackend([seg(\"Turn off the red LED.\")])\n    fast = Transcriber(CFG, FakeBackend([seg(\"Turn off the red lead.\")]))\n    v = VoiceInput(FakeVerifier([Band.ACCEPTED]), AttemptTracker(3), Transcriber(CFG, full), NAMES,\n                   fast_transcriber=fast, fast_accept=lambda t: \"led\" in t.lower())\n    c = types.SimpleNamespace(utterance=types.SimpleNamespace(audio=audio(), sample_rate=16000), followup=True)\n    o = v.process(c)\n    assert o.text == \"Turn off the red LED.\" and v.last_path == \"full\" and v.last_fast_text == \"Turn off the red lead.\"\n",
 "docs/PART16.md": "# Part 16 - one-word wake spellings, slow-path diagnostic\n\nFrom a real session: the wake model wrote \"HECOL\", \"Hekohl.\" and \"FECOL\" for \"Hey Cole\". These are one word, so the\ngreeting + name rule did not see them. Now a greeting (hey, he, fe, ha, hay) glued to a name wakes Cole. Plain\n\"cold\", \"very cold\" and \"Here, go\" still do not.\n\nSlow path: when the small model's command text is not a clear action, the big model runs (about 3 s). listen now prints\n`fast model heard \"...\"` on that line so we can see why. Paste it and the missing word can be added.\n\nSpoken replies took 2.3 s each: that is the PowerShell fallback. Run `pip install pywin32` and they drop to about 1 s.\n"
};

if (!fs.existsSync(p("pc/config/system.yaml"))) die("pc/config/system.yaml not found. Run from the repo root.");
console.log("Patch 16: one-word wake spellings + diagnostic" + (DRY ? "  [dry run]" : "") + "\n");
for (const [rel, content] of Object.entries(FILES)) write(rel, content);

editPairs("pc/app/asr/wake_phrase.py", "fused", [
[
"    name_then_punct = re.compile(",
"    # Part 16: the model sometimes writes greeting + name as ONE word (\"HECOL\", \"Hekohl\", \"FECOL\")\n    fused = re.compile(rf\"^\\W*(?:hey|hay|he|fe|ha)(?:{alt})\\b[\\W_]*\", re.IGNORECASE)\n    name_then_punct = re.compile("],
[
"    for pat in (with_greeting, name_then_punct):",
"    for pat in (with_greeting, fused, name_then_punct):"]]);

editPairs("pc/app/asr/chain.py", "last_fast_text", [
[
"        self.last_path = \"full\"                    #",
"        self.last_fast_text = \"\"                   # Part 16: what the small model heard when its text was not used\n        self.last_path = \"full\"                    #"],
[
"        self.last_path = \"reused\" if tr is not None else \"full\"\n",
"        self.last_path = \"reused\" if tr is not None else \"full\"\n        self.last_fast_text = \"\"\n"],
[
"        try:\n            return ft if text and self.fast_accept(text) else None\n        except Exception:\n            return None",
"        self.last_fast_text = text\n        try:\n            if text and self.fast_accept(text):\n                self.last_fast_text = \"\"\n                return ft\n            return None\n        except Exception:\n            return None"]]);

editPairs("pc/app/interpreter/__main__.py", "fast model heard", [[
"                path = getattr(vi, \"last_path\", \"-\") if vi else \"no voice check\"\n",
"                path = getattr(vi, \"last_path\", \"-\") if vi else \"no voice check\"\n                if vi and getattr(vi, \"last_fast_text\", \"\"):\n                    print(f'  fast model heard \"{vi.last_fast_text}\" (not a clear action, so the full model ran)')\n"]]);

addAfterLine("docs/PROGRESS.md", "| 16 ", /^\| 15 .*$/m, () => ["| 16   | PC: one-word wake spellings (HECOL), slow-path diagnostic | Applied (docs/PART16.md) |"]);
console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warned ? "\nSome edits were skipped: see the WARN lines above." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n  pip install pywin32\n  cd pc\n  pytest -q\n  python -m app.interpreter listen --dry-run\n");
