#!/usr/bin/env node
/**
 * Hey Cole - Patch 19: natural voice (Andrew).
 *  - Cole speaks with the neural voice en-US-AndrewMultilingualNeural (edge-tts) instead of the robotic Windows voice
 *  - sentences are cached in pc/data/tts_cache: repeats are instant and work offline
 *  - if the natural voice fails (no internet, not installed) the Windows voice speaks, so Cole never goes silent
 *  - switch back any time: tts.engine: sapi in pc/config/system.yaml
 * Usage (from the repo root):  node patch_19_pc_natural_voice.mjs   [--dry-run]
 * Needs patches up to 17. Idempotent. Afterwards, once:  pip install -U edge-tts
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





const SPEAKER = "\"\"\"Speak short sentences (Parts 10 and 19).\n\nTwo engines, chosen by `tts.engine` in system.yaml:\n\n    edge   a natural neural voice (default voice: Andrew). Needs internet the first time a sentence is spoken; every\n           sentence is then kept in pc/data/tts_cache, so repeats (\"Red light on.\") are instant and work offline.\n           Needs:  pip install edge-tts\n    sapi   the voices built into Windows. No download, no internet, but they sound robotic.\n\nIf the neural voice fails for any reason (no internet, edge-tts missing, no audio device) Cole speaks that sentence with\nthe Windows voice instead, so he never goes silent. SAPI order: pywin32 -> PowerShell System.Speech -> print \"[say] ...\".\nSpeaking never raises: if every route fails the text is printed so the program keeps running.\n\nHalf-duplex: pass the AudioPipeline and the microphone is muted while speaking (plus the usual\nunmute tail), so Cole does not hear his own reply and treat it as a command. The sentence is made BEFORE the\nmicrophone is muted, so the time spent waiting for the internet is not spent deaf.\n\"\"\"\nfrom __future__ import annotations\n\nimport asyncio\nimport hashlib\nimport logging\nimport os\nimport subprocess\nimport sys\nimport time\nfrom pathlib import Path\nfrom typing import Optional\n\nfrom .config import TTSConfig, load_tts_config\n\nlog = logging.getLogger(\"heycole.tts\")\n\nPC_ROOT = Path(__file__).resolve().parents[2]\nCACHE_KEEP = 300             # newest sentences kept on disk\nEDGE_TIMEOUT_S = 12.0\nMIN_MP3_BYTES = 500          # anything smaller is an error page / empty answer, not speech\n\n\ndef cache_dir() -> Path:\n    return Path(os.environ.get(\"HEYCOLE_TTS_CACHE\") or (PC_ROOT / \"data\" / \"tts_cache\"))\n\n\ndef play_mp3(path) -> None:\n    \"\"\"Play an mp3 and wait until it ends (Windows MCI: no extra package needed).\"\"\"\n    import ctypes\n    mci = ctypes.windll.winmm.mciSendStringW\n    alias = f\"cole{os.getpid()}\"\n    mci(f\"close {alias}\", None, 0, 0)\n    err = mci(f'open \"{path}\" type mpegvideo alias {alias}', None, 0, 0)\n    if err:\n        raise RuntimeError(f\"cannot open the audio file (MCI error {err})\")\n    try:\n        err = mci(f\"play {alias} wait\", None, 0, 0)\n        if err:\n            raise RuntimeError(f\"cannot play the audio (MCI error {err})\")\n    finally:\n        mci(f\"close {alias}\", None, 0, 0)\n\n\nclass Speaker:\n    def __init__(self, cfg: Optional[TTSConfig] = None, pipeline=None, printer=print):\n        self.cfg = cfg or load_tts_config()\n        self.pipeline = pipeline\n        self._print = printer\n        self._voice = None\n        self._backend = None      # \"edge\" | \"pywin32\" | \"powershell\" | \"print\"\n        self._sapi = None         # the Windows voice route, set up when first needed\n\n    # ---- Windows voices (SAPI) ---------------------------------------------\n    def _init_sapi(self) -> str:\n        if self._sapi:\n            return self._sapi\n        try:\n            import win32com.client   # type: ignore  (pywin32)\n            v = win32com.client.Dispatch(\"SAPI.SpVoice\")\n            v.Rate, v.Volume = int(self.cfg.rate), int(self.cfg.volume)\n            if self.cfg.voice:\n                want = self.cfg.voice.lower()\n                for tok in v.GetVoices():\n                    if want in tok.GetDescription().lower():\n                        v.Voice = tok\n                        break\n                else:\n                    log.warning(\"tts.voice '%s' not found; using the default Windows voice\", self.cfg.voice)\n            self._voice = v\n            self._sapi = \"pywin32\"\n        except Exception as exc:   # pywin32 missing or COM error\n            log.info(\"pywin32 SAPI unavailable (%s); trying PowerShell\", exc)\n            self._sapi = \"powershell\"\n        return self._sapi\n\n    def _init_backend(self) -> str:\n        if self._backend:\n            return self._backend\n        if not self.cfg.enabled or not sys.platform.startswith(\"win\"):\n            self._backend = \"print\"\n        elif getattr(self.cfg, \"engine\", \"sapi\") == \"edge\":\n            try:\n                import edge_tts  # noqa: F401\n                self._backend = \"edge\"\n            except ImportError:\n                log.warning(\"edge-tts is not installed (pip install edge-tts); using the Windows voice\")\n                print(\"  Note: the natural voice needs:  pip install edge-tts   (using the Windows voice for now)\")\n                self._backend = self._init_sapi()\n        else:\n            self._backend = self._init_sapi()\n        return self._backend\n\n    def _speak_pywin32(self, text: str) -> None:\n        self._voice.Speak(text)    # synchronous: returns when finished\n\n    def _speak_powershell(self, text: str) -> None:\n        safe = text.replace(\"'\", \"''\")\n        script = (\"Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; \"\n                  f\"$s.Rate = {int(self.cfg.rate)}; $s.Volume = {int(self.cfg.volume)}; \")\n        if self.cfg.voice:\n            script += (f\"try {{ $s.SelectVoice(($s.GetInstalledVoices() | ForEach-Object {{ $_.VoiceInfo.Name }} | \"\n                       f\"Where-Object {{ $_ -like '*{self.cfg.voice.replace(chr(39), '')}*' }} | Select-Object -First 1)) }} catch {{}}; \")\n        script += f\"$s.Speak('{safe}')\"\n        subprocess.run([\"powershell\", \"-NoProfile\", \"-Command\", script], check=True, timeout=30,\n                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n\n    def _speak_windows_voice(self, text: str) -> None:\n        if (self._sapi or self._init_sapi()) == \"pywin32\":\n            self._speak_pywin32(text)\n        else:\n            self._speak_powershell(text)\n\n    # ---- natural voice (edge-tts) ------------------------------------------\n    def _edge_settings(self):\n        voice = getattr(self.cfg, \"edge_voice\", \"\") or \"en-US-AndrewMultilingualNeural\"\n        rate = f\"{int(self.cfg.rate) * 3:+d}%\"            # tts.rate -10..10  ->  -30%..+30%\n        volume = f\"{int(self.cfg.volume) - 100:+d}%\"      # tts.volume 0..100 ->  -100%..+0%\n        return voice, rate, volume\n\n    def _edge_file(self, text: str) -> Path:\n        \"\"\"The mp3 for this sentence: from the cache, or made now (needs internet).\"\"\"\n        voice, rate, volume = self._edge_settings()\n        d = cache_dir()\n        path = d / (hashlib.sha1(f\"{voice}|{rate}|{volume}|{text}\".encode(\"utf-8\")).hexdigest() + \".mp3\")\n        if path.exists() and path.stat().st_size >= MIN_MP3_BYTES:\n            return path\n        import edge_tts\n        d.mkdir(parents=True, exist_ok=True)\n        tmp = d / f\".{path.name}.{os.getpid()}.part\"\n\n        async def make():\n            await asyncio.wait_for(edge_tts.Communicate(text, voice, rate=rate, volume=volume).save(str(tmp)),\n                                   EDGE_TIMEOUT_S)\n        try:\n            asyncio.run(make())\n            if not tmp.exists() or tmp.stat().st_size < MIN_MP3_BYTES:\n                raise RuntimeError(\"the voice service returned no audio\")\n            os.replace(tmp, path)\n        finally:\n            try:\n                tmp.unlink()\n            except OSError:\n                pass\n        self._trim_cache(d)\n        return path\n\n    @staticmethod\n    def _trim_cache(d: Path) -> None:\n        try:\n            files = sorted((f for f in d.glob(\"*.mp3\")), key=lambda f: f.stat().st_mtime, reverse=True)\n            for f in files[CACHE_KEEP:]:\n                f.unlink()\n        except OSError:\n            pass\n\n    def _speak_edge(self, text: str, path: Optional[Path]) -> None:\n        if path is not None:\n            try:\n                play_mp3(path)\n                return\n            except Exception as exc:\n                log.warning(\"could not play the natural voice (%s); using the Windows voice\", exc)\n        self._speak_windows_voice(text)\n\n    # ---- public -----------------------------------------------------------\n    def say(self, text: str) -> None:\n        text = (text or \"\").strip()\n        if not text:\n            return\n        backend = self._init_backend()\n        pipe = self.pipeline\n        prepared = None\n        if backend == \"edge\":\n            try:\n                prepared = self._edge_file(text)        # before the microphone is muted\n            except Exception as exc:\n                log.warning(\"natural voice unavailable (%s); using the Windows voice for this sentence\", exc)\n        if pipe is not None and backend != \"print\":\n            pipe.mic.set_muted(True)\n        try:\n            if backend == \"edge\":\n                self._speak_edge(text, prepared)\n            elif backend == \"pywin32\":\n                self._speak_pywin32(text)\n            elif backend == \"powershell\":\n                self._speak_powershell(text)\n            else:\n                self._print(f\"[say] {text}\")\n        except Exception as exc:\n            log.warning(\"speech failed (%s); printing instead\", exc)\n            self._print(f\"[say] {text}\")\n        finally:\n            if pipe is not None and backend != \"print\":\n                self._unmute(pipe)\n\n    def _unmute(self, pipe) -> None:\n        try:\n            time.sleep(pipe.cfg.unmute_tail_ms / 1000)\n            pipe.segmenter.reset()\n            for hook in getattr(pipe, \"_reset_hooks\", []):\n                try:\n                    hook()\n                except Exception:\n                    log.exception(\"reset hook failed\")\n        finally:\n            pipe.mic.set_muted(False)\n";

const FILES = {
 "pc/tests/test_tts_edge.py": "\"\"\"Part 19: the natural voice (edge-tts) with a Windows-voice fallback. No internet, no audio device, no edge-tts needed.\"\"\"\nimport sys\nimport types\n\nimport pytest\n\nfrom app.tts import Speaker, TTSConfig, TTSConfigError, load_tts_config\nfrom app.tts import speaker as speaker_mod\n\n\n@pytest.fixture(autouse=True)\ndef _cache(tmp_path, monkeypatch):\n    monkeypatch.setenv(\"HEYCOLE_TTS_CACHE\", str(tmp_path / \"cache\"))\n\n\nclass FakeEdge:\n    \"\"\"Stands in for the edge_tts module; counts how often the internet would have been used.\"\"\"\n    def __init__(self, fail=False):\n        self.calls, self.fail, self.last = 0, fail, None\n        outer = self\n\n        class Communicate:\n            def __init__(self, text, voice, rate=\"+0%\", volume=\"+0%\"):\n                outer.last = (text, voice, rate, volume)\n\n            async def save(self, path):\n                outer.calls += 1\n                if outer.fail:\n                    raise OSError(\"no internet\")\n                with open(path, \"wb\") as f:\n                    f.write(b\"ID3\" + b\"x\" * 1000)\n        self.mod = types.SimpleNamespace(Communicate=Communicate)\n\n\n@pytest.fixture\ndef edge(monkeypatch):\n    fe = FakeEdge()\n    monkeypatch.setitem(sys.modules, \"edge_tts\", fe.mod)\n    return fe\n\n\ndef make(monkeypatch, **cfg):\n    sp = Speaker(TTSConfig(engine=\"edge\", **cfg), printer=lambda *_: None)\n    sp._backend = \"edge\"\n    played, windows = [], []\n    monkeypatch.setattr(speaker_mod, \"play_mp3\", lambda p: played.append(p))\n    sp._speak_windows_voice = windows.append\n    return sp, played, windows\n\n\ndef test_config_accepts_the_edge_engine_and_names_the_voice(tmp_path):\n    p = tmp_path / \"s.yaml\"\n    p.write_text('tts:\\n  engine: edge\\n  edge_voice: \"en-US-AndrewMultilingualNeural\"\\n')\n    c = load_tts_config(p, overrides={})\n    assert c.engine == \"edge\" and c.edge_voice == \"en-US-AndrewMultilingualNeural\"\n\n\n@pytest.mark.parametrize(\"body\", [\"tts:\\n  engine: edge\\n  edge_voice: \\\"a'; b\\\"\\n\", \"tts:\\n  engine: edge\\n  edge_voice: ''\\n\"])\ndef test_config_rejects_a_bad_voice_name(tmp_path, body):\n    p = tmp_path / \"s.yaml\"\n    p.write_text(body)\n    with pytest.raises(TTSConfigError):\n        load_tts_config(p, overrides={})\n\n\ndef test_speaks_with_the_natural_voice(edge, monkeypatch):\n    sp, played, windows = make(monkeypatch)\n    sp.say(\"Red light on.\")\n    assert len(played) == 1 and windows == [] and edge.calls == 1\n    assert edge.last[1] == \"en-US-AndrewMultilingualNeural\"\n\n\ndef test_a_repeated_sentence_comes_from_the_cache(edge, monkeypatch):\n    sp, played, _ = make(monkeypatch)\n    sp.say(\"Red light on.\")\n    sp.say(\"Red light on.\")\n    sp.say(\"Green light on.\")\n    assert edge.calls == 2 and len(played) == 3\n\n\ndef test_a_different_voice_or_speed_is_a_different_cached_sentence(edge, monkeypatch):\n    make(monkeypatch)[0].say(\"Hi.\")\n    make(monkeypatch, rate=3)[0].say(\"Hi.\")\n    assert edge.calls == 2\n    assert edge.last[2] == \"+9%\"\n\n\ndef test_no_internet_falls_back_to_the_windows_voice(monkeypatch):\n    fe = FakeEdge(fail=True)\n    monkeypatch.setitem(sys.modules, \"edge_tts\", fe.mod)\n    sp, played, windows = make(monkeypatch)\n    sp.say(\"Red light on.\")\n    assert played == [] and windows == [\"Red light on.\"]\n\n\ndef test_a_cached_sentence_still_works_offline(edge, monkeypatch):\n    sp, played, _ = make(monkeypatch)\n    sp.say(\"Red light on.\")\n    edge.fail = True                                    # the internet goes away\n    sp.say(\"Red light on.\")\n    assert len(played) == 2\n\n\ndef test_an_audio_player_error_falls_back_to_the_windows_voice(edge, monkeypatch):\n    sp, played, windows = make(monkeypatch)\n    monkeypatch.setattr(speaker_mod, \"play_mp3\", lambda p: (_ for _ in ()).throw(RuntimeError(\"no device\")))\n    sp.say(\"Hi.\")\n    assert windows == [\"Hi.\"]\n\n\nclass _Mic:\n    def __init__(self, log): self.log = log\n    def set_muted(self, v): self.log.append((\"muted\", v))\n\n\nclass _Seg:\n    def reset(self): pass\n\n\nclass _Cfg:\n    unmute_tail_ms = 0\n\n\nclass _Pipe:\n    def __init__(self, log):\n        self.mic, self.segmenter, self.cfg, self._reset_hooks = _Mic(log), _Seg(), _Cfg(), []\n\n\ndef test_the_sentence_is_made_before_the_microphone_is_muted(monkeypatch):\n    log = []\n    fe = FakeEdge()\n    orig = fe.mod.Communicate.save\n\n    async def save(self, path):\n        log.append(\"download\")\n        await orig(self, path)\n    fe.mod.Communicate.save = save\n    monkeypatch.setitem(sys.modules, \"edge_tts\", fe.mod)\n    sp = Speaker(TTSConfig(engine=\"edge\"), pipeline=_Pipe(log), printer=lambda *_: None)\n    sp._backend = \"edge\"\n    monkeypatch.setattr(speaker_mod, \"play_mp3\", lambda p: log.append(\"play\"))\n    sp.say(\"Hi.\")\n    assert log == [\"download\", (\"muted\", True), \"play\", (\"muted\", False)]\n\n\ndef test_missing_edge_tts_uses_the_windows_voice(monkeypatch):\n    monkeypatch.setitem(sys.modules, \"edge_tts\", None)          # makes \"import edge_tts\" fail\n    monkeypatch.setattr(sys, \"platform\", \"win32\")\n    sp = Speaker(TTSConfig(engine=\"edge\"), printer=lambda *_: None)\n    monkeypatch.setattr(sp, \"_init_sapi\", lambda: \"powershell\")\n    assert sp._init_backend() == \"powershell\"\n\n\ndef test_the_sapi_engine_is_unchanged(monkeypatch):\n    monkeypatch.setattr(sys, \"platform\", \"win32\")\n    sp = Speaker(TTSConfig(engine=\"sapi\"), printer=lambda *_: None)\n    monkeypatch.setattr(sp, \"_init_sapi\", lambda: \"pywin32\")\n    assert sp._init_backend() == \"pywin32\"\n\n\ndef test_the_cache_keeps_only_the_newest_files(edge, monkeypatch):\n    monkeypatch.setattr(speaker_mod, \"CACHE_KEEP\", 3)\n    sp, _, _ = make(monkeypatch)\n    for i in range(6):\n        sp.say(f\"Sentence {i}.\")\n    assert len(list(speaker_mod.cache_dir().glob(\"*.mp3\"))) == 3\n",
 "docs/PART19.md": "# Part 19 - natural voice (Andrew)\n\nCole now speaks with a natural neural voice, **Andrew** (`en-US-AndrewMultilingualNeural`), instead of the robotic Windows voice.\n\n## Install once\n\n    pip install -U edge-tts\n\nThen restart `python -m app.interpreter listen`. Nothing else changes.\n\n## How it behaves\n\n- The first time Cole says a sentence it is made by the voice service (**needs internet**, about 0.5 to 1 s). Every sentence is then\n  saved in `pc/data/tts_cache`, so repeats (\"Red light on.\") are instant and also work **offline**. The newest 300 are kept.\n- The sentence is made *before* the microphone is muted, so waiting for the internet is not spent deaf.\n- If the natural voice fails (no internet and not cached, edge-tts not installed, no audio device) Cole says that sentence with the\n  Windows voice instead. He never goes silent.\n- `tts.rate` and `tts.volume` still work: rate -10..10 becomes -30%..+30% speed (rate 3 = +9%), volume 0..100 becomes -100%..0%.\n\n## Change it\n\nIn `pc/config/system.yaml`:\n\n    tts:\n      engine: edge                              # \"sapi\" = back to the Windows voices\n      edge_voice: \"en-US-AndrewMultilingualNeural\"   # other voices: en-US-AvaMultilingualNeural, en-US-BrianMultilingualNeural ...\n\nThe dashboard's Windows voice picker (`tts.voice`) only applies to the fallback voice and to `engine: sapi`.\n\n## What changed\n\n- `pc/app/tts/speaker.py`: new engine \"edge\" with a cache, Windows-voice fallback, MP3 playback through Windows (no extra package).\n- `pc/app/tts/config.py`: `engine` may be `edge`; new `edge_voice`.\n- `pc/config/system.yaml`: `engine: edge`, `edge_voice`.\n- `pc/requirements.txt`: `edge-tts`.\n- `pc/tests/test_tts_edge.py` (new); one line in `test_tts.py` now accepts either engine.\n\nPrivacy: the TEXT of Cole's replies (never your voice or audio) is sent to Microsoft's online voice service. Use `engine: sapi` to keep\neverything on this PC.\n",
};

if (!fs.existsSync(p("pc/app/tts/speaker.py"))) die("pc/app/tts/speaker.py not found. Run from the repo root.");
console.log("Patch 19: natural voice (Andrew)" + (DRY ? "  [dry run]" : "") + "\n");
for (const [rel, content] of Object.entries(FILES)) write(rel, content);

// speaker.py is replaced as a whole, but only if it is the Part 10 file this patch was written against.
{
  const rel = "pc/app/tts/speaker.py", cur = readText(p(rel));
  if (cur.includes("edge_tts")) log("same", rel + " (already patched)");
  else if (!cur.includes("class Speaker") || !cur.includes("_speak_powershell") || !cur.includes("_unmute")) {
    warned = true; log("WARN", rel + ": not the expected file, left unchanged");
  } else {
    log("update", rel);
    if (!DRY) fs.writeFileSync(p(rel), eolOf(cur) === "\r\n" ? toEol(SPEAKER, "\r\n") : SPEAKER);
  }
}

editPairs("pc/app/tts/config.py", "edge_voice", [
  ["import os\nfrom dataclasses",
   "import os\nimport re\nfrom dataclasses"],
  ["    engine: str = \"sapi\"      # sapi = the voices built into Windows. (piper may come later, same interface)",
   "    engine: str = \"sapi\"      # \"sapi\" = the voices built into Windows; \"edge\" = natural neural voice (Part 19)"],
  ["    enabled: bool = True      # false = print replies instead of speaking them\n",
   "    enabled: bool = True      # false = print replies instead of speaking them\n    edge_voice: str = \"en-US-AndrewMultilingualNeural\"   # Part 19: the voice used when engine is \"edge\"\n"],
  ["    if cfg.engine != \"sapi\":\n        raise TTSConfigError(f\"tts.engine must be 'sapi' (got '{cfg.engine}')\")\n",
   "    if cfg.engine not in (\"sapi\", \"edge\"):\n        raise TTSConfigError(f\"tts.engine must be 'sapi' or 'edge' (got '{cfg.engine}')\")\n    if cfg.engine == \"edge\" and not re.fullmatch(r\"[A-Za-z0-9-]{3,60}\", str(cfg.edge_voice or \"\")):\n        raise TTSConfigError(\"tts.edge_voice must be a voice name like en-US-AndrewMultilingualNeural\")\n"]
]);

editRegex("pc/config/system.yaml", "edge_voice", [
 [/^(\s*)engine:\s*sapi[^\n]*/m, (m) => m[1] + "engine: edge                # Part 19: natural voice (needs: pip install edge-tts). \"sapi\" = the robotic Windows voices\n" + m[1] + "edge_voice: \"en-US-AndrewMultilingualNeural\"   # Part 19: Andrew. Others: en-US-AvaMultilingualNeural, en-US-BrianMultilingualNeural"],
]);

editPairs("pc/tests/test_tts.py", "Part 19", [[
"    assert load_tts_config().engine == \"sapi\"\n",
"    assert load_tts_config().engine in (\"sapi\", \"edge\")      # Part 19: the repo file uses the natural voice\n"]]);

addAfterLine("pc/requirements.txt", "edge-tts", /^pywin32.*$/m, () => ["edge-tts>=6.1                 # Part 19: natural voice (needs internet; falls back to the Windows voice)"]);
addAfterLine("docs/PROGRESS.md", "| 19 ", /^\| 18 .*$/m, () => ["| 19   | PC: natural voice (Andrew) with Windows-voice fallback | Applied (docs/PART19.md; pip install -U edge-tts) |"]);
console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warned ? "\nSome edits were skipped: see the WARN lines above." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n  pip install -U edge-tts\n  cd pc\n  pytest -q tests\\test_tts.py tests\\test_tts_edge.py\n  python -m app.interpreter listen\n");
