#!/usr/bin/env node
/**
 * Hey Cole - Patch 09d: send actions to the Pi and speak the replies
 *
 * Usage (from the repo root, the folder containing pi/, pc/ and docs/):
 *     node patch_09d_pc_action_speech.mjs            apply
 *     node patch_09d_pc_action_speech.mjs --dry-run  preview
 *
 * Idempotent. Requires patches 03 (hardware client), 09, 09b and 09c. What it does:
 *   - interpreter: questions such as "is the red light on" now mean STATUS and never fire hardware;
 *     "speaker", "sound" and "noise" no longer count as the buzzer
 *   - `python -m app.interpreter listen` now SENDS the validated action to the Pi, answers status
 *     questions from the Pi's real state, and SPEAKS the reply (Windows built-in voice, no download).
 *     If the Pi is unreachable it says so instead of confirming. Use --dry-run to send nothing.
 *   - new: pc/app/tts/*, pc/app/interpreter/runner.py, tests; `tts:` block in system.yaml;
 *     requirements.txt: pywin32 (Windows only) replaces piper-tts
 * Existing files are edited with exact text replacements, so your other local changes survive.
 * If an anchor is not found the file is left untouched and a warning is printed.
 */
import fs from "node:fs";
import path from "node:path";

const DRY = process.argv.includes("--dry-run");
const ROOT = process.cwd();
const FILES = {
 "pc/app/tts/config.py": "\"\"\"Text-to-speech settings from pc/config/system.yaml -> `tts:` section (Part 10 / patch 09d).\"\"\"\nfrom __future__ import annotations\n\nimport os\nfrom dataclasses import dataclass, fields\nfrom pathlib import Path\n\nimport yaml\n\nPC_ROOT = Path(__file__).resolve().parents[2]\nDEFAULT_CONFIG = PC_ROOT / \"config\" / \"system.yaml\"\n\n\nclass TTSConfigError(ValueError):\n    pass\n\n\n@dataclass\nclass TTSConfig:\n    engine: str = \"sapi\"      # sapi = the voices built into Windows. (piper may come later, same interface)\n    voice: str = \"\"           # part of a voice name, e.g. \"zira\" or \"david\"; \"\" = Windows default voice\n    rate: int = 0             # -10 (slow) .. 10 (fast); 0 = normal\n    volume: int = 100         # 0 .. 100\n    enabled: bool = True      # false = print replies instead of speaking them\n\n\ndef load_tts_config(path=None) -> TTSConfig:\n    path = Path(path or os.environ.get(\"HEYCOLE_SYSTEM_CONFIG\") or DEFAULT_CONFIG)\n    raw = {}\n    if path.exists():\n        raw = (yaml.safe_load(path.read_text(encoding=\"utf-8-sig\")) or {}).get(\"tts\") or {}\n    known = {f.name for f in fields(TTSConfig)}\n    # keys left over from the original placeholder block (engine: piper, voice_dir) are ignored\n    raw = {k: v for k, v in raw.items() if k in known}\n    cfg = TTSConfig(**raw)\n    if str(cfg.engine).lower() == \"piper\":\n        cfg.engine = \"sapi\"   # Piper is not installed in this build; fall back to Windows voices\n    if cfg.engine != \"sapi\":\n        raise TTSConfigError(f\"tts.engine must be 'sapi' (got '{cfg.engine}')\")\n    if not -10 <= int(cfg.rate) <= 10:\n        raise TTSConfigError(\"tts.rate must be between -10 and 10\")\n    if not 0 <= int(cfg.volume) <= 100:\n        raise TTSConfigError(\"tts.volume must be between 0 and 100\")\n    return cfg\n",
 "pc/app/tts/speaker.py": "\"\"\"Speak short sentences with the voices built into Windows (SAPI). No model download.\n\n    from app.tts import Speaker\n    Speaker().say(\"Red light on.\")\n\nOrder of attempts: pywin32 (SAPI.SpVoice)  ->  PowerShell System.Speech  ->  print \"[say] ...\".\nSpeaking never raises: if every route fails the text is printed so the program keeps running.\n\nHalf-duplex: pass the AudioPipeline and the microphone is muted while speaking (plus the usual\nunmute tail), so Cole does not hear his own reply and treat it as a command.\n\"\"\"\nfrom __future__ import annotations\n\nimport logging\nimport subprocess\nimport sys\nimport time\nfrom typing import Optional\n\nfrom .config import TTSConfig, load_tts_config\n\nlog = logging.getLogger(\"heycole.tts\")\n\n\nclass Speaker:\n    def __init__(self, cfg: Optional[TTSConfig] = None, pipeline=None, printer=print):\n        self.cfg = cfg or load_tts_config()\n        self.pipeline = pipeline\n        self._print = printer\n        self._voice = None\n        self._backend = None      # \"pywin32\" | \"powershell\" | \"print\"\n\n    # ---- backends ----------------------------------------------------------\n    def _init_backend(self) -> str:\n        if self._backend:\n            return self._backend\n        if not self.cfg.enabled or not sys.platform.startswith(\"win\"):\n            self._backend = \"print\"\n            return self._backend\n        try:\n            import win32com.client   # type: ignore  (pywin32)\n            v = win32com.client.Dispatch(\"SAPI.SpVoice\")\n            v.Rate, v.Volume = int(self.cfg.rate), int(self.cfg.volume)\n            if self.cfg.voice:\n                want = self.cfg.voice.lower()\n                for tok in v.GetVoices():\n                    if want in tok.GetDescription().lower():\n                        v.Voice = tok\n                        break\n                else:\n                    log.warning(\"tts.voice '%s' not found; using the default Windows voice\", self.cfg.voice)\n            self._voice = v\n            self._backend = \"pywin32\"\n        except Exception as exc:   # pywin32 missing or COM error\n            log.info(\"pywin32 SAPI unavailable (%s); trying PowerShell\", exc)\n            self._backend = \"powershell\"\n        return self._backend\n\n    def _speak_pywin32(self, text: str) -> None:\n        self._voice.Speak(text)    # synchronous: returns when finished\n\n    def _speak_powershell(self, text: str) -> None:\n        safe = text.replace(\"'\", \"''\")\n        script = (\"Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; \"\n                  f\"$s.Rate = {int(self.cfg.rate)}; $s.Volume = {int(self.cfg.volume)}; \")\n        if self.cfg.voice:\n            script += (f\"try {{ $s.SelectVoice(($s.GetInstalledVoices() | ForEach-Object {{ $_.VoiceInfo.Name }} | \"\n                       f\"Where-Object {{ $_ -like '*{self.cfg.voice.replace(chr(39), '')}*' }} | Select-Object -First 1)) }} catch {{}}; \")\n        script += f\"$s.Speak('{safe}')\"\n        subprocess.run([\"powershell\", \"-NoProfile\", \"-Command\", script], check=True, timeout=30,\n                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n\n    # ---- public -----------------------------------------------------------\n    def say(self, text: str) -> None:\n        text = (text or \"\").strip()\n        if not text:\n            return\n        backend = self._init_backend()\n        pipe = self.pipeline\n        if pipe is not None and backend != \"print\":\n            pipe.mic.set_muted(True)\n        try:\n            if backend == \"pywin32\":\n                self._speak_pywin32(text)\n            elif backend == \"powershell\":\n                self._speak_powershell(text)\n            else:\n                self._print(f\"[say] {text}\")\n        except Exception as exc:\n            log.warning(\"speech failed (%s); printing instead\", exc)\n            self._print(f\"[say] {text}\")\n        finally:\n            if pipe is not None and backend != \"print\":\n                self._unmute(pipe)\n\n    def _unmute(self, pipe) -> None:\n        try:\n            time.sleep(pipe.cfg.unmute_tail_ms / 1000)\n            pipe.segmenter.reset()\n            for hook in getattr(pipe, \"_reset_hooks\", []):\n                try:\n                    hook()\n                except Exception:\n                    log.exception(\"reset hook failed\")\n        finally:\n            pipe.mic.set_muted(False)\n",
 "pc/app/tts/__main__.py": "\"\"\"python -m app.tts \"text to say\"   (defaults to a test sentence)\"\"\"\nimport sys\n\nfrom .speaker import Speaker\n\nif __name__ == \"__main__\":\n    Speaker().say(\" \".join(sys.argv[1:]) or \"Red light on.\")\n",
 "pc/app/interpreter/runner.py": "\"\"\"Carry out an Interpretation: send actions to the Pi, or read its state, and return what to say (patch 09d).\n\n    reply = await run_turn(interpretation, client, cfg)\n\nRules:\n  * ACTION     every action goes through HardwareClient.send() (validated again there). If one fails the\n               reply is the failure (\"I can't reach the hardware controller right now.\"), never \"Red light on.\"\n               The remaining actions are not sent after a failure.\n  * STATUS     asks the Pi (GET /state) and summarises it. If the Pi can't be reached, says so.\n  * others     (ambiguous / unknown) nothing is sent; the interpreter's own question or apology is the reply.\n\"\"\"\nfrom __future__ import annotations\n\nfrom typing import List\n\nfrom .config import InterpreterConfig\nfrom .parser import Interpretation, Kind\n\n\ndef _join(names: List[str]) -> str:\n    if len(names) <= 1:\n        return \"\".join(names)\n    return \", \".join(names[:-1]) + \" and \" + names[-1]\n\n\ndef status_reply(state: dict, cfg: InterpreterConfig) -> str:\n    \"\"\"Spoken summary of the Pi's /state: {'leds': {'led_1': True..}, 'buzzer_active': bool, 'tasks': [...]}.\"\"\"\n    state = state or {}\n    leds = state.get(\"leds\") or {}\n    tasks = set(state.get(\"tasks\") or [])\n    group_blink = \"all_leds\" in tasks\n    blinking = [d for d in sorted(leds) if d in tasks or group_blink]\n    solid = [d for d in sorted(leds) if leds[d] and d not in blinking]\n\n    def names(devs):\n        return [cfg.spoken_name(d).capitalize() if i == 0 else cfg.spoken_name(d) for i, d in enumerate(devs)]\n\n    parts: List[str] = []\n    if solid:\n        parts.append(f\"{_join(names(solid))} {'is' if len(solid) == 1 else 'are'} on.\")\n    if blinking:\n        parts.append(f\"{_join(names(blinking))} {'is' if len(blinking) == 1 else 'are'} blinking.\")\n    if state.get(\"buzzer_active\") or \"buzzer\" in tasks:\n        parts.append(\"The buzzer is sounding.\")\n    if not parts:\n        return \"Everything is off.\"\n    return \" \".join(parts)\n\n\nasync def run_turn(result: Interpretation, client, cfg: InterpreterConfig) -> str:\n    if result.kind is Kind.ACTION:\n        for action in result.actions:\n            res = await client.send({\"device\": action.device, \"action\": action.action})\n            if not res.ok:\n                return res.spoken_summary()\n        return result.reply\n    if result.kind is Kind.STATUS:\n        res = await client.get_state()\n        if not res.ok:\n            return res.spoken_summary()\n        return status_reply(res.pi_state or {}, cfg)\n    return result.reply\n",
 "pc/tests/test_tts.py": "import pytest\n\nfrom app.tts import Speaker, TTSConfig, TTSConfigError, load_tts_config\n\n\ndef test_prints_when_speech_is_disabled():\n    out = []\n    Speaker(TTSConfig(enabled=False), printer=out.append).say(\"Red light on.\")\n    assert out == [\"[say] Red light on.\"]\n\n\ndef test_empty_text_says_nothing():\n    out = []\n    Speaker(TTSConfig(enabled=False), printer=out.append).say(\"   \")\n    assert out == []\n\n\ndef test_failure_falls_back_to_printing():\n    out = []\n    sp = Speaker(TTSConfig(), printer=out.append)\n    sp._backend = \"pywin32\"\n\n    class Boom:\n        def Speak(self, t):\n            raise RuntimeError(\"no audio device\")\n    sp._voice = Boom()\n    sp.say(\"Beep.\")\n    assert out == [\"[say] Beep.\"]\n\n\nclass _Mic:\n    def __init__(self): self.calls = []\n    def set_muted(self, v): self.calls.append(v)\n\n\nclass _Seg:\n    resets = 0\n    def reset(self): _Seg.resets += 1\n\n\nclass _Cfg:\n    unmute_tail_ms = 0\n\n\nclass _Pipe:\n    def __init__(self):\n        self.mic, self.segmenter, self.cfg, self._reset_hooks = _Mic(), _Seg(), _Cfg(), []\n\n\ndef test_mic_is_muted_while_speaking_then_released():\n    pipe, spoken = _Pipe(), []\n    sp = Speaker(TTSConfig(), pipeline=pipe)\n    sp._backend = \"pywin32\"\n\n    class V:\n        def Speak(self, t): spoken.append((t, list(pipe.mic.calls)))\n    sp._voice = V()\n    sp.say(\"Red light on.\")\n    assert spoken == [(\"Red light on.\", [True])]      # muted before speaking\n    assert pipe.mic.calls == [True, False]            # and released afterwards\n\n\ndef test_mic_released_even_if_speech_fails():\n    pipe = _Pipe()\n    sp = Speaker(TTSConfig(), pipeline=pipe, printer=lambda *_: None)\n    sp._backend = \"powershell\"\n    sp._speak_powershell = lambda t: (_ for _ in ()).throw(RuntimeError(\"x\"))\n    sp.say(\"hi\")\n    assert pipe.mic.calls[-1] is False\n\n\ndef test_config_loads_from_repo_and_ignores_old_piper_keys(tmp_path):\n    assert load_tts_config().engine == \"sapi\"\n    p = tmp_path / \"s.yaml\"\n    p.write_text('tts:\\n  engine: \"piper\"\\n  voice_dir: \"./x\"\\n')\n    assert load_tts_config(p).engine == \"sapi\"\n\n\n@pytest.mark.parametrize(\"body\", [\"tts:\\n  rate: 99\\n\", \"tts:\\n  volume: 500\\n\", \"tts:\\n  engine: espeak\\n\"])\ndef test_config_rejects_bad(tmp_path, body):\n    p = tmp_path / \"s.yaml\"\n    p.write_text(body)\n    with pytest.raises(TTSConfigError):\n        load_tts_config(p)\n",
 "pc/tests/test_runner.py": "import asyncio\nimport json\n\nimport httpx\n\nfrom app.hardware_client import HardwareClient\nfrom app.interpreter import interpret\nfrom app.interpreter.config import InterpreterConfig\nfrom app.interpreter.runner import run_turn, status_reply\n\nCFG = InterpreterConfig()\nSTATE = {\"leds\": {\"led_1\": True, \"led_2\": True, \"led_3\": False}, \"buzzer_active\": False, \"tasks\": []}\n\n\nclass Pi:\n    def __init__(self, handler=None):\n        self.requests = []\n        self.handler = handler or self._default\n        self.transport = httpx.MockTransport(self._h)\n\n    def _default(self, req):\n        if req.method == \"GET\" and req.url.path == \"/state\":\n            return httpx.Response(200, json=STATE)\n        body = json.loads(req.content)\n        return httpx.Response(200, json={\"accepted\": True, \"device\": body[\"device\"], \"action\": body[\"action\"], \"state\": STATE})\n\n    def _h(self, req):\n        self.requests.append(req)\n        return self.handler(req)\n\n    def client(self):\n        return HardwareClient(\"pi.test\", backoff_seconds=0, retry_attempts=1, transport=self.transport)\n\n\ndef run(text, pi):\n    async def go():\n        async with pi.client() as c:\n            return await run_turn(interpret(text, CFG), c, CFG)\n    return asyncio.run(go())\n\n\ndef test_action_is_sent_and_confirmed():\n    pi = Pi()\n    assert run(\"turn on the red light\", pi) == \"Red light on.\"\n    assert [json.loads(r.content) for r in pi.requests] == [{\"device\": \"led_1\", \"action\": \"on\"}]\n\n\ndef test_several_actions_are_all_sent():\n    pi = Pi()\n    run(\"turn on the red light and beep\", pi)\n    assert [json.loads(r.content)[\"device\"] for r in pi.requests] == [\"led_1\", \"buzzer\"]\n\n\ndef test_status_question_reads_state_and_sends_no_action():\n    pi = Pi()\n    assert run(\"is the red light on\", pi) == \"Red light and green light are on.\"\n    assert [(r.method, r.url.path) for r in pi.requests] == [(\"GET\", \"/state\")]\n\n\ndef test_ambiguous_and_unknown_send_nothing():\n    pi = Pi()\n    assert run(\"turn on the light\", pi) == \"Which light? red, green or yellow?\"\n    assert \"Sorry\" in run(\"open the door\", pi)\n    assert pi.requests == []\n\n\ndef test_unreachable_pi_is_spoken_not_confirmed():\n    def down(req):\n        raise httpx.ConnectError(\"down\")\n    assert run(\"turn on the red light\", Pi(down)) == \"I can't reach the hardware controller right now.\"\n    assert run(\"which lights are on\", Pi(down)) == \"I can't reach the hardware controller right now.\"\n\n\ndef test_failure_stops_remaining_actions():\n    pi = Pi(lambda req: httpx.Response(503, json={\"detail\": \"fault\"}))\n    reply = run(\"turn on the red light and beep\", pi)\n    assert \"fault\" in reply and len(pi.requests) == 1\n\n\ndef test_status_wording():\n    off = {\"leds\": {\"led_1\": False, \"led_2\": False, \"led_3\": False}, \"buzzer_active\": False, \"tasks\": []}\n    assert status_reply(off, CFG) == \"Everything is off.\"\n    blink = {\"leds\": {\"led_1\": False, \"led_2\": True, \"led_3\": False}, \"buzzer_active\": True, \"tasks\": [\"led_2\", \"buzzer\"]}\n    assert status_reply(blink, CFG) == \"Green light is blinking. The buzzer is sounding.\"\n"
};
const EDITS = {
 "pc/app/interpreter/parser.py": {
  "marker": "STATE_QUESTION_RE",
  "pairs": [
   [
    "EVERYTHING_RE = re.compile(r\"\\beverything\\b\")\nLIGHT_RE = re.compile(r\"\\b(?:lights?|leds?|lamps?|bulbs?)\\b\")\nBUZZER_RE = re.compile(r\"\\b(?:buzzer|buzz|beeper|speaker|sound|noise)\\b\")\nNUMBERED_RE = re.compile(r\"\\b(?:lights?|leds?|lamps?|bulbs?)\\s*(?:number\\s*|no\\s*)?([1-3])\\b\")\n",
    "EVERYTHING_RE = re.compile(r\"\\beverything\\b\")\nLIGHT_RE = re.compile(r\"\\b(?:lights?|leds?|lamps?|bulbs?)\\b\")\nBUZZER_RE = re.compile(r\"\\b(?:buzzer|buzz|beeper)\\b\")   # \"speaker\", \"sound\", \"noise\" are NOT the buzzer (09d)\n# \"is the red light on?\", \"are the lights off\", \"does the buzzer work\" ask about state; they are not commands (09d)\nSTATE_QUESTION_RE = re.compile(\n    r\"^(?:is|are|was|were|does|has|isn't|aren't)\\b.*\\b(?:on|off|active|running|working|lit|blinking|beeping|ringing)\\b\")\nNUMBERED_RE = re.compile(r\"\\b(?:lights?|leds?|lamps?|bulbs?)\\s*(?:number\\s*|no\\s*)?([1-3])\\b\")\n"
   ],
   [
    "        return Interpretation(Kind.UNKNOWN, (), \"Sorry, I didn't catch that.\", norm)\n    canon = canonicalise(norm)\n    if STATUS_RE.search(norm) and not _has_verb(canonicalise(STATUS_RE.sub(\" \", norm))):\n        return Interpretation(Kind.STATUS, (), \"Let me check.\", norm)",
    "        return Interpretation(Kind.UNKNOWN, (), \"Sorry, I didn't catch that.\", norm)\n    canon = canonicalise(norm)\n    if STATE_QUESTION_RE.search(norm):\n        return Interpretation(Kind.STATUS, (), \"Let me check.\", norm)\n    if STATUS_RE.search(norm) and not _has_verb(canonicalise(STATUS_RE.sub(\" \", norm))):\n        return Interpretation(Kind.STATUS, (), \"Let me check.\", norm)"
   ]
  ]
 },
 "pc/app/interpreter/__main__.py": {
  "marker": "run_turn",
  "pairs": [
   [
    "    python -m app.interpreter \"turn on the red light\"    interpret one sentence\n    python -m app.interpreter shell                      type sentences, one per line (empty line quits)\n    python -m app.interpreter listen                     speak: wake word -> voice check -> text -> action\n\n`listen` only PRINTS the action it would send. Nothing is sent to the Pi yet.\nOptions for listen: --input N|name   --vad silero|energy   --no-verify (skip the voice check)\n\"\"\"\nimport argparse\nimport sys\n\nfrom .config import InterpreterConfigError, load_interpreter_config\nfrom .parser import Interpretation, Kind, interpret\n\n",
    "    python -m app.interpreter \"turn on the red light\"    interpret one sentence\n    python -m app.interpreter shell                      type sentences, one per line (empty line quits)\n    python -m app.interpreter listen                     speak: wake word -> voice check -> text -> Pi -> spoken reply\n\n`listen` SENDS the action to the Pi (pi_connection in system.yaml) and speaks the result.\nOptions for listen: --input N|name   --vad silero|energy   --no-verify (skip the voice check)\n                    --dry-run (print what would be sent; send nothing)   --mute (print replies, do not speak)\n\"\"\"\nimport argparse\nimport asyncio\nimport sys\n\nfrom .config import InterpreterConfigError, load_interpreter_config\nfrom .parser import Interpretation, Kind, interpret\nfrom .runner import run_turn\n\n"
   ],
   [
    "    from ..verification import (AttemptTracker, EcapaEmbedder, SpeakerVerifier, VoiceAuthStore,\n                                load_verification_config)\n    from ..wakeword import WakeGate, WakeWordDetector, load_wakeword_config\n",
    "    from ..verification import (AttemptTracker, EcapaEmbedder, SpeakerVerifier, VoiceAuthStore,\n                                load_verification_config)\n    from ..hardware_client import load_client\n    from ..tts import Speaker, load_tts_config\n    from ..wakeword import WakeGate, WakeWordDetector, load_wakeword_config\n"
   ],
   [
    "                     trim_before_s=scfg.wake_trim_before_s, trim_after_s=scfg.wake_trim_after_s)\n          if verifier else None)\n    print(det.description)\n    print(\"Say the wake phrase and a command. Nothing is sent to the Pi. Ctrl+C to stop.\")\n    pipe.start()\n    try:",
    "                     trim_before_s=scfg.wake_trim_before_s, trim_after_s=scfg.wake_trim_after_s)\n          if verifier else None)\n    tcfg = load_tts_config()\n    if a.mute:\n        tcfg.enabled = False\n    speaker = Speaker(tcfg, pipeline=pipe)\n    loop = asyncio.new_event_loop()          # one event loop for the whole session\n    client = None\n    if not a.dry_run:\n        client = load_client()               # raises a readable error if pi_connection.host is not set\n        ok = loop.run_until_complete(client.health())\n        print(f\"Pi at {client.base_url}: \" + (\"connected\" if ok else \"NOT reachable yet (will keep retrying)\"))\n    print(det.description)\n    print(\"Say the wake phrase and a command. \"\n          + (\"DRY RUN: nothing is sent to the Pi. \" if a.dry_run else \"Commands are sent to the Pi. \") + \"Ctrl+C to stop.\")\n    pipe.start()\n    try:"
   ],
   [
    "                text = tr.text if cmd.followup else strip_wake_phrase(tr.text, scfg.wake_phrase_names)\n            print(f'  HEARD   \"{text}\"')\n            show(interpret(text, cfg))\n    except KeyboardInterrupt:\n        print(\"\\nStopped.\")\n    finally:\n        pipe.stop()\n    return 0\n",
    "                text = tr.text if cmd.followup else strip_wake_phrase(tr.text, scfg.wake_phrase_names)\n            print(f'  HEARD   \"{text}\"')\n            result = interpret(text, cfg)\n            show(result)\n            if client is None:\n                reply = result.reply\n            else:\n                reply = loop.run_until_complete(run_turn(result, client, cfg))\n                if reply != result.reply:\n                    print(f'  RESULT  \"{reply}\"')\n            speaker.say(reply)\n    except KeyboardInterrupt:\n        print(\"\\nStopped.\")\n    finally:\n        pipe.stop()\n        if client is not None:\n            loop.run_until_complete(client.aclose())\n        loop.close()\n    return 0\n"
   ],
   [
    "    ap.add_argument(\"--vad\", choices=[\"silero\", \"energy\"])\n    ap.add_argument(\"--no-verify\", action=\"store_true\")\n    a = ap.parse_args(argv)\n    try:",
    "    ap.add_argument(\"--vad\", choices=[\"silero\", \"energy\"])\n    ap.add_argument(\"--no-verify\", action=\"store_true\")\n    ap.add_argument(\"--dry-run\", action=\"store_true\", help=\"listen: print actions, send nothing to the Pi\")\n    ap.add_argument(\"--mute\", action=\"store_true\", help=\"listen: print replies instead of speaking them\")\n    a = ap.parse_args(argv)\n    try:"
   ]
  ]
 },
 "pc/app/tts/__init__.py": {
  "marker": "Speaker",
  "pairs": [
   [
    "\"\"\"\nText-to-speech (Piper)\n\nStatus: not yet implemented.\nScheduled for: Part 10\n\nSee docs/TECHNICAL_PLAN.md and docs/PROGRESS.md for context.\n\"\"\"\n",
    "\"\"\"Text-to-speech (patch 09d): Windows SAPI voices, no download.\n\n    from app.tts import Speaker\n    Speaker().say(\"Red light on.\")\n\nTry it (inside pc\\\\):   python -m app.tts \"Red light on.\"\n\"\"\"\nfrom .config import TTSConfig, TTSConfigError, load_tts_config\nfrom .speaker import Speaker\n\n__all__ = [\"Speaker\", \"TTSConfig\", \"TTSConfigError\", \"load_tts_config\"]\n"
   ]
  ]
 },
 "pc/config/system.yaml": {
  "marker": "engine: sapi",
  "pairs": [
   [
    "  runtime: \"llama.cpp\"\n\ntts:\n  engine: \"piper\"\n  voice_dir: \"./data/models/tts/\"\n\nverification:",
    "  runtime: \"llama.cpp\"\n\ntts:                          # Part 10 / patch 09d: Windows built-in voices (SAPI), no download\n  engine: sapi\n  voice: \"\"                   # part of a voice name, e.g. \"zira\" or \"david\"; \"\" = Windows default\n  rate: 0                     # -10 (slow) .. 10 (fast)\n  volume: 100                 # 0 .. 100\n  enabled: true               # false = print replies instead of speaking\n\nverification:"
   ]
  ]
 },
 "pc/requirements.txt": {
  "marker": "pywin32",
  "pairs": [
   [
    "# not via pip — see docs/PROGRESS.md notes once Part 9 lands.\n\n# --- Part 10: TTS ---\npiper-tts>=1.2.0\n\n# --- Part 11: dashboard backend ---",
    "# not via pip — see docs/PROGRESS.md notes once Part 9 lands.\n\n# --- Part 10: TTS (Windows built-in voices; falls back to PowerShell, then to printing) ---\npywin32>=306; sys_platform == \"win32\"\n\n# --- Part 11: dashboard backend ---"
   ]
  ]
 },
 "pc/tests/test_interpreter.py": {
  "marker": "patch 09d",
  "pairs": [
   [
    "    assert \"led_1 -> on\" in out and \"Red light on.\" in out\n",
    "    assert \"led_1 -> on\" in out and \"Red light on.\" in out\n\n\n# ---------------- patch 09d: questions about state are never commands ----------------\n@pytest.mark.parametrize(\"text\", [\n    \"is the red light on\", \"is the buzzer on\", \"are the lights off\", \"is the speaker on\",\n    \"are all the lights on\", \"was the green light blinking\", \"is the red light on please\",\n])\ndef test_state_questions_are_status_not_actions(text):\n    r = interpret(text, CFG)\n    assert r.kind is Kind.STATUS and r.actions == ()\n\n\n@pytest.mark.parametrize(\"text\", [\"turn on the speaker\", \"turn the sound down\", \"what is that noise\"])\ndef test_speaker_sound_noise_are_not_the_buzzer(text):\n    r = interpret(text, CFG)\n    assert r.actions == () and not any(a.device == \"buzzer\" for a in r.actions)\n\n\n@pytest.mark.parametrize(\"text,expected\", [\n    (\"please buzz the buzzer\", [(\"buzzer\", \"beep\")]),\n    (\"turn on the buzzer\", [(\"buzzer\", \"beep\")]),\n    (\"turn the buzzer off\", [(\"buzzer\", \"stop\")]),\n    (\"sound the alarm\", [(\"buzzer\", \"siren\")]),\n])\ndef test_buzzer_commands_still_work(text, expected):\n    assert acts(text) == (Kind.ACTION, expected)\n"
   ]
  ]
 }
};

