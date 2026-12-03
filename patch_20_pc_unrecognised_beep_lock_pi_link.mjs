#!/usr/bin/env node
/**
 * Hey Cole - Patch 20: unrecognised voice -> buzzer beep + lock, steadier Pi link, bigger .gitignore.
 *
 * 1. Unrecognised voice = the Pi buzzer beeps (REJECTED, NOT_ENROLLED: one beep; LOCKED: repeated beeps).
 * 2. 3 unrecognised voices in a row now LOCK, also when no voice is enrolled (before, "not enrolled" never counted,
 *    so a deleted voiceprint could never lock). Unclear audio (too short / quiet) still never counts.
 *    Unlock: admin password (dashboard / python -m app.credentials) or the owner's voice being recognised.
 * 3. "Pi link: CONNECTED -> PI_UNREACHABLE -> CONNECTED ..." flapping. Cause: the PC kept an HTTP connection open
 *    between the 5 s dashboard probes, the Pi's web server closes idle connections after ~5 s, and a probe on the
 *    just-closed connection counted as "Pi down". Fix: no connection reuse (every request opens a fresh one),
 *    each probe tries twice with a longer timeout (4 s), and a CONNECTED link only drops after 2 failed probes in a row.
 *    A failed hardware COMMAND still marks the Pi unreachable straight away.
 * 4. .gitignore: model / voice-sample files (all .onnx files, the data/voice_samples folders).
 *
 * Usage (from the repo root):  node patch_20_pc_unrecognised_beep_lock_pi_link.mjs   [--dry-run]
 * Needs patches up to 19. Idempotent.
 */
import fs from "node:fs";
import path from "node:path";

const DRY = process.argv.includes("--dry-run");
const ROOT = process.cwd();
const p = (...a) => path.join(ROOT, ...a);
const log = (tag, msg) => console.log("  " + tag.padEnd(9) + " " + msg);

const readText = (f) => fs.readFileSync(f, "utf8").replace(/^﻿/, "");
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
// Add lines after the first line matching one of the regexes (tried in order).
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
// Append a block to the end of a file (created if missing).
function appendBlock(rel, marker, lines) {
  const file = p(rel);
  const cur = fs.existsSync(file) ? readText(file) : "";
  if (cur.includes(marker)) return log("same", rel + " (already patched)");
  const eol = cur ? eolOf(cur) : "\n";
  log(cur ? "update" : "create", rel);
  if (!DRY) fs.writeFileSync(file, cur + (cur && !/\n$/.test(cur) ? eol : "") + lines.join(eol) + eol);
}

if (!fs.existsSync(p("pc", "app", "interpreter", "__main__.py"))) {
  console.error("\nERROR: run this from the repo root (the folder that contains pc/ and pi/).");
  process.exit(1);
}
if (!fs.existsSync(p("pc", "app", "verification", "watch.py"))) {
  console.log("  NOTE      patch 19 (pc/app/verification/watch.py) is not applied here. This patch still works, but apply patch 19 too.");
}

// ================================================================ 2. lock also when nobody is enrolled
editPairs("pc/app/verification/verifier.py", "count_not_enrolled", [
  ["    def __init__(self, limit: int):\n        self.limit = limit\n",
   "    def __init__(self, limit: int, count_not_enrolled: bool = False):\n" +
   "        self.limit = limit\n" +
   "        # Part 20: with no voice enrolled every voice is unrecognised. The voice loop turns this on so that\n" +
   "        # `limit` unrecognised voices in a row lock Cole even then (default off keeps the old behaviour).\n" +
   "        self.count_not_enrolled = count_not_enrolled\n"],
  ["        elif result.band is Band.FAILED:\n",
   "        elif result.band is Band.FAILED or (self.count_not_enrolled and result.band is Band.NOT_ENROLLED):\n"],
]);

editPairs("pc/app/asr/chain.py", "Too many unrecognised voices", [
  ["        if r.band is Band.NOT_ENROLLED:\n            return out(Outcome.NOT_ENROLLED, \"Your voice is not enrolled yet.\")\n",
   "        if r.band is Band.NOT_ENROLLED:\n" +
   "            if locked:                                     # Part 20: counted like any unrecognised voice\n" +
   "                return out(Outcome.LOCKED, \"Too many unrecognised voices. I am locked.\")\n" +
   "            return out(Outcome.NOT_ENROLLED, \"Your voice is not enrolled yet.\")\n"],
]);

