#!/usr/bin/env node
/**
 * Hey Cole - Patch 13e: Tagalog repairs + a listen window that no longer expires mid-sentence + fewer transcriptions
 *
 * 1. The "Hey Cole" window is judged by when the command STARTED; it never closes while you are speaking.
 * 2. A sentence is transcribed once, not twice; joined "Hey Cole" + command transcribes only the command.
 * 3. Misspelled Tagalog verbs ("panderin") are repaired to the nearest known verb. Allowlist unchanged.
 * 4. end_silence_ms 900, and phrase_debug shows how long each transcription took.
 *
 * Usage (from the repo root):  node patch_13e_pc_responsive_tagalog.mjs   [--dry-run]
 * Idempotent. Requires patches 13a-13d. Edits 6 files under pc/, adds a test and docs/PART13E.md.
 */
import fs from "node:fs";
import path from "node:path";

const DRY = process.argv.includes("--dry-run");
const ROOT = process.cwd();
const FILES = {
 "pc/tests/test_phrase_13e.py": "\"\"\"Part 13e: Tagalog verbs misspelled by Whisper, a listen window that no longer expires mid-sentence,\nand no second transcription for text the phrase gate already has.\"\"\"\nimport queue\nimport types\n\nimport numpy as np\n\nfrom app.asr import Outcome, Transcriber, Transcript, VoiceInput\nfrom app.interpreter import InterpreterConfig, Kind, interpret\nfrom app.interpreter.tagalog import fix_misheard_verbs, to_english\nfrom app.verification import AttemptTracker, Band\nfrom app.wakeword import PhraseGate, WakeWordConfig\nfrom app.wakeword.gate import CommandUtterance\nfrom app.audio.segmenter import Utterance\nfrom tests.test_asr import CFG, NAMES, FakeBackend, FakeVerifier, audio, seg\nfrom tests.test_phrase_gate import ACFG, CMD_NAMES, FakeTranscriber\n\nSR = 16000\n\n\n# ---------------- misspelled Tagalog verbs ----------------\ndef test_misheard_verbs_are_repaired():\n    for heard, fixed in [(\"panderin mo ang red led\", \"turn on red led\"),      # the one from the real session\n                         (\"pandarin mo ang red led\", \"turn on red led\"),\n                         (\"pailawen mo ang berde\", \"turn on berde\"),\n                         (\"patayen ang pula\", \"turn off pula\"),\n                         (\"bukasan mo yung ilaw\", \"turn on light\")]:\n        assert to_english(heard) == fixed, heard\n\n\ndef test_english_and_unrelated_words_are_left_alone():\n    for text in [\"turn on the red light\", \"blink the yellow led\", \"please switch everything off\",\n                 \"status of the buzzer\", \"what is happening\", \"brightness button toggle\", \"payla yellow\"]:\n        assert fix_misheard_verbs(text) == text\n\n\ndef test_misheard_verb_still_only_reaches_the_allowlist():\n    r = interpret(\"panderin mo ang red LED\", InterpreterConfig())\n    assert r.kind is not Kind.UNKNOWN and [(a.device, a.action) for a in r.actions] == [(\"led_1\", \"on\")]\n\n\n# ---------------- the listen window ----------------\ndef fake_pipe(frames_seen, speaking=False, pending=False):\n    q = queue.Queue()\n    if pending:\n        q.put(object())\n    return types.SimpleNamespace(segmenter=types.SimpleNamespace(frames_seen=frames_seen, speaking=speaking),\n                                 add_reset_hook=lambda fn: None, _out=q)\n\n\ndef utt(start, end, secs=1.0):\n    n = int(secs * SR)\n    return Utterance(audio=np.ones(n, np.int16), sample_rate=SR, started_at=0.0, duration_s=secs, reason=\"silence\",\n                     speech_ms=int(secs * 1000), start_frame=start, end_frame=end)\n\n\ndef armed_gate(pipe, tr):\n    g = PhraseGate(pipe, tr, ACFG, WakeWordConfig(phrase_join_fragments=True), CMD_NAMES)\n    g._set_armed(100, types.SimpleNamespace(), utt(50, 80))\n    return g\n\n\ndef test_window_does_not_expire_while_the_command_is_being_said_or_is_queued():\n    for kw in (dict(speaking=True), dict(pending=True)):\n        g = armed_gate(fake_pipe(500, **kw), FakeTranscriber())\n        g._expire()\n        assert g._armed_until == 100, kw                      # past the end of the window, but the command is in progress\n\n\ndef test_window_expires_when_nothing_is_going_on():\n    g = armed_gate(fake_pipe(500), FakeTranscriber())\n    g._expire()\n    assert g._armed_until == -1\n\n\ndef test_command_started_inside_the_window_is_consumed_even_if_it_ends_after_it():\n    t = FakeTranscriber(\"should not be read\")\n    g = armed_gate(fake_pipe(500), t)\n    c = g._judge(utt(90, 200, 3.0))\n    assert c is not None and c.command_audio is not None and len(c.command_audio) == 3 * SR and t.calls == 0\n\n\ndef test_utterance_that_starts_after_the_window_is_not_a_command_and_disarms():\n    t = FakeTranscriber(\"hello there\")\n    g = armed_gate(fake_pipe(500), t)\n    assert g._judge(utt(101, 200)) is None\n    assert g._armed_until == -1 and t.calls == 1             # judged like any other speech: needs \"Hey Cole\" again\n\n\n# ---------------- no second transcription ----------------\ndef cmd(**kw):\n    base = dict(utterance=types.SimpleNamespace(audio=audio(), sample_rate=SR), followup=False)\n    base.update(kw)\n    return types.SimpleNamespace(**base)\n\n\ndef vi(backend):\n    return VoiceInput(FakeVerifier([Band.ACCEPTED]), AttemptTracker(3), Transcriber(CFG, backend), NAMES)\n\n\ndef test_text_the_gate_already_has_is_not_transcribed_again():\n    b = FakeBackend([seg(\"something else\")])\n    o = vi(b).process(cmd(transcript=Transcript(\"Hey Cole, pailawin mo ang red LED.\", True, \"ok\", 2.0, 0.5)))\n    assert o.kind is Outcome.COMMAND and o.text == \"pailawin mo ang red LED.\" and b.calls == 0\n\n\ndef test_joined_fragments_transcribe_only_the_rest():\n    b = FakeBackend([seg(\"Pailawin mo ang red LED.\")])\n    rest = audio(1.2)\n    o = vi(b).process(cmd(command_audio=rest))\n    assert o.kind is Outcome.COMMAND and o.text == \"Pailawin mo ang red LED.\" and b.calls == 1\n    assert len(b.last_audio) == len(rest)                     # not the joined \"Hey Cole\" + rest audio\n\n\ndef test_without_the_new_fields_nothing_changes():\n    b = FakeBackend([seg(\"Hey Cole, turn on the red light.\")])\n    o = vi(b).process(cmd())\n    assert o.text == \"turn on the red light.\" and b.calls == 1 and len(b.last_audio) == len(audio())\n",
 "docs/PART13E.md": "# Part 13e - Tagalog repairs, a listen window that no longer expires mid-sentence, fewer transcriptions\n\nApplied by `patch_13e_pc_responsive_tagalog.mjs`.\n\nWhat your `listen` log showed: Whisper did hear Tagalog (\"Pailawin mo ang red LED.\" came out right), but commands were\nlost and everything felt slow. Three causes, three fixes.\n\n1. **The \"Hey Cole\" window closed while you were still talking.** After \"Hey Cole\" the gate waits `listen_window_seconds`\n   (8 s) for the command. Transcribing \"Hey Cole\" took a few seconds, you waited for the `[wake]` line, and the window\n   closed *by the clock* while you were halfway through the command. The command then arrived late and was ignored\n   (that is the `(heard 1.8 s) \"Pailawin mo ang red LED.\"` lines with no result). Now the window is judged by when your\n   command STARTED, and is never closed while you are speaking or a finished utterance is waiting.\n2. **Every command was transcribed twice.** The phrase gate transcribes to find \"Hey Cole\", then the voice chain\n   transcribed the same audio again. Now the gate's text is reused for a one-breath sentence, and when \"Hey Cole\" and the\n   command are joined (13c) only the command part is transcribed. A joined \"Hey Cole\" + Tagalog clip also pushed Whisper\n   towards English, which is a likely source of \"panderin\" for \"pailawin\". The speaker check still gets the whole audio.\n3. **Misspelled Tagalog verbs.** A word of 6+ letters that is at least 0.8 similar to a known verb and starts with the same\n   letter is read as that verb (\"panderin\" -> paandarin -> turn on; \"pailawen\", \"patayen\", \"bukasan\"). English words are\n   untouched. It only ever produces \"turn on / turn off / blink / stop\", so the allowlist still decides what happens.\n\nAlso: `end_silence_ms` 1200 -> 900 (the join makes long gaps unnecessary), and `phrase_debug` now prints how long each\ntranscription took: `(heard 1.0 s, transcribed in 2.3 s) \"Hey Cole.\"`.\n\n**Reading the new number.** If \"transcribed in\" is above about 1.5 s for a 1-2 s clip, the speech model is the slow part:\nset `asr.cpu_threads` to your number of physical CPU cores, or go back to `small.en` for English-only use (much faster).\n`beam_size` stays at 1 (fastest).\n\nNot fixed: a word Whisper hears as something far from the real one (\"Payla yellow\") cannot be repaired. Paste the\n`(heard ...)` line and add it to the word list, or try `language: tl`.\n"
};
const PAIRS = {
 "pc/app/wakeword/gate.py": [
  [
   "    wake_offset_s: float = 0.0   # seconds from the start of the utterance audio to the wake detection (0 = unknown / follow-up)\n",
   "    wake_offset_s: float = 0.0   # seconds from the start of the utterance audio to the wake detection (0 = unknown / follow-up)\n    transcript: object = None    # Part 13e: text the phrase gate already has for this utterance (skips a second transcription)\n    command_audio: object = None # Part 13e: joined \"Hey Cole ...\" + rest: only the REST is transcribed (audio of the rest)\n"
  ]
 ],
 "pc/app/wakeword/phrase_gate.py": [
  [
   "        self.ignored_utterances = 0\n        pipeline.add_reset_hook",
   "        self.ignored_utterances = 0\n        self.last_transcribe_s = 0.0      # Part 13e: how long the last transcription took (shown with phrase_debug)\n        pipeline.add_reset_hook"
  ],
  [
   "    def _expire(self) -> None:\n        now = self._pipe.segmenter.frames_seen\n",
   "    def _expire(self) -> None:\n        # Part 13e: never expire while the user is mid-sentence or a finished utterance is still waiting in the\n        # queue. The window is judged by when the command STARTED (in _judge), not by the clock at this moment:\n        # a command begun inside the window used to be thrown away if it finished after the window closed.\n        out = getattr(self._pipe, \"_out\", None)\n        if self._pipe.segmenter.speaking or (out is not None and not out.empty()):\n            return\n        now = self._pipe.segmenter.frames_seen\n"
  ],
  [
   "                    return CommandUtterance(join_utterances(first, utt), wake, followup=False,\n                                            seconds_after_wake=utt.duration_s)\n                return CommandUtterance(utt, wake, followup=True, seconds_after_wake=0.0)\n",
   "                    return CommandUtterance(join_utterances(first, utt), wake, followup=False,\n                                            seconds_after_wake=utt.duration_s, command_audio=utt.audio)\n                return CommandUtterance(utt, wake, followup=True, seconds_after_wake=0.0)\n            if self._armed_until >= 0:\n                self._set_armed(None)            # Part 13e: this utterance began after the window closed\n"
  ],
  [
   "        tr = self._tr.transcribe(utt.audio, utt.sample_rate)      # slow part: outside the lock\n",
   "        tr = self._tr.transcribe(utt.audio, utt.sample_rate)      # slow part: outside the lock\n        self.last_transcribe_s = getattr(tr, \"processing_s\", 0.0) or 0.0\n"
  ],
  [
   "            return CommandUtterance(utt, wake, followup=False, seconds_after_wake=utt.duration_s)\n        until =",
   "            return CommandUtterance(utt, wake, followup=False, seconds_after_wake=utt.duration_s, transcript=tr)\n        until ="
  ]
 ],
 "pc/app/asr/chain.py": [
  [
   "        audio = utt.audio\n        if self.trim:\n            t = trim_command(cmd, self.trim_before_s, self.trim_after_s)\n            audio, cut = t.audio, t.cut_s\n        tr = self.transcriber.transcribe(audio, utt.sample_rate)\n",
   "        audio = utt.audio\n        tr = getattr(cmd, \"transcript\", None)            # Part 13e: the phrase gate already transcribed this utterance\n        rest = getattr(cmd, \"command_audio\", None)       # Part 13e: joined \"Hey Cole ...\" + rest: transcribe only the rest\n        if rest is not None:\n            audio, tr = rest, None\n        elif tr is None and self.trim:\n            t = trim_command(cmd, self.trim_before_s, self.trim_after_s)\n            audio, cut = t.audio, t.cut_s\n        if tr is None:\n            tr = self.transcriber.transcribe(audio, utt.sample_rate)\n"
  ]
 ],
 "pc/app/interpreter/__main__.py": [
  [
   "on_heard=((lambda t, d: print(f'  (heard {d:.1f} s) \"{t}\"')) if wcfg.phrase_debug else None))",
   "on_heard=((lambda t, d: print(f'  (heard {d:.1f} s, transcribed in {gate.last_transcribe_s:.1f} s) \"{t}\"'))\n                                    if wcfg.phrase_debug else None))"
  ]
 ],
 "pc/app/interpreter/tagalog.py": [
  [
   "import re\n\n# Spoken colour",
   "import difflib\nimport re\n\n# Spoken colour"
  ],
  [
   "def to_english(text: str) -> str:\n    \"\"\"Rewrite Tagalog command words as English. `text` is lower-case, punctuation already removed.\"\"\"\n    t = _PAKI.sub(\" \", text)",
   "# Part 13e: Whisper often misspells a Tagalog verb (\"panderin\" for \"paandarin\", \"pailawen\" for \"pailawin\").\n# A word of 6+ letters that is close (>= 0.8 similar, same first letter) to one of these is read as that verb.\n# The result is still just \"turn on\" / \"turn off\" / ... so every action still goes through the allowlist.\nFUZZY_VERBS = (\"pailawin\", \"pailaw\", \"sindihan\", \"pasindihan\", \"buksan\", \"liwanagan\", \"paandarin\",\n               \"patayin\", \"isara\", \"ipasara\", \"pakislap\", \"pakurap\", \"itigil\", \"tumigil\")\nFUZZY_CUTOFF = 0.8\nFUZZY_MIN_LEN = 6\n\n\ndef fix_misheard_verbs(text: str) -> str:\n    \"\"\"Replace near-misses of a Tagalog command verb with the exact verb. Exact words are left alone.\"\"\"\n    out = []\n    for w in text.split():\n        if len(w) >= FUZZY_MIN_LEN and w not in FUZZY_VERBS and w.isalpha():\n            best = max(FUZZY_VERBS, key=lambda f: difflib.SequenceMatcher(None, w, f).ratio())\n            if best[0] == w[0] and difflib.SequenceMatcher(None, w, best).ratio() >= FUZZY_CUTOFF:\n                w = best\n        out.append(w)\n    return \" \".join(out)\n\n\ndef to_english(text: str) -> str:\n    \"\"\"Rewrite Tagalog command words as English. `text` is lower-case, punctuation already removed.\"\"\"\n    t = fix_misheard_verbs(_PAKI.sub(\" \", text))"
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

if (!fs.existsSync(p("pc/app/wakeword/phrase_gate.py"))) die("pc/app/wakeword/phrase_gate.py not found. Run from the repo root, after patch 13c.");
console.log("Patch 13e: responsive Tagalog" + (DRY ? "  [dry run]" : "") + "\n");
for (const [rel, content] of Object.entries(FILES)) write(rel, content);
for (const [rel, pairs] of Object.entries(PAIRS)) editPairs(rel, "Part 13e", pairs);

editRegex("pc/config/system.yaml", "Part 13e", [
  [/end_silence_ms:\s*\d+[^\n]*/, () => "end_silence_ms: 900      # silence that closes an utterance (Part 13e: 1200 -> 900; pieces are joined now) - raise if sentences get cut off"],
]);

addAfterLine("docs/PROGRESS.md", "13e", /^\| 13d .*$/m, () => [
  "| 13e  | PC: Tagalog repairs, listen window fix, one transcription per command | Applied (docs/PART13E.md) |",
]);

console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warned ? "\nSome edits were skipped: see the WARN lines above." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n  cd pc\n  pytest -q\n  python -m app.interpreter listen --dry-run\n" +
  "Read docs/PART13E.md for what changed and how to read the new timing.\n");