const p = (...a) => path.join(ROOT, ...a);
const log = (tag, msg) => console.log("  " + tag.padEnd(9) + " " + msg);
function die(msg) { console.error("\nERROR: " + msg); process.exit(1); }

for (const need of ["pc/app/interpreter/parser.py", "pc/app/hardware_client/client.py", "pc/config/system.yaml"]) {
  if (!fs.existsSync(p(need))) die("\"" + need + "\" not found. Run from the repo root, with patches 03 and 09c applied.");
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
let warnings = 0;
function editPairs(rel, marker, pairs) {
  const file = p(rel);
  if (!fs.existsSync(file)) { warnings++; return log("skip", rel + " (missing)"); }
  const cur = readText(file);
  if (cur.includes(marker)) return log("same", rel + " (already patched)");
  const eol = eolOf(cur);
  let next = cur;
  for (const [from, to] of pairs) {
    const a = toEol(from, eol);
    if (!next.includes(a)) {
      warnings++;
      return log("WARN", rel + ": expected text not found (file changed since 09c?), nothing changed in this file");
    }
    next = next.replace(a, () => toEol(to, eol));
  }
  log("update", rel);
  if (!DRY) fs.writeFileSync(file, next);
}

console.log("Patch 09d: actions to the Pi + spoken replies" + (DRY ? "  [dry run]" : "") + "\n");

for (const [rel, content] of Object.entries(FILES)) write(rel, content);
for (const [rel, e] of Object.entries(EDITS)) editPairs(rel, e.marker, e.pairs);

console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warnings ? "  " + warnings + " warning(s) above: send them to me." : "") + "\n\n" +
  "Next (PowerShell, from the repo root):\n" +
  "  cd pc\n" +
  "  pip install pywin32                      # optional: without it the PowerShell voice is used\n" +
  "  pytest -q tests/test_interpreter.py tests/test_tts.py tests/test_runner.py\n" +
  "  python -m app.tts \"Red light on.\"          # you should hear it\n" +
  "  python -m app.interpreter listen --dry-run   # same as before: prints only\n" +
  "  python -m app.interpreter listen             # for real: Pi + voice\n" +
  "Set pi_connection.host in pc/config/system.yaml (your Pi's IP) if it is still a placeholder.\n");