// ================================================================ 1 + 2. listen loop: count + beep
editPairs("pc/app/interpreter/__main__.py", "Part 20", [
  ["tracker = AttemptTracker(vcfg.consecutive_failures_to_lock)",
   "tracker = AttemptTracker(vcfg.consecutive_failures_to_lock, count_not_enrolled=True)   # Part 20"],
  ["                    print(f\"  {o.kind.value.upper()}: {o.hint}{extra}\")\n",
   "                    print(f\"  {o.kind.value.upper()}: {o.hint}{extra}\")\n" +
   "                    if o.kind in (Outcome.REJECTED, Outcome.NOT_ENROLLED, Outcome.LOCKED):\n" +
   "                        # Part 20: beep the Pi buzzer so you can hear that this voice was not recognised\n" +
   "                        beep = \"repeated_beep\" if o.kind is Outcome.LOCKED else \"beep\"\n" +
   "                        if client is None:\n" +
   "                            print(f\"  (dry run: the buzzer would {beep.replace('_', ' ')})\")\n" +
   "                        else:\n" +
   "                            try:\n" +
   "                                bres = loop.run_until_complete(client.send({\"device\": \"buzzer\", \"action\": beep}))\n" +
   "                                if not bres.ok:\n" +
   "                                    print(f\"  (buzzer not sounded: {bres.message})\")\n" +
   "                            except Exception as exc:\n" +
   "                                print(f\"  (buzzer not sounded: {exc})\")\n"],
]);

// ================================================================ 3. steadier Pi link
editPairs("pc/app/hardware_client/client.py", "probe_failures_before_down", [
  ["        transport: Optional[httpx.AsyncBaseTransport] = None,\n    ):\n",
   "        transport: Optional[httpx.AsyncBaseTransport] = None,\n" +
   "        probe_timeout_seconds: Optional[float] = None,   # Part 20: /health may wait longer than a command\n" +
   "        probe_attempts: int = 1,                         # Part 20: tries per /health probe\n" +
   "        probe_failures_before_down: int = 1,             # Part 20: failed probes in a row before CONNECTED drops\n" +
   "    ):\n"],
  ["            headers=headers,\n            transport=transport,\n        )\n",
   "            headers=headers,\n            transport=transport,\n" +
   "            limits=httpx.Limits(max_keepalive_connections=0),   # Part 20: never reuse a connection the Pi may have just closed\n" +
   "        )\n" +
   "        self._probe_kw = {\"timeout\": probe_timeout_seconds} if probe_timeout_seconds else {}\n" +
   "        self._probe_attempts = max(1, int(probe_attempts))\n" +
   "        self._down_after = max(1, int(probe_failures_before_down))\n" +
   "        self._probe_failures = 0\n"],
  ["        old, self._state = self._state, new\n",
   "        old, self._state = self._state, new\n        if new == LinkState.CONNECTED:\n            self._probe_failures = 0\n"],
  ["        self._last_probe = time.monotonic()\n" +
   "        try:\n" +
   "            resp = await self._http.get(\"/health\")\n" +
   "        except httpx.HTTPError:\n" +
   "            self._set_state(LinkState.PI_UNREACHABLE)\n" +
   "            return False\n" +
   "        if resp.status_code == 200:\n",
   "        self._last_probe = time.monotonic()\n" +
   "        resp = None\n" +
   "        for attempt in range(1, self._probe_attempts + 1):\n" +
   "            try:\n" +
   "                resp = await self._http.get(\"/health\", **self._probe_kw)\n" +
   "                break\n" +
   "            except httpx.HTTPError:\n" +
   "                if attempt < self._probe_attempts:\n" +
   "                    await asyncio.sleep(self._backoff)\n" +
   "        if resp is None:\n" +
   "            # A CONNECTED link only drops after several failed probes in a row; one lost packet is not an outage.\n" +
   "            self._probe_failures += 1\n" +
   "            if self._state != LinkState.CONNECTED or self._probe_failures >= self._down_after:\n" +
   "                self._set_state(LinkState.PI_UNREACHABLE)\n" +
   "            return False\n" +
   "        if resp.status_code == 200:\n"],
  ["        api_token=os.environ.get(\"PI_API_TOKEN\", \"\"),\n    )\n",
   "        api_token=os.environ.get(\"PI_API_TOKEN\", \"\"),\n" +
   "        probe_timeout_seconds=float(cfg.get(\"probe_timeout_seconds\", 4.0)),\n" +
   "        probe_attempts=int(cfg.get(\"probe_attempts\", 2)),\n" +
   "        probe_failures_before_down=int(cfg.get(\"probe_failures_before_down\", 2)),\n" +
   "    )\n"],
]);

