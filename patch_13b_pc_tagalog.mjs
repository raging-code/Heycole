#!/usr/bin/env node
/**
 * Hey Cole - Patch 13b: Tagalog / Taglish commands
 *
 * "Pailawin mo nga yung red LED" now means "turn on the red LED". The interpreter rewrites Tagalog command words
 * as English before parsing (plain word replacement; every action still goes through the allowlist).
 *
 * Usage (from the repo root, the folder containing pi/, pc/ and docs/):
 *     node patch_13b_pc_tagalog.mjs                   apply
 *     node patch_13b_pc_tagalog.mjs --multilingual    also switch asr to the multilingual "small" model, language auto
 *     node patch_13b_pc_tagalog.mjs --dry-run         preview
 *
 * Idempotent. Requires patch 09c. Adds pc/app/interpreter/tagalog.py, pc/tests/test_tagalog.py, docs/PART13B.md and
 * edits pc/app/interpreter/parser.py (and pc/config/system.yaml with --multilingual). Read docs/PART13B.md.
 */
import fs from "node:fs";
import path from "node:path";

const DRY = process.argv.includes("--dry-run");
const MULTI = process.argv.includes("--multilingual");
const ROOT = process.cwd();
const FILES = {
 "pc/app/interpreter/tagalog.py": "\"\"\"Tagalog / Taglish command words -> the English words the interpreter already understands (Part 13b).\n\n    \"Pailawin mo nga yung red LED.\"      -> \"turn on red led\"\n    \"Patayin mo ang lahat ng ilaw\"       -> \"turn off all light\"\n    \"Sindihan mo ang pula at berde\"      -> \"turn on pula and berde\"   (colours are matched in parser.py)\n\nPlain word replacement, no model: it is instant and can only ever produce words the English rules already\nhandle, so every action still goes through the allowlist. English input passes through unchanged except for\na few Tagalog filler words (po, nga, mo, ...), which are dropped.\n\nThe text arrives lower-case with punctuation already turned into spaces (\"pa-ilawin\" -> \"pa ilawin\").\n\"\"\"\nfrom __future__ import annotations\n\nimport re\n\n# Spoken colour -> English colour (the LED is still chosen by interpreter.led_names).\nCOLOUR_ALIASES = {\n    \"pula\": \"red\", \"pulang\": \"red\", \"pulá\": \"red\",\n    \"berde\": \"green\", \"berdeng\": \"green\", \"luntian\": \"green\", \"luntiang\": \"green\",\n    \"dilaw\": \"yellow\", \"dilaw na\": \"yellow\",\n}\n\n# \"Is the red light on?\" asked in Tagalog -> an English state question (nothing is switched).\n_STATE_QUESTIONS = [\n    (re.compile(r\"^(?:nakabukas|nakasindi|bukas|nakailaw)\\s+ba\\s+(.+)$\"), r\"is \\1 on\"),\n    (re.compile(r\"^(?:nakapatay|patay)\\s+ba\\s+(.+)$\"), r\"is \\1 off\"),\n    (re.compile(r\"\\b(?:ano|alin|anong ilaw)(?:\\s+ang|\\s+yung)?\\s+(?:nakabukas|bukas|nakasindi)\\b\"), \"what is on\"),\n]\n\n# \"pakisindihan\" = \"paki\" (please) glued to a verb. Cut it off only when a command verb follows, so that\n# \"pakislap\" (pa + kislap = blink) is left alone.\n_PAKI = re.compile(r\"\\bpaki(?=(?:sindih|ilaw|patay|liwanag|buksan|ibukas|isara|tigil|hinto|andar|tunug|kisap|kislap|kurap))\")\n\n# (regex, English). Applied in order. Verbs first, then nouns.\n_PHRASES = [\n    (r\"\\bpa ?ilaw(?:in|an)?\\b|\\bilaw(?:in|an)\\b|\\bpa ?liwanag(?:in|an)\\b|\\bliwanagan\\b|\\bbuksan\\b|\\bibukas\\b\"\n     r\"|\\bsindih(?:an|in)\\b|\\bpasindih(?:an|in)\\b|\\bipasindi\\b|\\bpa ?andar(?:in)?\\b\", \"turn on\"),\n    (r\"\\b(?:pa ?)?(?:pa)?patay(?:in|an)\\b|\\bi ?patay\\b|\\bisara\\b|\\bsarhan\\b|\\bipasara\\b\", \"turn off\"),\n    (r\"\\b(?:pa ?)?(?:kisap|kislap|kurap)(?:in|an)?\\b|\\b(?:kumisap|kumislap|kumurap|kumikislap|kumukurap)\\b\", \"blink\"),\n    (r\"\\b(?:i ?)?tigil(?:an)?\\b|\\btumigil\\b|\\b(?:i ?)?hinto\\b|\\bhuminto\\b\", \"stop\"),\n    (r\"\\b(?:pa ?)?tunugin\\b|\\btumunog\\b\", \"beep\"),\n    (r\"\\bsirena\\b\", \"siren\"),\n    (r\"\\balarma\\b\", \"alarm\"),\n    (r\"\\bbusina\\b\", \"buzzer\"),\n    (r\"\\b(?:tapos|pagkatapos)\\b\", \"then\"),\n    (r\"\\b(?:at|saka|tsaka|pati)\\b\", \"and\"),\n    (r\"\\bilaw\\b\", \"light\"),\n    (r\"\\bbawat\\b\", \"every\"),\n    (r\"\\blahat\\b\", \"all\"),\n]\n_COMPILED = [(re.compile(rx), to) for rx, to in _PHRASES]\n\n# Words that carry no meaning for a command. Dropped last.\nFILLERS = re.compile(\n    r\"\\b(?:paki|pakiusap|po|opo|nga|mo|ninyo|yung|yong|iyong|iyon|yun|yan|ung|ang|ng|nang|mga|naman|lang|na|\"\n    r\"sana|daw|ba|kasi)\\b\")\n\n\ndef to_english(text: str) -> str:\n    \"\"\"Rewrite Tagalog command words as English. `text` is lower-case, punctuation already removed.\"\"\"\n    t = _PAKI.sub(\" \", text)\n    for rx, to in _STATE_QUESTIONS:\n        t = rx.sub(to, t)\n    for rx, to in _COMPILED:\n        t = rx.sub(to, t)\n    t = FILLERS.sub(\" \", t)\n    t = re.sub(r\"\\b(and|then)(?:\\s+(?:and|then))+\\b\", r\"\\1\", t)     # \"at saka\" -> \"and and\" -> \"and\"\n    return re.sub(r\"\\s+\", \" \", t).strip()\n\n\ndef english_colours(words) -> set:\n    \"\"\"The English colour words for any Tagalog colour words in `words` (a set of words).\"\"\"\n    return {COLOUR_ALIASES[w] for w in words if w in COLOUR_ALIASES}\n",
 "pc/tests/test_tagalog.py": "\"\"\"Part 13b: Tagalog / Taglish commands.\"\"\"\nimport pytest\n\nfrom app.interpreter import InterpreterConfig, Kind, interpret\nfrom app.interpreter.tagalog import english_colours, to_english\n\nCFG = InterpreterConfig()\n\n\ndef acts(text):\n    r = interpret(text, CFG)\n    return r.kind, [(a.device, a.action) for a in r.actions]\n\n\n@pytest.mark.parametrize(\"text,expected\", [\n    (\"pailawin mo nga yung red LED\", [(\"led_1\", \"on\")]),                 # the sentence that started this\n    (\"Pailawin mo nga yung red LED.\", [(\"led_1\", \"on\")]),\n    (\"pa-ilawin mo ang red LED\", [(\"led_1\", \"on\")]),\n    (\"patayin mo yung red LED\", [(\"led_1\", \"off\")]),\n    (\"Patayin mo ang green LED, please\", [(\"led_2\", \"off\")]),\n    (\"sindihan mo ang yellow light\", [(\"led_3\", \"on\")]),\n    (\"buksan mo ang pulang ilaw\", [(\"led_1\", \"on\")]),\n    (\"patayin mo ang berdeng ilaw\", [(\"led_2\", \"off\")]),\n    (\"paki-pailawin yung dilaw na ilaw\", [(\"led_3\", \"on\")]),\n    (\"pakisindihan ang pulá\", [(\"led_1\", \"on\")]),                         # accent\n    (\"pakurapin mo ang yellow LED\", [(\"led_3\", \"blink\")]),\n    (\"pakislap mo yung green light\", [(\"led_2\", \"blink\")]),\n    (\"i-on mo yung red LED\", [(\"led_1\", \"on\")]),                          # Taglish with English verbs\n    (\"i-off mo ang green LED\", [(\"led_2\", \"off\")]),\n    (\"ilaw 2 patayin mo\", [(\"led_2\", \"off\")]),\n])\ndef test_single_tagalog_commands(text, expected):\n    assert acts(text) == (Kind.ACTION, expected)\n\n\n@pytest.mark.parametrize(\"text,expected\", [\n    (\"pailawin mo ang pula at berde\", [(\"led_1\", \"on\"), (\"led_2\", \"on\")]),\n    (\"pailawin mo ang red LED at green LED\", [(\"led_1\", \"on\"), (\"led_2\", \"on\")]),\n    (\"patayin mo ang pula tapos pailawin mo ang berde\", [(\"led_1\", \"off\"), (\"led_2\", \"on\")]),\n    (\"patayin mo ang pula at saka pailawin ang dilaw\", [(\"led_1\", \"off\"), (\"led_3\", \"on\")]),\n])\ndef test_several_tagalog_actions(text, expected):\n    assert acts(text) == (Kind.ACTION, expected)\n\n\n@pytest.mark.parametrize(\"text,expected\", [\n    (\"patayin mo lahat ng ilaw\", [(\"all_leds\", \"all_off\")]),\n    (\"pailawin mo lahat ng ilaw\", [(\"all_leds\", \"all_on\")]),\n    (\"patayin lahat\", [(\"all_leds\", \"all_off\")]),\n])\ndef test_all_lights(text, expected):\n    assert acts(text) == (Kind.ACTION, expected)\n\n\n@pytest.mark.parametrize(\"text,expected\", [\n    (\"patunugin mo ang buzzer\", [(\"buzzer\", \"beep\")]),\n    (\"itigil mo ang buzzer\", [(\"buzzer\", \"stop\")]),\n    (\"tumigil ka\", [(\"buzzer\", \"stop\")]),\n    (\"patayin mo ang sirena\", [(\"buzzer\", \"stop\")]),\n    (\"pasirena\", None),\n])\ndef test_buzzer(text, expected):\n    if expected is None:                       # not a word we know: never an action\n        assert interpret(text, CFG).kind is not Kind.ACTION\n    else:\n        assert acts(text) == (Kind.ACTION, expected)\n\n\ndef test_stop_blinking_in_tagalog():\n    assert acts(\"itigil mo ang pagkurap ng pula\") == (Kind.ACTION, [(\"led_1\", \"off\")])\n\n\n@pytest.mark.parametrize(\"text\", [\n    \"bukas ba ang pulang ilaw\", \"nakabukas ba yung green LED\", \"patay ba ang dilaw na ilaw\",\n    \"ano ang nakabukas\", \"alin ang bukas\",\n])\ndef test_tagalog_questions_are_status_not_actions(text):\n    r = interpret(text, CFG)\n    assert r.kind is Kind.STATUS and r.actions == ()\n\n\n@pytest.mark.parametrize(\"text\", [\n    \"pailawin mo ang ilaw\",            # which one? -> asks\n    \"patayin mo\",                      # what? -> asks\n])\ndef test_unclear_tagalog_asks_and_does_nothing(text):\n    r = interpret(text, CFG)\n    assert r.kind is Kind.AMBIGUOUS and r.actions == () and r.reply\n\n\n@pytest.mark.parametrize(\"text\", [\"magandang umaga\", \"kumusta ka\", \"buksan ang pinto sa bukas\", \"hello po\"])\ndef test_other_tagalog_does_nothing(text):\n    assert interpret(text, CFG).kind is not Kind.ACTION\n\n\ndef test_english_commands_are_unchanged():\n    assert acts(\"turn on the red light\") == (Kind.ACTION, [(\"led_1\", \"on\")])\n    assert acts(\"turn off all lights\") == (Kind.ACTION, [(\"all_leds\", \"all_off\")])\n    assert acts(\"blink the green light and beep\") == (Kind.ACTION, [(\"led_2\", \"blink\"), (\"buzzer\", \"beep\")])\n    assert acts(\"beep\") == (Kind.ACTION, [(\"buzzer\", \"beep\")])\n\n\ndef test_to_english_and_colours():\n    assert to_english(\"pailawin mo nga yung red led\") == \"turn on red led\"\n    assert to_english(\"turn on the red light\") == \"turn on the red light\"\n    assert english_colours({\"pula\", \"foo\", \"berdeng\"}) == {\"red\", \"green\"}\n\n\ndef test_custom_led_names_still_work_with_tagalog_colours():\n    cfg = InterpreterConfig(led_names={\"led_1\": [\"red\"], \"led_2\": [\"green\"], \"led_3\": [\"blue\"]})\n    r = interpret(\"pailawin mo ang pula\", cfg)\n    assert [(a.device, a.action) for a in r.actions] == [(\"led_1\", \"on\")]\n    assert interpret(\"pailawin mo ang asul\", cfg).kind is not Kind.ACTION     # blue in Tagalog: not known\n",
 "docs/PART13B.md": "# Part 13b - Tagalog / Taglish commands\n\nApplied by `patch_13b_pc_tagalog.mjs`.\n\n## Why\nThe speech model was `small.en`, which only knows English, and the interpreter only knew English words.\n\"Pailawin mo nga yung red LED\" came out as garbled English text, and the interpreter could not read it anyway.\n\n## What changed\n**1. The interpreter understands Tagalog and Taglish.** `pc/app/interpreter/tagalog.py` rewrites Tagalog command\nwords as the English words the rules already know, before parsing. It is plain word replacement, so every action\nstill goes through the allowlist and nothing new can be switched.\n\n| You say | Read as |\n|---|---|\n| pailawin, ilawan, sindihan, buksan | turn on |\n| patayin, isara | turn off |\n| pakurapin, pakislap, pakisap | blink |\n| itigil, tumigil, ihinto | stop |\n| patunugin, tumunog | beep (buzzer) |\n| ilaw / lahat ng ilaw | light / all lights |\n| pula, berde, dilaw (also pulang, berdeng, \"dilaw na\") | red, green, yellow LED |\n| at, saka, tsaka / tapos | and / then |\n| bukas ba ang pulang ilaw? / ano ang nakabukas? | a status question (nothing is switched) |\n\nFiller words (paki, po, nga, mo, yung, ang, ng, mga, naman, lang, na ...) are ignored. Mixed sentences already\nworked as long as Whisper wrote the English verb (\"i-on mo yung red LED\"). Colour words are matched against\n`interpreter.led_names`, so changing those names still works.\n\n**2. Optional: a speech model that can hear Tagalog.** With `--multilingual` the patch sets, in `asr:`\n`model_size: small`, `language: null` (auto-detect) and a Tagalog-flavoured `initial_prompt`. Download it first-time:\n\n```powershell\nnode .\\patch_13b_pc_tagalog.mjs --multilingual\ncd pc\npython -m app.asr download        # about 0.5 GB, one time\npython -m app.interpreter listen --dry-run\n```\nTo go back to English-only: `model_size: small.en` and `language: en`.\n\n## Limits (read this)\n- Not tested with your voice. The tests use typed sentences. Whisper `small` knows Tagalog less well than English;\n  it may still mis-hear short commands. Try `beam_size: 5`, then `model_size: medium` (and download it).\n- Auto-detect can pick the wrong language on very short clips. If it writes Indonesian or Malay-looking text,\n  set `language: tl`; if your English then gets worse, go back to `null`.\n- Words not in the table above are ignored or make Cole ask / say sorry. They never trigger an action.\n  Paste the `HEARD \"...\"` line of anything that fails and the word list can be extended.\n- `buksan ang pinto` (\"open the door\") reads as \"turn on\" and then asks \"Which light?\". It does nothing.\n- Replies are still spoken in English.\n- Learned commands (Part 8) are matched on the same rewritten text, so a taught Tagalog phrase and the same phrase\n  heard later still match each other.\n- Wake phrase: \"Hey Cole\" is unchanged. With a multilingual model Whisper may spell it differently; use\n  `wakeword.phrase_debug: true` as described in docs/PART13A.md.\n"
};

