#!/usr/bin/env node
/**
 * Hey Cole - Patch 24: say "unrecognised voice" instead of "your voice is not enrolled yet".
 *
 * When a voice is not accepted, Cole now says the same thing whether nobody is enrolled or a stranger spoke:
 * "I don't recognise that voice."  Before, with no voice enrolled you got NOT_ENROLLED: Your voice is not enrolled yet.
 *
 *  - Voice loop console:   UNRECOGNISED: I don't recognise that voice.      (was NOT_ENROLLED / REJECTED)
 *  - Dashboard activity feed, Overview "last voice check" and the recognition-test line:
 *                          "Voice not recognised"                           (was "No voice enrolled (yet)")
 *
 * Nothing else changes: an unrecognised voice still beeps once, three in a row still lock Cole, and the same lock
 * rules apply. The set-up messages stay as they are (they are not about a voice being rejected): the start-up line
 * "No voiceprint enrolled: ...", the "voiceprint deleted" note, and "No voice is enrolled yet. Enrol first." on the
 * Test button.
 *
 * Usage (from the repo root):  node patch_24_pc_unrecognised_wording.mjs   [--dry-run]
 * Needs patches up to 23. Idempotent. The dashboard text changed, so rebuild the page once:
 *   cd pc/app/dashboard_frontend ; npm run build
 */
import fs from "node:fs";
import path from "node:path";

const DRY = process.argv.includes("--dry-run");
const ROOT = process.cwd();
const p = (...a) => path.join(ROOT, ...a);
const log = (tag, msg) => console.log("  " + tag.padEnd(9) + " " + msg);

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
    if (!next.includes(a)) { warned = true; return log("WARN", rel + ": expected text not found, nothing changed in this file"); }
    next = next.replace(a, () => toEol(to, eol));
  }
  log("update", rel);
  if (!DRY) fs.writeFileSync(file, next);
}
function addAfterLine(rel, marker, res, makeLines) {
  const file = p(rel);
  if (!fs.existsSync(file)) { warned = true; return log("skip", rel + " (missing)"); }
  const cur = readText(file);
  if (cur.includes(marker)) return log("same", rel + " (already patched)");
  const re = res.find((r) => r.test(cur));
  if (!re) { warned = true; return log("WARN", rel + ": anchor line not found, nothing changed"); }
  const eol = eolOf(cur);
  log("update", rel);
  if (!DRY) fs.writeFileSync(file, cur.replace(re, (line) => [line, ...makeLines()].join(eol)));
}

if (!fs.existsSync(p("pc", "app", "interpreter", "__main__.py"))) {
  console.error("\nERROR: run this from the repo root (the folder that contains pc/ and pi/).");
  process.exit(1);
}

// ================================================================ the voice loop: what Cole says and prints
editPairs("pc/app/asr/chain.py", "Part 24", [
  ["            return out(Outcome.NOT_ENROLLED, \"Your voice is not enrolled yet.\")\n",
   "            return out(Outcome.NOT_ENROLLED, \"I don't recognise that voice.\")     # Part 24: same words as a stranger's voice\n"],
]);

editPairs("pc/app/interpreter/__main__.py", "Part 24", [
  ["                    print(f\"  {o.kind.value.upper()}: {o.hint}{extra}\")\n",
   "                    label = \"UNRECOGNISED\" if o.kind in (Outcome.REJECTED, Outcome.NOT_ENROLLED) else o.kind.value.upper()     # Part 24\n" +
   "                    print(f\"  {label}: {o.hint}{extra}\")\n"],
]);

// ================================================================ the dashboard text (rebuild the page afterwards)
editPairs("pc/app/dashboard_frontend/src/format.js", "Part 24", [
  ["  not_enrolled: \"No voice enrolled yet\",\n", "  not_enrolled: \"Voice not recognised\", // Part 24: same words as a stranger's voice\n"],
]);
editPairs("pc/app/dashboard_frontend/src/pages/Overview.jsx", "Part 24", [
  ["  not_enrolled: \"No voice enrolled\",\n", "  not_enrolled: \"Voice not recognised\", // Part 24\n"],
]);
editPairs("pc/app/dashboard_frontend/src/voiceJob.js", "Part 24", [
  ["  if (s.band === \"not_enrolled\") return \"No voice enrolled\";\n", "  if (s.band === \"not_enrolled\") return \"Not recognised\"; // Part 24\n"],
]);
editPairs("pc/app/dashboard_frontend/tests/voiceJob.test.mjs", "Part 24", [
  ["  assert.equal(attemptText({ accepted: false, band: \"not_enrolled\" }), \"No voice enrolled\");\n",
   "  assert.equal(attemptText({ accepted: false, band: \"not_enrolled\" }), \"Not recognised\"); // Part 24\n"],
]);