// ================================================================ tests
write("pc/tests/test_patch20.py", `import httpx

from app.asr.chain import Outcome, VoiceInput
from app.hardware_client import HardwareClient, LinkState
from app.verification import AttemptTracker, Band, VerificationResult


# ---------------------------------------------------------------- lock counts "not enrolled" too
def test_tracker_default_still_ignores_not_enrolled():
    t = AttemptTracker(3)
    for _ in range(5):
        t.record(VerificationResult(Band.NOT_ENROLLED, None, None))
    assert not t.locked


def test_three_unrecognised_voices_lock_even_when_nobody_is_enrolled():
    t = AttemptTracker(3, count_not_enrolled=True)
    for i in range(3):
        assert t.record(VerificationResult(Band.NOT_ENROLLED, None, None)) is (i == 2)
    assert t.locked
    t.record(VerificationResult(Band.VERY_LOW, None, None))        # unclear audio never counts
    assert t.consecutive_failures == 3
    t.reset()
    assert not t.locked


class _Cmd:
    class utterance:
        audio = None
        sample_rate = 16000


class _Verifier:
    def __init__(self, band):
        self.band = band

    def verify_utterance(self, utt):
        return VerificationResult(self.band, None if self.band is Band.NOT_ENROLLED else 0.1, None)


def test_voice_loop_reports_locked_on_the_third_unrecognised_voice():
    vi = VoiceInput(_Verifier(Band.NOT_ENROLLED), AttemptTracker(3, count_not_enrolled=True), None, [])
    kinds = [vi.process(_Cmd()).kind for _ in range(4)]
    assert kinds == [Outcome.NOT_ENROLLED, Outcome.NOT_ENROLLED, Outcome.LOCKED, Outcome.LOCKED]


def test_voice_loop_locks_on_a_clear_stranger_voice_too():
    vi = VoiceInput(_Verifier(Band.FAILED), AttemptTracker(3), None, [])
    kinds = [vi.process(_Cmd()).kind for _ in range(3)]
    assert kinds == [Outcome.REJECTED, Outcome.REJECTED, Outcome.LOCKED]


# ---------------------------------------------------------------- steadier Pi link
def _client(handler, **kw):
    return HardwareClient("pi.test", transport=httpx.MockTransport(handler), backoff_seconds=0, **kw)


async def test_probe_retries_once_so_a_closed_connection_is_not_an_outage():
    n = {"i": 0}

    def h(req):
        n["i"] += 1
        if n["i"] == 1:
            raise httpx.ReadError("connection closed by the Pi")
        return httpx.Response(200, json={"status": "ok"})

    changes = []
    async with _client(h, probe_attempts=2) as c:
        c.on_state_change(lambda o, new: changes.append(new))
        assert await c.health() is True
    assert changes == [LinkState.CONNECTED]                          # never PI_UNREACHABLE


async def test_connected_link_survives_one_failed_probe_but_not_two():
    up = {"v": True}

    def h(req):
        if not up["v"]:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json={"status": "ok"})

    async with _client(h, probe_failures_before_down=2) as c:
        assert await c.health() is True and c.link_state == LinkState.CONNECTED
        up["v"] = False
        assert await c.health() is False and c.link_state == LinkState.CONNECTED     # one blip: still connected
        assert await c.health() is False and c.link_state == LinkState.PI_UNREACHABLE  # two in a row: down
        up["v"] = True
        assert await c.health() is True and c.link_state == LinkState.CONNECTED


async def test_defaults_are_unchanged_one_failed_probe_means_unreachable():
    def h(req):
        raise httpx.ConnectError("down")

    async with _client(h) as c:
        assert await c.health() is False and c.link_state == LinkState.PI_UNREACHABLE


async def test_a_failed_command_still_marks_the_pi_unreachable_at_once():
    def h(req):
        raise httpx.ConnectError("down")

    async with _client(h, retry_attempts=1, probe_failures_before_down=5) as c:
        r = await c.send({"device": "buzzer", "action": "beep"})
    assert not r.ok and r.link_state == LinkState.PI_UNREACHABLE
`);

