"""Speak short sentences with the voices built into Windows (SAPI). No model download.

    from app.tts import Speaker
    Speaker().say("Red light on.")

Order of attempts: pywin32 (SAPI.SpVoice)  ->  PowerShell System.Speech  ->  print "[say] ...".
Speaking never raises: if every route fails the text is printed so the program keeps running.

Half-duplex: pass the AudioPipeline and the microphone is muted while speaking (plus the usual
unmute tail), so Cole does not hear his own reply and treat it as a command.
"""
from __future__ import annotations

import logging
import subprocess
import sys
import time
from typing import Optional

from .config import TTSConfig, load_tts_config

log = logging.getLogger("heycole.tts")


class Speaker:
    def __init__(self, cfg: Optional[TTSConfig] = None, pipeline=None, printer=print):
        self.cfg = cfg or load_tts_config()
        self.pipeline = pipeline
        self._print = printer
        self._voice = None
        self._backend = None      # "pywin32" | "powershell" | "print"

    # ---- backends ----------------------------------------------------------
    def _init_backend(self) -> str:
        if self._backend:
            return self._backend
        if not self.cfg.enabled or not sys.platform.startswith("win"):
            self._backend = "print"
            return self._backend
        try:
            import win32com.client   # type: ignore  (pywin32)
            v = win32com.client.Dispatch("SAPI.SpVoice")
            v.Rate, v.Volume = int(self.cfg.rate), int(self.cfg.volume)
            if self.cfg.voice:
                want = self.cfg.voice.lower()
                for tok in v.GetVoices():
                    if want in tok.GetDescription().lower():
                        v.Voice = tok
                        break
                else:
                    log.warning("tts.voice '%s' not found; using the default Windows voice", self.cfg.voice)
            self._voice = v
            self._backend = "pywin32"
        except Exception as exc:   # pywin32 missing or COM error
            log.info("pywin32 SAPI unavailable (%s); trying PowerShell", exc)
            self._backend = "powershell"
        return self._backend

    def _speak_pywin32(self, text: str) -> None:
        self._voice.Speak(text)    # synchronous: returns when finished

    def _speak_powershell(self, text: str) -> None:
        safe = text.replace("'", "''")
        script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  f"$s.Rate = {int(self.cfg.rate)}; $s.Volume = {int(self.cfg.volume)}; ")
        if self.cfg.voice:
            script += (f"try {{ $s.SelectVoice(($s.GetInstalledVoices() | ForEach-Object {{ $_.VoiceInfo.Name }} | "
                       f"Where-Object {{ $_ -like '*{self.cfg.voice.replace(chr(39), '')}*' }} | Select-Object -First 1)) }} catch {{}}; ")
        script += f"$s.Speak('{safe}')"
        subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True, timeout=30,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # ---- public -----------------------------------------------------------
    def say(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        backend = self._init_backend()
        pipe = self.pipeline
        if pipe is not None and backend != "print":
            pipe.mic.set_muted(True)
        try:
            if backend == "pywin32":
                self._speak_pywin32(text)
            elif backend == "powershell":
                self._speak_powershell(text)
            else:
                self._print(f"[say] {text}")
        except Exception as exc:
            log.warning("speech failed (%s); printing instead", exc)
            self._print(f"[say] {text}")
        finally:
            if pipe is not None and backend != "print":
                self._unmute(pipe)

    def _unmute(self, pipe) -> None:
        try:
            time.sleep(pipe.cfg.unmute_tail_ms / 1000)
            pipe.segmenter.reset()
            for hook in getattr(pipe, "_reset_hooks", []):
                try:
                    hook()
                except Exception:
                    log.exception("reset hook failed")
        finally:
            pipe.mic.set_muted(False)