// ================================================================ tests
write("pc/tests/test_patch24.py", `"""Part 24: an unrecognised voice is reported as unrecognised, also when nobody is enrolled."""
from pathlib import Path

from app.asr.chain import Outcome, VoiceInput
from app.verification import AttemptTracker, Band, VerificationResult


class _Cmd:
    class utterance:
        audio = None
        sample_rate = 16000


class _Verifier:
    def __init__(self, band):
        self.band = band

    def verify_utterance(self, utt):
        return VerificationResult(self.band, None if self.band is Band.NOT_ENROLLED else 0.1, None)


def _hint(band):
    return VoiceInput(_Verifier(band), AttemptTracker(3, count_not_enrolled=True), None, []).process(_Cmd()).hint


def test_nobody_enrolled_says_unrecognised_not_enrolled():
    hint = _hint(Band.NOT_ENROLLED)
    assert hint == "I don't recognise that voice."
    assert "enrol" not in hint.lower()


def test_it_is_the_same_sentence_as_for_a_stranger():
    assert _hint(Band.NOT_ENROLLED) == _hint(Band.FAILED)


def test_the_outcomes_and_the_lock_are_unchanged():
    vi = VoiceInput(_Verifier(Band.NOT_ENROLLED), AttemptTracker(3, count_not_enrolled=True), None, [])
    kinds = [vi.process(_Cmd()).kind for _ in range(4)]
    assert kinds == [Outcome.NOT_ENROLLED, Outcome.NOT_ENROLLED, Outcome.LOCKED, Outcome.LOCKED]


def test_the_console_prints_unrecognised_for_both():
    src = (Path(__file__).resolve().parents[1] / "app" / "interpreter" / "__main__.py").read_text(encoding="utf-8")
    assert "UNRECOGNISED" in src and "Outcome.REJECTED, Outcome.NOT_ENROLLED" in src
`);

// ================================================================ docs
write("docs/PART24.md", `# Part 24 - "unrecognised voice" wording

When a voice is not accepted, Cole now says the same thing whether nobody is enrolled or a stranger spoke.

| Where | Before | Now |
|---|---|---|
| Voice loop console, nobody enrolled | \`NOT_ENROLLED: Your voice is not enrolled yet.\` | \`UNRECOGNISED: I don't recognise that voice.\` |
| Voice loop console, a stranger | \`REJECTED: I don't recognise that voice.\` | \`UNRECOGNISED: I don't recognise that voice.\` |
| Dashboard activity feed / Overview "last voice check" | "No voice enrolled (yet)" | "Voice not recognised" |
| Dashboard recognition-test line | "No voice enrolled" | "Not recognised" |

Nothing else changes: an unrecognised voice still beeps once, three in a row still lock Cole (also with nobody enrolled), and
only the admin password unlocks.

Kept on purpose, because they are set-up messages and not a voice being rejected: the start-up line
"No voiceprint enrolled: ...", the "voiceprint deleted" note, and "No voice is enrolled yet. Enrol first." on the Test button.

## After applying

\`\`\`
cd pc/app/dashboard_frontend
npm run build
\`\`\`
Then restart \`python -m app.dashboard_backend\` and \`python -m app.interpreter listen\`.
`);
addAfterLine("docs/PROGRESS.md", "| 24 ", [/^\| 23 .*$/m, /^\| 22 .*$/m, /^\| 21 .*$/m], () =>
  ["| 24   | PC: \"unrecognised voice\" wording instead of \"not enrolled\" | Applied (docs/PART24.md; rebuild the page: npm run build) |"]);

console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warned ? "\nSome edits were skipped: see the WARN lines above." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n  cd pc\n  pytest -q tests/test_patch24.py tests/test_patch20.py tests/test_asr.py\n" +
  "  cd app\\dashboard_frontend\n  npm test\n  npm run build\n  cd ..\\..\n" +
  "  (restart BOTH:  python -m app.dashboard_backend   and   python -m app.interpreter listen)\n");