const p = (...a) => path.join(ROOT, ...a);
const log = (tag, msg) => console.log("  " + tag.padEnd(9) + " " + msg);
function die(msg) { console.error("\nERROR: " + msg); process.exit(1); }

for (const need of ["pc/app/wakeword/gate.py", "pc/app/wakeword/config.py", "pc/app/interpreter/__main__.py", "pc/config/system.yaml"]) {
  if (!fs.existsSync(p(need))) die("\"" + need + "\" not found. Run from the repo root, with patches 05 and 09c applied.");
}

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

for (const need of ["pc/app/interpreter/parser.py", "pc/app/interpreter/config.py"]) {
  if (!fs.existsSync(p(need))) die("\"" + need + "\" not found. Run from the repo root, with patch 09c applied.");
}

console.log("Patch 13b: Tagalog / Taglish commands" + (DRY ? "  [dry run]" : "") + "\n");
for (const [rel, content] of Object.entries(FILES)) write(rel, content);

editPairs("pc/app/interpreter/parser.py", "from .tagalog", [
  ["import enum\nimport re\n", "import enum\nimport re\nimport unicodedata\n"],
  ["from .config import InterpreterConfig, load_interpreter_config\n",
   "from .config import InterpreterConfig, load_interpreter_config\nfrom .tagalog import english_colours, to_english\n"],
  ['    t = text.lower().replace("\u2019", "\'")\n    t = re.sub(r"[^a-z0-9\' ]+", " ", t)\n',
   '    t = unicodedata.normalize("NFKD", text.lower().replace("\u2019", "\'"))\n' +
   '    t = "".join(c for c in t if not unicodedata.combining(c))      # "pul\u00e1" -> "pula" (Part 13b)\n' +
   '    t = re.sub(r"[^a-z0-9\' ]+", " ", t)\n' +
   '    t = to_english(t)                                              # Tagalog / Taglish words -> English (Part 13b)\n'],
  ["    words = set(clause.split())\n    for dev, names",
   "    words = set(clause.split())\n" +
   "    words |= english_colours(words)                                # \"pula\" -> red, \"berde\" -> green (Part 13b)\n" +
   "    for dev, names"],
]);