// ================================================================ 4. .gitignore
appendBlock(".gitignore", "voice_samples", [
  "",
  "# Large model / voice-sample files (GitHub rejects files over 100 MB). Keep them on disk, not in git.",
  "data/voice_samples/",
  "data/voice_samples2/",
  "pc/data/voice_samples/",
  "pc/data/voice_samples2/",
  "*.onnx",
  "*.pth",
  "*.pt",
  "*.ckpt",
  "*.safetensors",
  "*.gguf",
]);

// ================================================================ docs
write("docs/PART20.md", `# Part 20 - unrecognised voice beeps and locks, steadier Pi link

## Unrecognised voice

- Every unrecognised voice sounds the Pi buzzer: **one beep** (not the owner, or nobody enrolled), **repeated beeps** once locked.
  Unclear audio (too short, quiet, distorted) is a "try again": no beep, no count.
- **3 unrecognised voices in a row lock Cole** (\`verification.consecutive_failures_to_lock\`), also when no voice is enrolled.
  While locked, voice commands are refused and hold-to-talk is off.
- Unlock: the admin password (dashboard, or \`python -m app.credentials\`), or the owner's voice being recognised.
- If the Pi is unreachable the beep cannot sound; the line \`(buzzer not sounded: ...)\` is printed instead.
- \`listen --dry-run\` prints \`(dry run: the buzzer would beep)\`.

## Pi link flapping (CONNECTED <-> PI_UNREACHABLE)

The PC kept one HTTP connection open between the dashboard's 5-second probes. The Pi's web server closes idle connections
after about 5 seconds, so a probe that landed on the just-closed connection failed and was reported as "Pi down"; the next
probe used a fresh connection and worked. Fixed in \`app/hardware_client/client.py\`:

- every request opens a fresh connection (no reuse);
- a \`/health\` probe tries twice and waits up to 4 s (\`pi_connection.probe_timeout_seconds\`, \`probe_attempts\`);
- a CONNECTED link only drops after 2 failed probes in a row (\`pi_connection.probe_failures_before_down\`);
- a failed hardware **command** still marks the Pi unreachable immediately.

All three keys are optional in \`pc/config/system.yaml\` under \`pi_connection:\`.
If it still drops now and then, it is the Pi's Wi-Fi going to sleep. On the Pi: \`sudo iw dev wlan0 set power_save off\`
(to keep it: NetworkManager \`wifi.powersave = 2\`), or use an Ethernet cable.

## Large files and git

\`.gitignore\` now skips \`*.onnx\`, \`data/voice_samples*/\` and other model files. A .gitignore does not remove files that are
already committed; see the commands in the patch output.
`);
addAfterLine("docs/PROGRESS.md", "| 20 ", [/^\| 19 .*$/m, /^\| 18 .*$/m], () =>
  ["| 20   | PC: beep on unrecognised voice, lock after 3 (even if not enrolled), steadier Pi link, .gitignore | Applied (docs/PART20.md) |"]);

console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warned ? "\nSome edits were skipped: see the WARN lines above." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n" +
  "  cd pc\n  pytest -q tests/test_patch20.py tests/test_hardware_client.py tests/test_verification.py\n" +
  "  (restart BOTH:  python -m app.dashboard_backend   and   python -m app.interpreter listen)\n\n" +
  "Fix the rejected git push (the big files are already in your local commit; .gitignore alone cannot remove them):\n" +
  "  cd ..\n" +
  "  git reset --soft origin/main\n" +
  "  git rm -r --cached --ignore-unmatch data/voice_samples data/voice_samples2 pc/data/voice_samples pc/data/voice_samples2\n" +
  "  git add -A\n" +
  "  git status            (no .onnx files should be listed)\n" +
  "  git commit -m \"Update Hey Cole\"\n" +
  "  git push\n" +
  "  (your files stay on disk; only git stops tracking them)\n");
