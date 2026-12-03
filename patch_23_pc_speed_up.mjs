#!/usr/bin/env node
/**
 * Hey Cole - Patch 23: speed. Faster start-up, faster voice check / enrolment, faster first replies.
 *
 * What was slow, and what this patch does about it:
 *
 *  1. The speaker model (ECAPA) ran on ONE CPU thread. The audio code calls torch.set_num_threads(1) for the tiny
 *     voice-activity model, and that setting also applied to the speaker model on the same thread. Every voice check and
 *     every enrolment sample paid for it. Now the speaker model sets its own thread count while it runs
 *     (verification.cpu_threads, 0 = automatic) and puts the old value back afterwards.
 *  2. Whisper used the library default of 4 threads. asr.cpu_threads: 0 now means automatic (about half of your logical
 *     CPUs, 4 to 8). A number you set yourself is used as it is.
 *  3. The same Whisper model was loaded twice ("hey cole" listener and fast command model are both "base"), and the
 *     dashboard re-loaded the speaker model for EVERY enrol / test click. Loaded models are now shared (pc/app/model_cache.py).
 *  4. Start-up loaded the models one after the other. Now the big models (Whisper, the wake-phrase model, the speaker model)
 *     load side by side in the background while the rest starts. The dashboard also loads the speaker model when it starts,
 *     so the first Enrol / Test click does not wait for it.
 *  5. The first voice check after start-up was slower than the rest (cold start). One throw-away pass now happens at start-up.
 *  6. The natural voice needs the internet the first time a sentence is spoken. The usual replies ("Red light on.", "Done.",
 *     "Beep." ...) are now made in the background at start-up, so the first time you hear them is instant too.
 *
 * Nothing about WHAT is accepted changes: same models, same thresholds, same lock rules. No config edits are needed.
 *
 * Usage (from the repo root):  node patch_23_pc_speed_up.mjs   [--dry-run]
 * Needs patches up to 22. Idempotent. PC only (nothing on the Pi, no frontend rebuild).
 * Afterwards restart:  python -m app.dashboard_backend   and   python -m app.interpreter listen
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
if (!fs.existsSync(p("pc", "app", "verification", "busy.py"))) {
  console.log("  NOTE      patch 22 (pc/app/verification/busy.py) is not applied here; apply patches 19 to 22 first.");
}

// ================================================================ shared model cache + thread count
write("pc/app/model_cache.py", `"""Part 23: load a big model once per process, however many parts of Cole ask for it.

    model = get_shared(("whisper", dir, device, compute, threads), lambda: WhisperModel(...))

Two callers asking for the same key at the same moment do not load it twice: the second waits for the first.
A loader that raises caches nothing (the next caller tries again and gets the readable error itself).
"""
from __future__ import annotations

import os
import threading
from typing import Any, Callable, Dict, Hashable

_MODELS: Dict[Hashable, Any] = {}
_LOCKS: Dict[Hashable, threading.Lock] = {}
_GUARD = threading.Lock()


def get_shared(key: Hashable, loader: Callable[[], Any]) -> Any:
    with _GUARD:
        lock = _LOCKS.setdefault(key, threading.Lock())
    with lock:
        if key not in _MODELS:
            _MODELS[key] = loader()
        return _MODELS[key]


def clear() -> None:
    """Forget every loaded model (tests)."""
    with _GUARD:
        _MODELS.clear()


def auto_threads(floor: int = 2, cap: int = 8) -> int:
    """About one thread per physical core: half the logical CPUs, kept between floor and cap."""
    n = os.cpu_count() or 4
    return max(int(floor), min(int(cap), n // 2))
`);

// ================================================================ start-up preloading + the usual replies
write("pc/app/startup.py", `"""Part 23: start-up helpers. Load the big models side by side in the background, and list the usual spoken replies.

Everything here is best effort: a preload that fails is silent, and the normal code path then loads the model itself
and shows its usual readable error.
"""
from __future__ import annotations

import threading
from typing import List, Optional


def _bg(name: str, fn) -> threading.Thread:
    def run() -> None:
        try:
            fn()
        except Exception:
            pass

    t = threading.Thread(target=run, name="preload-" + name, daemon=True)
    t.start()
    return t


def _load_speaker(vcfg) -> None:
    from .verification import EcapaEmbedder
    from .verification.embedder import model_present
    if model_present(vcfg.resolve(vcfg.model_dir)):
        EcapaEmbedder(vcfg)._ensure()


def start_preload(scfg, vcfg=None, phrase_mode: Optional[bool] = None) -> List[threading.Thread]:
    """Start loading Whisper (and the small wake-phrase model, and the speaker model) in the background."""
    from .asr.transcriber import FasterWhisperBackend
    threads = [_bg("whisper", FasterWhisperBackend(scfg)._ensure)]
    if scfg.wake_model_size and scfg.wake_model_size != scfg.model_size:
        if phrase_mode is None:
            try:
                from .wakeword import effective_mode, load_wakeword_config
                phrase_mode = effective_mode(load_wakeword_config()) == "phrase"
            except Exception:
                phrase_mode = True
        if phrase_mode:
            threads.append(_bg("whisper-wake", FasterWhisperBackend(scfg.wake_config())._ensure))
    if vcfg is not None:
        threads.append(_bg("speaker", lambda: _load_speaker(vcfg)))
    return threads


def preload_speaker_model(vcfg=None) -> threading.Thread:
    """The dashboard: load the speaker model now, so the first Enrol / Test click does not wait for it."""
    def work() -> None:
        from .verification import EcapaEmbedder, load_verification_config
        from .verification.embedder import model_present
        cfg = vcfg or load_verification_config()
        if model_present(cfg.resolve(cfg.model_dir)):
            emb = EcapaEmbedder(cfg)
            emb._ensure()
            emb.warmup()

    return _bg("speaker-dashboard", work)


def common_replies(cfg) -> List[str]:
    """The sentences Cole says most (same wording as the interpreter's confirmations), so they can be made ahead of time."""
    out = ["Done."]
    names = [cfg.spoken_name(d) for d in ("led_1", "led_2", "led_3")] + [cfg.spoken_name("all_leds")]
    for name in names:
        for word in ("on", "off", "blinking", "toggled"):
            out.append(name.capitalize() + " " + word + ".")
    out += ["Beep.", "Beeping.", "Siren on.", "Buzzer off."]
    seen, uniq = set(), []
    for s in out:
        if s not in seen:
            seen.add(s)
            uniq.append(s)
    return uniq
`);

// ================================================================ Whisper: automatic threads + shared model
editPairs("pc/app/asr/transcriber.py", "get_shared", [
  ["from .config import ASRConfig\n",
   "from ..model_cache import auto_threads, get_shared          # Part 23\nfrom .config import ASRConfig\n"],
  ["            try:\n                self._model = WhisperModel(str(self._dir), device=self._cfg.device,\n                                           compute_type=self._cfg.compute_type,\n                                           cpu_threads=self._cfg.cpu_threads)\n            except Exception as exc:",
   "            threads = self._cfg.cpu_threads or auto_threads(4, 8)      # Part 23: 0 = automatic (about the physical cores)\n" +
   "            key = (\"whisper\", str(self._dir), self._cfg.device, self._cfg.compute_type, threads, id(WhisperModel))\n" +
   "            try:       # Part 23: the wake-phrase listener and the fast command model use the same files: load them once\n" +
   "                self._model = get_shared(key, lambda: WhisperModel(str(self._dir), device=self._cfg.device,\n" +
   "                                                                   compute_type=self._cfg.compute_type,\n" +
   "                                                                   cpu_threads=threads))\n" +
   "            except Exception as exc:"],
]);

// ================================================================ speaker model: its own thread count, shared, warm-up
editPairs("pc/app/verification/config.py", "cpu_threads", [
  ["    device: str = \"cpu\"\n    voice_auth_db: str = \"./data/voice_auth.db\"\n",
   "    device: str = \"cpu\"\n    cpu_threads: int = 0                  # Part 23: CPU threads for the speaker model (0 = automatic)\n    voice_auth_db: str = \"./data/voice_auth.db\"\n"],
]);

editPairs("pc/app/verification/embedder.py", "get_shared", [
  ["from .config import VerificationConfig\n",
   "from ..model_cache import auto_threads, get_shared          # Part 23\nfrom .config import VerificationConfig\n"],
  ["            self._load(source=str(self._dir))\n        return self._clf\n",
   "            key = (\"ecapa\", str(self._dir), self._cfg.device)      # Part 23: one copy per process (the dashboard asked again for every job)\n" +
   "            self._clf = get_shared(key, lambda: self._load(source=str(self._dir)))\n" +
   "        return self._clf\n"],
  ["    def embed(self, audio: np.ndarray, sample_rate: int) -> np.ndarray:\n        if sample_rate != 16000:\n            raise ValueError(\"speaker model expects 16 kHz audio\")\n",
   "    def _threads(self) -> int:\n" +
   "        n = int(getattr(self._cfg, \"cpu_threads\", 0) or 0)\n" +
   "        return n if n > 0 else auto_threads(2, 8)\n\n" +
   "    def warmup(self) -> None:\n" +
   "        \"\"\"Part 23: one throw-away pass, so the first real voice check is not the slow one.\"\"\"\n" +
   "        try:\n" +
   "            self.embed(np.random.RandomState(0).uniform(-0.1, 0.1, 16000).astype(np.float32), 16000)\n" +
   "        except Exception:\n" +
   "            pass\n\n" +
   "    def embed(self, audio: np.ndarray, sample_rate: int) -> np.ndarray:\n        if sample_rate != 16000:\n            raise ValueError(\"speaker model expects 16 kHz audio\")\n"],
  ["        with torch.no_grad():\n            emb = clf.encode_batch(wav)\n",
   "        # Part 23: the voice-activity model pins torch to ONE thread (torch.set_num_threads(1)); that slowed this model down\n" +
   "        # too. Use the speaker model's own thread count while it runs, then put the old value back.\n" +
   "        want, prev = self._threads(), torch.get_num_threads()\n" +
   "        if want != prev:\n" +
   "            torch.set_num_threads(want)\n" +
   "        try:\n" +
   "            with torch.no_grad():\n" +
   "                emb = clf.encode_batch(wav)\n" +
   "        finally:\n" +
   "            if want != prev:\n" +
   "                torch.set_num_threads(prev)\n"],
]);

// ================================================================ spoken replies: make the usual ones ahead of time
editPairs("pc/app/tts/speaker.py", "def prewarm", [
  ["import subprocess\n", "import subprocess\nimport threading\n"],
  ["        tmp = d / f\".{path.name}.{os.getpid()}.part\"",
   "        tmp = d / f\".{path.name}.{os.getpid()}.{threading.get_ident()}.part\"      # Part 23: safe if two threads make the same sentence"],
  ["    def say(self, text: str) -> None:\n        text = (text or \"\").strip()",
   "    def prewarm(self, texts) -> None:\n" +
   "        \"\"\"Part 23: make the sound file for each sentence now (run this in a background thread), so the first time Cole\n" +
   "        says it there is no wait for the internet. Stops quietly at the first failure (offline): say() then works as before.\"\"\"\n" +
   "        try:\n" +
   "            if self._init_backend() != \"edge\":\n" +
   "                return\n" +
   "            for t in texts:\n" +
   "                self._edge_file(str(t).strip())\n" +
   "        except Exception:\n" +
   "            return\n\n" +
   "    def say(self, text: str) -> None:\n        text = (text or \"\").strip()"],
]);

// ================================================================ the voice loop
editPairs("pc/app/interpreter/__main__.py", "start_preload", [
  ["    scfg = load_asr_config()\n    transcriber = Transcriber(scfg)\n",
   "    scfg = load_asr_config()\n" +
   "    try:     # Part 23: load the big models side by side in the background instead of one after the other\n" +
   "        from ..startup import start_preload\n" +
   "        start_preload(scfg, None if a.no_verify else load_verification_config())\n" +
   "    except Exception:\n" +
   "        pass\n" +
   "    transcriber = Transcriber(scfg)\n"],
  ["        verifier.embedder._ensure()\n",
   "        verifier.embedder._ensure()\n        getattr(verifier.embedder, \"warmup\", lambda: None)()      # Part 23: the first real voice check is not the slow one\n"],
  ["    speaker = Speaker(tcfg, pipeline=pipe)\n",
   "    speaker = Speaker(tcfg, pipeline=pipe)\n" +
   "    if tcfg.enabled:       # Part 23: make the usual replies ahead of time (background), so the first one is not slow\n" +
   "        import threading\n" +
   "        from ..startup import common_replies\n" +
   "        threading.Thread(target=getattr(speaker, \"prewarm\", lambda texts: None), args=(common_replies(cfg),),\n" +
   "                         name=\"tts-prewarm\", daemon=True).start()\n"],
]);

// ================================================================ the dashboard server
editPairs("pc/app/dashboard_backend/__main__.py", "preload_speaker_model", [
  ["    uvicorn.run(create_app(s), host=s.host, port=s.port, log_level=\"warning\")\n",
   "    try:     # Part 23: load the speaker model now, so the first Enrol / Test click does not wait for it\n" +
   "        from ..startup import preload_speaker_model\n" +
   "        preload_speaker_model()\n" +
   "    except Exception:\n" +
   "        pass\n" +
   "    uvicorn.run(create_app(s), host=s.host, port=s.port, log_level=\"warning\")\n"],
]);

// ================================================================ tests
write("pc/tests/test_patch23.py", `"""Part 23: speed - shared models, automatic threads, parallel preload, pre-made replies (no real models needed)."""
import sys
import threading
import time
import types
from pathlib import Path

from app import model_cache
from app.asr.config import ASRConfig
from app.asr.transcriber import FasterWhisperBackend
from app.interpreter import interpret
from app.interpreter.config import InterpreterConfig
from app.startup import common_replies, start_preload
from app.tts.speaker import Speaker
from app.verification.config import VerificationConfig
from app.verification.embedder import EcapaEmbedder


class FakeWhisper:
    made = []

    def __init__(self, path, device="cpu", compute_type="int8", cpu_threads=0):
        time.sleep(0.05)
        self.path, self.cpu_threads = path, cpu_threads
        FakeWhisper.made.append(self)


def with_fake_whisper(fn):
    """Run fn with a fake faster_whisper module and a clean model cache."""
    old = sys.modules.get("faster_whisper")
    mod = types.ModuleType("faster_whisper")
    mod.WhisperModel = FakeWhisper
    sys.modules["faster_whisper"] = mod
    FakeWhisper.made = []
    model_cache.clear()
    try:
        return fn()
    finally:
        model_cache.clear()
        if old is None:
            sys.modules.pop("faster_whisper", None)
        else:
            sys.modules["faster_whisper"] = old


def model_files(tmp_path, size):
    d = tmp_path / ("faster-whisper-" + size)
    d.mkdir(parents=True, exist_ok=True)
    for name in ("config.json", "model.bin", "tokenizer.json", "vocabulary.json"):
        (d / name).write_text("x")


# ------------------------------------------------------------------ model cache
def test_a_model_is_loaded_once_even_when_two_threads_ask_at_once():
    model_cache.clear()
    calls = []

    def loader():
        calls.append(1)
        time.sleep(0.1)
        return object()

    got = []
    ts = [threading.Thread(target=lambda: got.append(model_cache.get_shared("k", loader))) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(calls) == 1 and len({id(x) for x in got}) == 1
    model_cache.clear()


def test_a_failed_load_is_not_cached():
    model_cache.clear()
    n = {"i": 0}

    def loader():
        n["i"] += 1
        if n["i"] == 1:
            raise RuntimeError("boom")
        return "ok"

    try:
        model_cache.get_shared("bad", loader)
        assert False
    except RuntimeError:
        pass
    assert model_cache.get_shared("bad", loader) == "ok"
    model_cache.clear()


def test_automatic_thread_count_stays_in_range():
    assert 2 <= model_cache.auto_threads(2, 8) <= 8
    assert 4 <= model_cache.auto_threads(4, 8) <= 8


# ------------------------------------------------------------------ Whisper
def test_two_listeners_on_the_same_model_share_one_copy_and_get_automatic_threads(tmp_path):
    def run():
        model_files(tmp_path, "base")
        wake = ASRConfig(model_size="base", language="en", model_dir=str(tmp_path), initial_prompt="")
        fast = ASRConfig(model_size="base", language="en", model_dir=str(tmp_path), initial_prompt="LED")
        a, b = FasterWhisperBackend(wake)._ensure(), FasterWhisperBackend(fast)._ensure()
        assert a is b and len(FakeWhisper.made) == 1
        assert 4 <= a.cpu_threads <= 8

    with_fake_whisper(run)


def test_a_thread_count_you_set_is_used_as_it_is(tmp_path):
    def run():
        model_files(tmp_path, "base")
        cfg = ASRConfig(model_size="base", language="en", model_dir=str(tmp_path), cpu_threads=3)
        assert FasterWhisperBackend(cfg)._ensure().cpu_threads == 3

    with_fake_whisper(run)


def test_different_model_sizes_are_separate_copies(tmp_path):
    def run():
        model_files(tmp_path, "base")
        model_files(tmp_path, "small")
        a = FasterWhisperBackend(ASRConfig(model_size="base", language="en", model_dir=str(tmp_path)))._ensure()
        b = FasterWhisperBackend(ASRConfig(model_size="small", language="en", model_dir=str(tmp_path)))._ensure()
        assert a is not b and len(FakeWhisper.made) == 2

    with_fake_whisper(run)


def test_preload_fills_the_cache_in_the_background(tmp_path):
    def run():
        model_files(tmp_path, "base")
        model_files(tmp_path, "small")
        cfg = ASRConfig(model_size="small", language=None, model_dir=str(tmp_path), wake_model_size="base")
        threads = start_preload(cfg, None, phrase_mode=True)
        assert len(threads) == 2
        [t.join(5) for t in threads]
        made = len(FakeWhisper.made)
        FasterWhisperBackend(cfg)._ensure()                       # the normal path now finds both loaded
        FasterWhisperBackend(cfg.wake_config())._ensure()
        assert made == 2 and len(FakeWhisper.made) == 2

    with_fake_whisper(run)


def test_preload_skips_the_wake_model_when_a_wake_word_model_is_used(tmp_path):
    def run():
        model_files(tmp_path, "small")
        cfg = ASRConfig(model_size="small", language=None, model_dir=str(tmp_path), wake_model_size="base")
        threads = start_preload(cfg, None, phrase_mode=False)
        [t.join(5) for t in threads]
        assert len(threads) == 1 and len(FakeWhisper.made) == 1

    with_fake_whisper(run)


def test_a_missing_model_does_not_break_preload(tmp_path):
    def run():
        cfg = ASRConfig(model_size="small", language=None, model_dir=str(tmp_path))
        [t.join(5) for t in start_preload(cfg, None, phrase_mode=True)]      # nothing raised, nothing loaded
        assert FakeWhisper.made == []

    with_fake_whisper(run)


# ------------------------------------------------------------------ speaker model
def test_speaker_model_thread_setting():
    auto = EcapaEmbedder(VerificationConfig())._threads()
    assert 2 <= auto <= 8
    assert EcapaEmbedder(VerificationConfig(cpu_threads=3))._threads() == 3
    assert VerificationConfig().cpu_threads == 0


def test_the_speaker_model_is_shared_between_embedders(tmp_path):
    model_cache.clear()
    (tmp_path / "hyperparams.yaml").write_text("x")
    (tmp_path / "embedding_model.ckpt").write_text("x")
    cfg = VerificationConfig(model_dir=str(tmp_path))
    loads = []

    class Fake(EcapaEmbedder):
        def _load(self, source):
            loads.append(source)
            self._clf = object()
            return self._clf

    a, b = Fake(cfg), Fake(cfg)
    assert a._ensure() is b._ensure() and len(loads) == 1
    model_cache.clear()


# ------------------------------------------------------------------ spoken replies
def test_the_pre_made_replies_match_what_the_interpreter_says():
    cfg = InterpreterConfig()
    made = set(common_replies(cfg))
    for phrase in ("turn on the red light", "turn off the green light", "blink the yellow light",
                   "turn on all the lights", "turn off all lights", "beep the buzzer", "toggle the red light"):
        r = interpret(phrase, cfg)
        assert r.reply in made, (phrase, r.reply)
    assert "Done." in made and len(made) == len(common_replies(cfg))


class FakeSpeaker(Speaker):
    def __init__(self, backend, fail_on=None):
        super().__init__(cfg=types.SimpleNamespace(enabled=True, engine="edge", rate=3, volume=100, voice="", edge_voice="x"))
        self.backend, self.fail_on, self.made = backend, fail_on, []

    def _init_backend(self):
        return self.backend

    def _edge_file(self, text):
        if text == self.fail_on:
            raise RuntimeError("offline")
        self.made.append(text)
        return Path("x.mp3")


def test_prewarm_makes_every_sentence_and_stops_quietly_when_offline():
    s = FakeSpeaker("edge")
    s.prewarm(["A.", "B.", "C."])
    assert s.made == ["A.", "B.", "C."]
    s = FakeSpeaker("edge", fail_on="B.")
    s.prewarm(["A.", "B.", "C."])
    assert s.made == ["A."]                                   # offline: no error, no more tries


def test_prewarm_does_nothing_for_the_windows_voice():
    s = FakeSpeaker("pywin32")
    s.prewarm(["A."])
    assert s.made == []


# ------------------------------------------------------------------ wiring
def test_the_voice_loop_starts_the_preload_before_it_loads_the_speech_model():
    src = (Path(__file__).resolve().parents[1] / "app" / "interpreter" / "__main__.py").read_text(encoding="utf-8")
    assert src.index("start_preload(") < src.index("transcriber = Transcriber(scfg)")
    assert "warmup" in src and "tts-prewarm" in src
`);

// ================================================================ docs
write("docs/PART23.md", `# Part 23 - speed

Faster start-up, faster voice check and enrolment, faster first replies. PC only. Nothing about what is accepted changes
(same models, same thresholds, same lock rules) and no config edit is needed.

## What was slow and what changed

| Where | Cause | Change |
|---|---|---|
| Voice check, enrolment, recognition test | The voice-activity model calls \`torch.set_num_threads(1)\`; the speaker model on the same thread ran on **one** CPU thread | The speaker model uses its own thread count while it runs (\`verification.cpu_threads\`, 0 = automatic) and restores the old value afterwards |
| Every command (Whisper) | Library default of 4 threads | \`asr.cpu_threads: 0\` now means automatic: about half your logical CPUs, between 4 and 8. A number you set is used as it is |
| Start-up, RAM | The same Whisper model ("base": wake phrase + fast commands) was loaded twice; the dashboard reloaded the speaker model for every enrol / test click | Loaded models are shared (\`pc/app/model_cache.py\`) |
| Start-up | Models loaded one after another | Whisper, the wake-phrase model and the speaker model load side by side in the background. The dashboard loads the speaker model when it starts |
| First command after start-up | Cold first pass through the speaker model | One throw-away pass at start-up |
| First time a reply is spoken | The natural voice needs the internet to make each new sentence | The usual replies ("Red light on.", "Done.", "Beep." ...) are made in the background at start-up and cached. Offline: it stops quietly and works as before |

## After applying

Restart \`python -m app.dashboard_backend\` and \`python -m app.interpreter listen\`.

Look at the \`timing\` line \`listen\` prints after each command (\`phrase_debug: true\`): \`listen+check+text\` is the voice check plus
speech-to-text, \`act\` is the Pi, \`speak\` is the reply. Compare before and after. The numbers depend on your PC; this patch was tested
for logic only, not timed on your machine.

## If you want it faster still (your choice, each has a cost)

- \`audio.segmenter.end_silence_ms: 650\` -> \`500\` in pc/config/system.yaml: Cole starts working about 0.15 s sooner after you stop talking,
  but may cut off a sentence when you pause in the middle of it.
- \`asr.model_size: small\` -> \`base\`: much faster commands that are not clear English actions, but Tagalog and unusual words are heard less well.
- \`asr.cpu_threads\` / \`verification.cpu_threads\`: set a number to override the automatic one. If the PC feels sluggish while Cole listens, lower them.
- Close other heavy programs while enrolling: the speaker model and Whisper both run on the CPU.
`);
addAfterLine("docs/PROGRESS.md", "| 23 ", [/^\| 22 .*$/m, /^\| 21 .*$/m, /^\| 20 .*$/m], () =>
  ["| 23   | PC: speed (speaker model threads, automatic Whisper threads, shared models, parallel start-up, pre-made replies) | Applied (docs/PART23.md) |"]);

console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warned ? "\nSome edits were skipped: see the WARN lines above." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n  cd pc\n  pytest -q tests/test_patch23.py tests/test_asr.py tests/test_verification.py\n" +
  "  (restart BOTH:  python -m app.dashboard_backend   and   python -m app.interpreter listen)\n");