if (MULTI) {
  editRegex("pc/config/system.yaml", "Part 13b", [
    [/^([ \t]*)model_size:[ \t]*small\.en\b.*$/m, (m) => m[1] + "model_size: small            # Part 13b: multilingual (hears Tagalog). Back to English-only: small.en. Run: python -m app.asr download"],
    [/^([ \t]*)language:[ \t]*en\b.*$/m, (m) => m[1] + "language: null              # Part 13b: auto-detect. If short clips are mis-detected, try tl; English-only: en\n" +
      m[1] + 'initial_prompt: "Hey Cole, pailawin mo ang red LED. Patayin mo ang green LED. Pakislap ang yellow LED. Patayin lahat ng ilaw. Turn on the red LED."'],
  ]);
} else {
  log("note", "speech model unchanged (English-only). For Tagalog speech run again with --multilingual, see docs/PART13B.md");
}

addAfterLine("docs/PROGRESS.md", "13b", /^\| 13a .*$/m, () => [
  "| 13b  | PC: Tagalog / Taglish commands | Applied (docs/PART13B.md; --multilingual switches the speech model) |",
]);

console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warned ? "\nSome edits were skipped: see the WARN lines above." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n" +
  (MULTI ? "  cd pc\n  python -m app.asr download          # one time, about 0.5 GB\n" : "  cd pc\n") +
  "  pytest -q\n" +
  "  python -m app.interpreter \"pailawin mo nga yung red LED\"   # typed test, no microphone\n" +
  "  python -m app.interpreter listen --dry-run\n" +
  "Read docs/PART13B.md for what is and is not covered.\n");
