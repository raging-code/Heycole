#!/usr/bin/env node
/**
 * Hey Cole - Patch 17:
 *  - the fast model gets a vocabulary hint (LED colours, no verbs) for commands: it heard "Turn on the radio at 8D" for
 *    "Turn on the red LED", which cost a 3 s detour through the big model
 *  - spoken replies finish sooner: tts.rate 0 -> 3, audio.unmute_tail_ms 250 -> 150
 *  - wake spellings with another greeting glued on: "Heikol", "Hicole", "Haicol"
 * Usage (from the repo root):  node patch_17_pc_reply_speed_and_hints.mjs   [--dry-run]
 * Idempotent.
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
 "pc/tests/test_fast_prompt.py": "\"\"\"Part 17: fast-command hint and more one-word wake spellings.\"\"\"\nfrom app.asr import load_asr_config, strip_wake_phrase\nfrom app.asr.config import ASRConfig\nfrom app.wakeword import match_wake_phrase\n\nNAMES = [\"cole\", \"coal\", \"kohl\", \"col\", \"jarvis\", \"coll\", \"kol\", \"kole\", \"cohl\", \"goal\", \"gold\", \"cold\"]\n\n\ndef test_more_fused_spellings_wake():\n    for text in (\"Heikol\", \"Hicole.\", \"Haicol\", \"hikohl turn on the red LED\"):\n        assert match_wake_phrase(text, NAMES) is not None, text\n    assert strip_wake_phrase(\"Heikol turn off red LED\", NAMES) == \"turn off red LED\"\n\n\ndef test_ordinary_words_still_do_not_wake():\n    for text in (\"Nicole.\", \"hi colleen\", \"hicks called\", \"high cold front\", \"he called me\"):\n        assert match_wake_phrase(text, NAMES) is None, text\n\n\ndef test_fast_prompt_is_a_vocabulary_hint_not_a_command():\n    p = ASRConfig().fast_command_prompt\n    assert p and \"led\" in p.lower()\n    for verb in (\"turn\", \"blink\", \"switch\", \"toggle\", \"beep\"):\n        assert verb not in p.lower()       # if Whisper ever echoed it, no action could come out of it\n    assert load_asr_config().fast_command_prompt == p\n",
 "docs/PART17.md": "# Part 17 - reply speed and a hint for the fast model\n\nFrom a real session: the fast model heard \"Turn on the radio at 8D\" for \"Turn on the red LED\", so the full model had to run\n(3.3 s instead of 0.5 s). The fast model now gets `asr.fast_command_prompt` (\"LED, red LED, green LED, yellow LED, all LEDs.\")\nas a vocabulary hint. It has no verbs on purpose: Whisper can echo a prompt on noise, and an echoed command would be an\naction. The wake listener keeps no prompt, as before. Costs one more small model in memory and about 1 s at start-up.\nSwitch it off with `fast_command_prompt: \"\"`.\n\nSpoken replies took 2.0 s (the microphone is off while Cole speaks): `tts.rate` 0 -> 3 and `audio.unmute_tail_ms` 250 -> 150.\nIf Cole hears his own reply, put `unmute_tail_ms` back to 250.\n\nMore wake spellings: \"Heikol\", \"Hicole\", \"Haicol\" (a greeting glued to the name). \"Nicole\" is NOT accepted: it is a real name.\n"
};

if (!fs.existsSync(p("pc/config/system.yaml"))) die("pc/config/system.yaml not found. Run from the repo root.");
console.log("Patch 17: reply speed and fast-model hint" + (DRY ? "  [dry run]" : "") + "\n");
for (const [rel, content] of Object.entries(FILES)) write(rel, content);

editPairs("pc/app/asr/wake_phrase.py", "hei|hai", [[
"(?:hey|hay|he|fe|ha)(?:{alt})",
"(?:hey|hay|hei|hai|he|fe|ha|hi)(?:{alt})"]]);

editPairs("pc/app/asr/config.py", "fast_command_prompt", [[
"    fast_command_path: bool = True",
"    fast_command_prompt: str = \"LED, red LED, green LED, yellow LED, all LEDs.\"   # Part 17: vocabulary hint for the fast model on commands (no verbs)\n    fast_command_path: bool = True"]]);

editPairs("pc/app/interpreter/__main__.py", "fast_command_prompt", [[
"        if wake_tr is not transcriber:\n            fast_tr = wake_tr\n        else:\n            fast_tr = Transcriber(scfg.wake_config())\n            print(f\"Loading fast model ({scfg.wake_model_size}) ...\")\n            print(f\"  ready in {fast_tr.warmup():.1f} s\")\n",
"        import dataclasses\n        fast_tr = Transcriber(dataclasses.replace(scfg.wake_config(), initial_prompt=scfg.fast_command_prompt))   # Part 17: hint for LED words\n        print(f\"Loading fast command model ({scfg.wake_model_size}) ...\")\n        print(f\"  ready in {fast_tr.warmup():.1f} s\")\n"]]);

editRegex("pc/config/system.yaml", "Part 17", [
 [/^(\s*)rate:\s*0[^\n]*/m, (m) => m[1] + "rate: 3                     # Part 17: 0 -> 3 (replies finish sooner); -10 (slow) .. 10 (fast)"],
 [/^(\s*)unmute_tail_ms:[^\n]*/m, (m) => m[1] + "unmute_tail_ms: 150        # Part 17: 250 -> 150 (listens again sooner after a spoken reply); raise if Cole hears himself"],
]);

addAfterLine("docs/PROGRESS.md", "| 17 ", /^\| 16 .*$/m, () => ["| 17   | PC: fast-model hint, quicker spoken replies, more wake spellings | Applied (docs/PART17.md) |"]);
console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warned ? "\nSome edits were skipped: see the WARN lines above." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n  cd pc\n  pytest -q\n  python -m app.interpreter listen --dry-run\n");
