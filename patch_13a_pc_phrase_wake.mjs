#!/usr/bin/env node
/**
 * Hey Cole - Patch 13a: wake by the spoken phrase "Hey Cole" (no trained wake-word model needed)
 *
 * Until hey_cole.onnx is trained, the wake-word model only knows "hey jarvis". This adds a second wake mode that
 * recognises "Hey Cole" from the speech-to-text transcript. With wakeword.mode: auto (set here), the trained
 * model is used automatically as soon as pc/data/wakeword/hey_cole.onnx exists.
 *
 * Usage (from the repo root, the folder containing pi/, pc/ and docs/):
 *     node patch_13a_pc_phrase_wake.mjs            apply
 *     node patch_13a_pc_phrase_wake.mjs --dry-run  preview
 *
 * Idempotent. Requires patches 05 and 09c. Adds pc/app/wakeword/phrase_gate.py, pc/tests/test_phrase_gate.py and
 * docs/PART13A.md, replaces pc/app/wakeword/__init__.py, and makes small edits to pc/app/wakeword/config.py,
 * pc/app/wakeword/__main__.py, pc/app/interpreter/__main__.py, pc/config/system.yaml and docs/PROGRESS.md.
 * Read docs/PART13A.md first: in phrase mode all detected speech is transcribed before the speaker check.
 */
import fs from "node:fs";
import path from "node:path";

const DRY = process.argv.includes("--dry-run");
const ROOT = process.cwd();
const FILES = {
 "pc/app/wakeword/phrase_gate.py": "\"\"\"Wake by phrase: \"Hey Cole\" recognised from the transcript, no trained model needed (Part 13a).\n\nopenWakeWord can only hear the phrase it was trained on. Until a hey_cole.onnx exists, this gate listens\nthe other way round: every utterance the microphone pipeline cuts out is transcribed (speech-to-text),\nand only an utterance that STARTS with the wake phrase (\"hey cole\", \"ok cole\", \"cole, ...\") is passed on.\n\n    \"Hey Cole, turn on the red light\"   one breath  -> delivered at once\n    \"Hey Cole\" ... pause ... \"turn on\"  armed for listen_window_seconds, the next utterance is delivered\n\nIt hands the rest of the voice loop the same CommandUtterance the model-based WakeGate does.\n\nPRIVACY: unlike the model gate, this one turns EVERY detected utterance (anyone's voice, before the speaker\ncheck) into text. That text lives in memory only for the phrase check: it is never saved, never sent to the\ndashboard and never printed unless you set wakeword.phrase_debug. Utterances that do not start with the phrase\nare dropped. Once hey_cole.onnx exists, mode \"auto\" switches back to the model gate (no transcription).\n\"\"\"\nfrom __future__ import annotations\n\nimport logging\nimport re\nimport threading\nimport time\nfrom typing import Callable, Iterable, Optional\n\nfrom .detector import WakeEvent\nfrom .gate import CommandUtterance\n\nlog = logging.getLogger(\"heycole.wakeword\")\n\n\ndef match_wake_phrase(text: str, names: Iterable[str]) -> Optional[str]:\n    \"\"\"If `text` starts with the wake phrase, return what follows it (\"\" if nothing). Otherwise None.\"\"\"\n    from ..asr.wake_phrase import strip_wake_phrase      # imported here so `import app.wakeword` stays light\n    clean = (text or \"\").strip()\n    if not clean:\n        return None\n    rest = strip_wake_phrase(clean, names)\n    return rest if rest != clean else None\n\n\nclass PhraseGate:\n    def __init__(self, pipeline, transcriber, audio_cfg, cfg, names: Iterable[str],\n                 on_wake: Optional[Callable[[WakeEvent], None]] = None,\n                 on_state: Optional[Callable[[str], None]] = None,\n                 on_ignored: Optional[Callable[[str], None]] = None):\n        self._pipe = pipeline\n        self._tr = transcriber\n        self._cfg = cfg\n        self._names = list(names)\n        self._frame_s = audio_cfg.frame_ms / 1000\n        self._lock = threading.Lock()\n        self._armed_until = -1\n        self._armed_wake: Optional[WakeEvent] = None\n        self.on_wake = on_wake\n        self.on_state = on_state          # \"idle\" | \"awaiting_command\"\n        self.on_ignored = on_ignored      # called with the text of an utterance that was not for Cole (debug only)\n        self.ignored_utterances = 0\n        pipeline.add_reset_hook(self.reset)\n\n    def reset(self) -> None:\n        with self._lock:\n            self._set_armed(None)\n\n    def _set_armed(self, until_frame: Optional[int], wake: Optional[WakeEvent] = None) -> None:\n        was = self._armed_until >= 0\n        self._armed_until = -1 if until_frame is None else until_frame\n        self._armed_wake = wake if until_frame is not None else None\n        if (until_frame is not None) != was and self.on_state:\n            self.on_state(\"awaiting_command\" if until_frame is not None else \"idle\")\n\n    def _expire(self) -> None:\n        now = self._pipe.segmenter.frames_seen\n        with self._lock:\n            if self._armed_until >= 0 and now > self._armed_until:\n                self._set_armed(None)\n\n    def _ignore(self, text: str = \"\") -> None:\n        self.ignored_utterances += 1\n        if self.on_ignored and text:\n            try:\n                self.on_ignored(text)\n            except Exception:\n                pass\n\n    def _judge(self, utt) -> Optional[CommandUtterance]:\n        with self._lock:\n            if self._armed_until >= 0 and utt.start_frame <= self._armed_until:\n                wake = self._armed_wake\n                self._set_armed(None)\n                return CommandUtterance(utt, wake, followup=True, seconds_after_wake=0.0)\n        if utt.duration_s > self._cfg.phrase_max_utterance_seconds:\n            self._ignore()                       # a wake phrase plus a command is short: skip long speech unread\n            return None\n        tr = self._tr.transcribe(utt.audio, utt.sample_rate)      # slow part: outside the lock\n        rest = match_wake_phrase(tr.text, self._names) if tr.ok else None\n        if rest is None:\n            self._ignore(tr.text if tr.ok else \"\")\n            return None\n        wake = WakeEvent(score=1.0, frame=utt.start_frame, model=f\"phrase:{self._cfg.phrase}\")\n        log.info(\"Wake phrase heard\")\n        if self.on_wake:\n            self.on_wake(wake)\n        if re.search(r\"\\w\", rest):\n            # wake_offset_s stays 0: there is no timing to cut the audio at, so the voice chain transcribes\n            # the whole utterance and removes the wake phrase from the TEXT (asr.wake_phrase_names).\n            return CommandUtterance(utt, wake, followup=False, seconds_after_wake=utt.duration_s)\n        until = utt.end_frame + int(self._cfg.listen_window_seconds / self._frame_s)\n        with self._lock:\n            self._set_armed(until, wake)\n        return None\n\n    def get_command(self, timeout: Optional[float] = None) -> Optional[CommandUtterance]:\n        deadline = None if timeout is None else time.monotonic() + timeout\n        while True:\n            self._expire()\n            remaining = 0.25 if deadline is None else min(0.25, deadline - time.monotonic())\n            if remaining <= 0:\n                return None\n            utt = self._pipe.get_utterance(timeout=remaining)\n            if utt is None:\n                continue\n            cmd = self._judge(utt)\n            if cmd:\n                return cmd\n",
 "pc/app/wakeword/__init__.py": "\"\"\"Wake-word detection and gating (Parts 5 and 13a).\n\n    from app.wakeword import WakeWordDetector, WakeGate, load_wakeword_config\n\n    pipe = AudioPipeline(load_audio_config())\n    gate = WakeGate(pipe, WakeWordDetector.from_config(load_wakeword_config()), cfg)\n    pipe.start()\n    cmd = gate.get_command(timeout=30)     # CommandUtterance after \"Hey Cole ...\"\n\nWithout a trained hey_cole.onnx, PhraseGate (Part 13a) recognises \"Hey Cole\" from the transcript instead.\n`effective_mode(cfg)` says which of the two to use (\"model\" or \"phrase\").\n\nTest from PowerShell (inside pc\\\\):\n    python -m app.wakeword download\n    python -m app.wakeword status\n    python -m app.wakeword test\n    python -m app.wakeword gate-test\n\"\"\"\nfrom .config import WakeWordConfig, WakeModelMissing, effective_mode, load_wakeword_config, phrase_description\nfrom .detector import WakeEvent, WakeWordDetector\nfrom .gate import CommandUtterance, WakeGate\nfrom .phrase_gate import PhraseGate, match_wake_phrase\n\n__all__ = [\n    \"CommandUtterance\", \"PhraseGate\", \"WakeEvent\", \"WakeGate\", \"WakeModelMissing\",\n    \"WakeWordConfig\", \"WakeWordDetector\", \"effective_mode\", \"load_wakeword_config\",\n    \"match_wake_phrase\", \"phrase_description\",\n]\n",
 "pc/tests/test_phrase_gate.py": "\"\"\"Part 13a: waking Cole by the spoken phrase (speech-to-text) instead of a trained wake-word model.\"\"\"\nimport types\n\nimport numpy as np\nimport pytest\n\nfrom app.asr import ASRConfig, Outcome, Transcriber, Transcript, VoiceInput\nfrom app.audio import AudioPipeline, EnergyVad\nfrom app.audio.capture import MicStream\nfrom app.verification import AttemptTracker, Band\nfrom app.wakeword import PhraseGate, WakeWordConfig, effective_mode, load_wakeword_config, match_wake_phrase\nfrom app.wakeword.config import WakeConfigError, phrase_description\nfrom tests.test_asr import CFG, NAMES, FakeBackend, FakeVerifier, seg\nfrom tests.test_wakeword import ACFG, FakeStream, silence, speech\n\nCMD_NAMES = [\"cole\", \"coal\", \"kohl\", \"col\", \"jarvis\"]\n\n\n# ---------------- phrase matching (text only) ----------------\ndef test_match_wake_phrase_returns_what_follows():\n    cases = {\n        \"Hey Cole, turn on the red light.\": \"turn on the red light.\",\n        \"hey cole turn on the red light\": \"turn on the red light\",\n        \"Hey, Cole. Lights off\": \"Lights off\",\n        \"Okay Cole lights off\": \"lights off\",\n        \"Cole, stop\": \"stop\",\n        \"Hey Coal.\": \"\",\n        \"Hey Kohl\": \"\",\n        \"hey jarvis blink the yellow one\": \"blink the yellow one\",\n    }\n    for text, rest in cases.items():\n        assert match_wake_phrase(text, CMD_NAMES) == rest, text\n\n\ndef test_match_wake_phrase_ignores_everything_else():\n    for text in [\"turn on the red light\", \"\", \"   \", None, \"I told Cole about it\", \"Hey Colette, hi\",\n                 \"what a cold day\", \"the coal mine\"]:\n        assert match_wake_phrase(text, CMD_NAMES) is None, text\n\n\n# ---------------- config ----------------\ndef test_config_mode_defaults_to_model_and_is_validated(tmp_path):\n    assert WakeWordConfig().mode == \"model\"                       # old behaviour unless system.yaml says otherwise\n    p = tmp_path / \"s.yaml\"\n    for body in [\"wakeword:\\n  mode: loud\\n\", \"wakeword:\\n  phrase_max_utterance_seconds: 0\\n\"]:\n        p.write_text(body)\n        with pytest.raises(WakeConfigError):\n            load_wakeword_config(p)\n    p.write_text(\"wakeword:\\n  mode: phrase\\n  phrase_debug: true\\n  phrase_max_utterance_seconds: 6\\n\")\n    c = load_wakeword_config(p)\n    assert (c.mode, c.phrase_debug, c.phrase_max_utterance_seconds) == (\"phrase\", True, 6.0)\n\n\ndef test_repo_system_yaml_uses_auto():\n    assert load_wakeword_config().mode == \"auto\"\n\n\ndef test_effective_mode_auto_switches_to_the_model_once_it_exists(tmp_path):\n    model = tmp_path / \"hey_cole.onnx\"\n    auto = WakeWordConfig(model_path=str(model), mode=\"auto\")\n    assert effective_mode(auto) == \"phrase\"                       # no model file yet\n    model.write_bytes(b\"x\")\n    assert effective_mode(auto) == \"model\"                        # trained model found\n    assert effective_mode(WakeWordConfig(model_path=str(model), mode=\"phrase\")) == \"phrase\"\n    assert effective_mode(WakeWordConfig(model_path=str(tmp_path / \"none.onnx\"), mode=\"model\")) == \"model\"\n    assert \"hey cole\" in phrase_description(auto)\n\n\n# ---------------- the gate, through the real pipeline ----------------\nclass FakeTranscriber:\n    \"\"\"Returns the scripted texts in order ('' = nothing usable); counts how many utterances were transcribed.\"\"\"\n\n    def __init__(self, *texts):\n        self.texts, self.calls = list(texts), 0\n\n    def transcribe(self, audio, rate):\n        self.calls += 1\n        t = self.texts.pop(0) if self.texts else \"\"\n        return Transcript(t, bool(t), \"ok\" if t else \"no_speech\", len(audio) / rate, 0.0)\n\n\nclass Rig:\n    def __init__(self, transcriber, **wcfg):\n        self.mic = MicStream(ACFG, stream_factory=lambda **k: FakeStream())\n        self.pipe = AudioPipeline(ACFG, vad=EnergyVad(ACFG), mic=self.mic, speaker=None)\n        self.tr = transcriber\n        self.wakes, self.states, self.ignored = [], [], []\n        self.gate = PhraseGate(self.pipe, transcriber, ACFG, WakeWordConfig(**wcfg), CMD_NAMES,\n                               on_wake=self.wakes.append, on_state=self.states.append, on_ignored=self.ignored.append)\n        self.pipe.start()\n\n    def push(self, frames):\n        for f in frames:\n            self.mic._callback(f.reshape(-1, 1), ACFG.frame_samples, None, None)\n\n    def stop(self):\n        self.pipe.stop()\n\n\ndef test_wake_phrase_and_command_in_one_breath():\n    r = Rig(FakeTranscriber(\"Hey Cole, turn on the red light.\"))\n    r.push(silence(10) + speech(40) + silence(40))\n    c = r.gate.get_command(timeout=3)\n    r.stop()\n    assert c is not None and c.followup is False and c.wake_offset_s == 0.0\n    assert c.seconds_after_wake >= 0.6 and len(r.wakes) == 1 and r.wakes[0].score == 1.0\n    assert r.wakes[0].model == \"phrase:hey cole\"\n\n\ndef test_speech_without_the_phrase_is_dropped():\n    r = Rig(FakeTranscriber(\"turn on the red light\"))\n    r.push(silence(5) + speech(30) + silence(40))\n    assert r.gate.get_command(timeout=1.0) is None\n    r.stop()\n    assert r.gate.ignored_utterances == 1 and r.wakes == []\n    assert r.ignored == [\"turn on the red light\"]                 # only reported because on_ignored was given\n\n\ndef test_unusable_audio_is_dropped_quietly():\n    r = Rig(FakeTranscriber(\"\"))\n    r.push(silence(5) + speech(30) + silence(40))\n    assert r.gate.get_command(timeout=1.0) is None\n    r.stop()\n    assert r.gate.ignored_utterances == 1 and r.ignored == []\n\n\ndef test_phrase_alone_then_followup_is_not_transcribed_again():\n    t = FakeTranscriber(\"Hey Cole.\")\n    r = Rig(t)\n    r.push(silence(5) + speech(14) + silence(40))\n    assert r.gate.get_command(timeout=1.0) is None\n    assert r.states == [\"awaiting_command\"] and len(r.wakes) == 1\n    r.push(silence(5) + speech(30) + silence(40))\n    c = r.gate.get_command(timeout=3)\n    r.stop()\n    assert c is not None and c.followup is True and c.wake is r.wakes[0]\n    assert r.states == [\"awaiting_command\", \"idle\"]\n    assert t.calls == 1                                           # the follow-up is left for the voice chain\n\n\ndef test_followup_window_expires():\n    t = FakeTranscriber(\"Hey Cole.\", \"turn on the red light\")\n    r = Rig(t, listen_window_seconds=1.0)\n    r.push(silence(5) + speech(14) + silence(40))\n    assert r.gate.get_command(timeout=1.0) is None\n    r.push(silence(60))\n    assert r.gate.get_command(timeout=1.0) is None\n    assert r.states[-1] == \"idle\"\n    r.push(speech(30) + silence(40))                              # too late: needs the phrase again\n    assert r.gate.get_command(timeout=1.0) is None\n    r.stop()\n    assert r.gate.ignored_utterances == 1\n\n\ndef test_long_speech_is_skipped_without_transcribing():\n    t = FakeTranscriber(\"Hey Cole, turn on the red light.\")\n    r = Rig(t, phrase_max_utterance_seconds=0.5)\n    r.push(silence(5) + speech(40) + silence(40))                 # about 1.3 s\n    assert r.gate.get_command(timeout=1.0) is None\n    r.stop()\n    assert t.calls == 0 and r.gate.ignored_utterances == 1\n\n\ndef test_reset_clears_the_armed_state():\n    r = Rig(FakeTranscriber(\"Hey Cole.\"))\n    r.push(silence(5) + speech(14) + silence(40))\n    r.gate.get_command(timeout=1.0)\n    assert r.states == [\"awaiting_command\"]\n    r.gate.reset()\n    r.stop()\n    assert r.states[-1] == \"idle\"\n\n\ndef test_a_failing_on_ignored_callback_cannot_break_the_gate():\n    r = Rig(FakeTranscriber(\"hello there\"))\n    r.gate.on_ignored = lambda text: 1 / 0\n    r.push(silence(5) + speech(30) + silence(40))\n    assert r.gate.get_command(timeout=1.0) is None\n    r.stop()\n    assert r.gate.ignored_utterances == 1\n\n\n# ---------------- through the voice chain ----------------\ndef test_voice_chain_removes_the_phrase_from_the_text_when_there_is_no_timing():\n    a = (np.random.default_rng(1).standard_normal(16000 * 2) * 3000).astype(np.int16)\n    utt = types.SimpleNamespace(audio=a, sample_rate=16000, duration_s=2.0)\n    cmd = types.SimpleNamespace(utterance=utt, followup=False, wake_offset_s=0.0)\n    b = FakeBackend([seg(\"Hey Cole, turn on the red light.\")])\n    vi = VoiceInput(FakeVerifier([Band.ACCEPTED]), AttemptTracker(3), Transcriber(CFG, b), NAMES)\n    o = vi.process(cmd)\n    assert o.kind is Outcome.COMMAND and o.text == \"turn on the red light.\" and o.cut_s == 0.0\n    assert len(b.last_audio) == len(a)                            # nothing was cut: no wake timing exists\n",
 "docs/PART13A.md": "# Part 13a - \"Hey Cole\" without a trained model\n\nApplied by `patch_13a_pc_phrase_wake.mjs`.\n\n## Why\nopenWakeWord can only hear the phrase it was trained on. There is no ready-made \"hey cole\" model, so until\nyou train `hey_cole.onnx` (docs/WAKEWORD_TRAINING.md) Cole could only be woken with \"Hey Jarvis\".\n\n## What changed\nA second way to wake Cole: **by phrase**. Every utterance the microphone picks up is turned into text by the\nspeech model (Whisper). If the text starts with \"hey cole\" (or \"ok cole\", \"cole, ...\"), it counts as a wake.\nThe rest of the loop (speaker check, interpreter, Pi, spoken reply) is unchanged.\n\n`wakeword.mode` in `pc/config/system.yaml`:\n\n| mode | meaning |\n|---|---|\n| `auto` (set by this patch) | use the trained model if `pc\\data\\wakeword\\hey_cole.onnx` exists, otherwise wake by phrase |\n| `phrase` | always wake by phrase, even if a model file exists |\n| `model` | the old behaviour: only the model (the `hey_jarvis` placeholder until you train `hey_cole.onnx`) |\n\nSo when you train and copy in `hey_cole.onnx` later, `auto` switches to it by itself. Nothing to edit.\n\n## Trade-offs (read this)\n- **Privacy.** The model gate never turns speech into text before the speaker check. The phrase gate does:\n  anyone's speech that the microphone detects is transcribed in memory, to look for the phrase. The text is\n  not saved, not sent to the dashboard and not printed (unless `phrase_debug: true`). Utterances without the\n  phrase are dropped. The speaker check still decides who may give commands.\n- **Speed.** Each detected utterance costs one Whisper run before anything else happens, so the reply is\n  slower than with the model gate (not measured on your PC; `python -m app.asr listen` prints how long one\n  run takes). A command that starts with the phrase is transcribed a second time by the voice chain.\n- **CPU.** TV, other people talking or a long conversation near the mic keep Whisper busy. Speech longer\n  than `phrase_max_utterance_seconds` (default 10 s) is skipped without being transcribed.\n- **Spelling.** Whisper may write \"Cole\" as \"Coal\", \"Kohl\", \"Call\". The accepted spellings are\n  `asr.wake_phrase_names` in system.yaml. \"hey\" / \"hi\" / \"hello\" / \"ok\" / \"okay\" before the name are accepted.\n  The name alone only counts when followed by punctuation (\"Cole, turn on ...\").\n- **False wakes.** Anyone saying \"hey cole\" gets as far as the speaker check, like with the model.\n  A stranger saying it counts as one failed voice attempt towards the lockout, as before.\n\n## Try it (PowerShell, from the repo root)\n```powershell\nnode .\\patch_13a_pc_phrase_wake.mjs\ncd pc\npytest -q\npython -m app.wakeword status\npython -m app.interpreter listen --dry-run\n```\n`status` should say `PHRASE mode`. Then say \"Hey Cole, turn on the red light\" in one breath, and also\n\"Hey Cole\" ... pause ... \"turn on the red light\".\n\n## If it does not wake\nSet `phrase_debug: true` under `wakeword:` in system.yaml and restart `listen`. Every utterance that was\n**not** recognised as the wake phrase is printed, for example `(not the wake phrase) \"Hey Call, turn on...\"`.\nAdd the spelling Whisper used (here `call`) to `asr.wake_phrase_names`. Turn `phrase_debug` off again afterwards,\nbecause it prints what was said.\n\n## Not covered\n- `python -m app.wakeword test` and `gate-test` still use the model detector (the placeholder). They do not\n  test phrase mode; use `python -m app.interpreter listen --dry-run` for that.\n- `python -m app.asr listen` still uses the model gate.\n- The dashboard's wake-word card still reads \"Placeholder (hey_jarvis)\" while phrase mode is active.\n- Checked here with scripted transcripts, not with your voice and microphone.\n"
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

console.log("Patch 13a: wake by phrase" + (DRY ? "  [dry run]" : "") + "\n");

for (const [rel, content] of Object.entries(FILES)) write(rel, content);

editPairs("pc/app/wakeword/config.py", "effective_mode", [
  [
    "    min_command_after_wake_seconds: float = 0.6   # speech after the wake word needed to count as a command\n",
    "    min_command_after_wake_seconds: float = 0.6   # speech after the wake word needed to count as a command\n" +
    "    mode: str = \"model\"                     # model | phrase | auto (Part 13a). auto = model if hey_cole.onnx exists, else phrase\n" +
    "    phrase_max_utterance_seconds: float = 10.0   # phrase mode: longer speech is skipped without being transcribed\n" +
    "    phrase_debug: bool = False              # phrase mode: print what was heard when it was NOT the wake phrase\n",
  ],
  [
    "    if cfg.patience_chunks < 1:\n        raise WakeConfigError(\"wakeword.patience_chunks must be at least 1\")\n",
    "    if cfg.patience_chunks < 1:\n        raise WakeConfigError(\"wakeword.patience_chunks must be at least 1\")\n" +
    "    if cfg.mode not in (\"model\", \"phrase\", \"auto\"):\n        raise WakeConfigError(\"wakeword.mode must be 'model', 'phrase' or 'auto'\")\n" +
    "    if cfg.phrase_max_utterance_seconds <= 0:\n        raise WakeConfigError(\"wakeword.phrase_max_utterance_seconds must be positive\")\n",
  ],
  [
    "def model_file(cfg: WakeWordConfig) -> Optional[Path]:\n",
    "def effective_mode(cfg: WakeWordConfig) -> str:\n" +
    "    \"\"\"\"model\" or \"phrase\" (Part 13a). auto uses the trained model when its file exists, else the spoken phrase.\"\"\"\n" +
    "    if cfg.mode == \"auto\":\n        return \"model\" if model_file(cfg) else \"phrase\"\n" +
    "    return cfg.mode\n\n\n" +
    "def phrase_description(cfg: WakeWordConfig) -> str:\n" +
    "    return (f'PHRASE mode: listening for \"{cfg.phrase}\" by speech recognition (no wake-word model). '\n" +
    "            \"Train hey_cole.onnx to switch to the model - see docs/WAKEWORD_TRAINING.md\")\n\n\n" +
    "def model_file(cfg: WakeWordConfig) -> Optional[Path]:\n",
  ],
]);

editPairs("pc/app/wakeword/__main__.py", "effective_mode", [
  [
    "from .config import WakeModelMissing, load_wakeword_config, resolve_model\n",
    "from .config import WakeModelMissing, effective_mode, load_wakeword_config, phrase_description, resolve_model\n",
  ],
  [
    "def cmd_status(wcfg, a):\n    spec, placeholder, desc = resolve_model(wcfg)\n",
    "def cmd_status(wcfg, a):\n" +
    "    if effective_mode(wcfg) == \"phrase\":      # Part 13a: no trained model, so the phrase is recognised from speech-to-text\n" +
    "        print(f\"Mode      : {wcfg.mode}  ->  {phrase_description(wcfg)}\")\n" +
    "        print(\"Needs the speech model: python -m app.asr status\")\n" +
    "        return 0\n" +
    "    spec, placeholder, desc = resolve_model(wcfg)\n",
  ],
]);

editPairs("pc/app/interpreter/__main__.py", "PhraseGate", [
  [
    "    from ..wakeword import WakeGate, WakeWordDetector, load_wakeword_config\n",
    "    from ..wakeword import (PhraseGate, WakeGate, WakeWordDetector, effective_mode, load_wakeword_config,\n" +
    "                            phrase_description)\n",
  ],
  [
    "    det = WakeWordDetector.from_config(load_wakeword_config())\n",
    "    wcfg = load_wakeword_config()\n" +
    "    phrase_mode = effective_mode(wcfg) == \"phrase\"     # Part 13a: no hey_cole.onnx -> recognise the phrase from the transcript\n" +
    "    det = None if phrase_mode else WakeWordDetector.from_config(wcfg)\n",
  ],
  [
    "    gate = WakeGate(pipe, det, acfg, on_wake=on_wake)\n",
    "    if phrase_mode:\n" +
    "        gate = PhraseGate(pipe, transcriber, acfg, wcfg, scfg.wake_phrase_names, on_wake=on_wake,\n" +
    "                          on_ignored=((lambda t: print(f'  (not the wake phrase) \"{t}\"')) if wcfg.phrase_debug else None))\n" +
    "    else:\n" +
    "        gate = WakeGate(pipe, det, acfg, on_wake=on_wake)\n",
  ],
  [
    "    print(det.description)\n",
    "    print(phrase_description(wcfg) if phrase_mode else det.description)\n",
  ],
]);

addAfterLine("pc/config/system.yaml", "phrase_max_utterance_seconds", /^([ \t]*)min_command_after_wake_seconds:.*$/m, (i) => [
  i + "mode: auto                        # Part 13a: auto = use hey_cole.onnx if it exists, else recognise \"hey cole\" from speech-to-text",
  i + "                                  # model = only the trained model (hey_jarvis placeholder until trained); phrase = always speech-to-text",
  i + "phrase_max_utterance_seconds: 10.0   # phrase mode: longer speech is skipped without being transcribed",
  i + "phrase_debug: false               # phrase mode: print what was heard when it was not the wake phrase (tuning spellings)",
]);

addAfterLine("docs/PROGRESS.md", "13a", /^\| 12 .*$/m, () => [
  "| 13a  | PC: wake by phrase (\"Hey Cole\" without a trained model) | Applied (docs/PART13A.md; train hey_cole.onnx later and auto switches to it) |",
]);

console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warned ? "\nSome edits were skipped: see the WARN lines above." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n" +
  "  cd pc\n" +
  "  pytest -q\n" +
  "  python -m app.wakeword status                 # should say PHRASE mode\n" +
  "  python -m app.interpreter listen --dry-run    # say: \"hey cole, turn on the red light\"\n" +
  "Read docs/PART13A.md: in phrase mode all detected speech is transcribed (in memory) before the speaker check.\n");
