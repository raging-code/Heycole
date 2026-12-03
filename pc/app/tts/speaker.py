"""Speak short sentences (Parts 10 and 19).

Two engines, chosen by `tts.engine` in system.yaml:

    edge   a natural neural voice (default voice: Andrew). Needs internet the first time a sentence is spoken; every
           sentence is then kept in pc/data/tts_cache, so repeats ("Red light on.") are instant and work offline.
           Needs:  pip install edge-tts
    sapi   the voices built into Windows. No download, no internet, but they sound robotic.

If the neural voice fails for any reason (no internet, edge-tts missing, no audio device) Cole speaks that sentence with
the Windows voice instead, so he never goes silent. SAPI order: pywin32 -> PowerShell System.Speech -> print "[say] ...".
Speaking never raises: if every route fails the text is printed so the program keeps running.

Half-duplex: pass the AudioPipeline and the microphone is muted while speaking (plus the usual
unmute tail), so Cole does not hear his own reply and treat it as a command. The sentence is made BEFORE the
microphone is muted, so the time spent waiting for the internet is not spent deaf.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import subprocess
import threading
import sys
import time
from pathlib import Path
from typing import Optional

from .config import TTSConfig, load_tts_config

log = logging.getLogger("heycole.tts")

PC_ROOT = Path(__file__).resolve().parents[2]
CACHE_KEEP = 300             # newest sentences kept on disk
EDGE_TIMEOUT_S = 12.0
MIN_MP3_BYTES = 500          # anything smaller is an error page / empty answer, not speech


def cache_dir() -> Path:
    return Path(os.environ.get("HEYCOLE_TTS_CACHE") or (PC_ROOT / "data" / "tts_cache"))


def play_mp3(path) -> None:
    """Play an mp3 and wait until it ends (Windows MCI: no extra package needed)."""
    import ctypes
    mci = ctypes.windll.winmm.mciSendStringW
    alias = f"cole{os.getpid()}"
    mci(f"close {alias}", None, 0, 0)
    err = mci(f'open "{path}" type mpegvideo alias {alias}', None, 0, 0)
    if err:
        raise RuntimeError(f"cannot open the audio file (MCI error {err})")
    try:
        err = mci(f"play {alias} wait", None, 0, 0)
        if err:
            raise RuntimeError(f"cannot play the audio (MCI error {err})")
    finally:
        mci(f"close {alias}", None, 0, 0)


class Speaker:
    def __init__(self, cfg: Optional[TTSConfig] = None, pipeline=None, printer=print):
        self.cfg = cfg or load_tts_config()
        self.pipeline = pipeline
        self._print = printer
        self._voice = None
        self._backend = None      # "edge" | "pywin32" | "powershell" | "print"
        self._sapi = None         # the Windows voice route, set up when first needed

    # ---- Windows voices (SAPI) ---------------------------------------------
    def _init_sapi(self) -> str:
        if self._sapi:
            return self._sapi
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
            self._sapi = "pywin32"
        except Exception as exc:   # pywin32 missing or COM error
            log.info("pywin32 SAPI unavailable (%s); trying PowerShell", exc)
            self._sapi = "powershell"
        return self._sapi

    def _init_backend(self) -> str:
        if self._backend:
            return self._backend
        if not self.cfg.enabled or not sys.platform.startswith("win"):
            self._backend = "print"
        elif getattr(self.cfg, "engine", "sapi") == "edge":
            try:
                import edge_tts  # noqa: F401
                self._backend = "edge"
            except ImportError:
                log.warning("edge-tts is not installed (pip install edge-tts); using the Windows voice")
                print("  Note: the natural voice needs:  pip install edge-tts   (using the Windows voice for now)")
                self._backend = self._init_sapi()
        else:
            self._backend = self._init_sapi()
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

    def _speak_windows_voice(self, text: str) -> None:
        if (self._sapi or self._init_sapi()) == "pywin32":
            self._speak_pywin32(text)
        else:
            self._speak_powershell(text)

    # ---- natural voice (edge-tts) ------------------------------------------
    def _edge_settings(self):
        voice = getattr(self.cfg, "edge_voice", "") or "en-US-AndrewMultilingualNeural"
        rate = f"{int(self.cfg.rate) * 3:+d}%"            # tts.rate -10..10  ->  -30%..+30%
        volume = f"{int(self.cfg.volume) - 100:+d}%"      # tts.volume 0..100 ->  -100%..+0%
        return voice, rate, volume

    def _edge_file(self, text: str) -> Path:
        """The mp3 for this sentence: from the cache, or made now (needs internet)."""
        voice, rate, volume = self._edge_settings()
        d = cache_dir()
        path = d / (hashlib.sha1(f"{voice}|{rate}|{volume}|{text}".encode("utf-8")).hexdigest() + ".mp3")
        if path.exists() and path.stat().st_size >= MIN_MP3_BYTES:
            return path
        import edge_tts
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / f".{path.name}.{os.getpid()}.{threading.get_ident()}.part"      # Part 23: safe if two threads make the same sentence

        async def make():
            await asyncio.wait_for(edge_tts.Communicate(text, voice, rate=rate, volume=volume).save(str(tmp)),
                                   EDGE_TIMEOUT_S)
        try:
            asyncio.run(make())
            if not tmp.exists() or tmp.stat().st_size < MIN_MP3_BYTES:
                raise RuntimeError("the voice service returned no audio")
            os.replace(tmp, path)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
        self._trim_cache(d)
        return path

    @staticmethod
    def _trim_cache(d: Path) -> None:
        try:
            files = sorted((f for f in d.glob("*.mp3")), key=lambda f: f.stat().st_mtime, reverse=True)
            for f in files[CACHE_KEEP:]:
                f.unlink()
        except OSError:
            pass

    def _speak_edge(self, text: str, path: Optional[Path]) -> None:
        if path is not None:
            try:
                play_mp3(path)
                return
            except Exception as exc:
                log.warning("could not play the natural voice (%s); using the Windows voice", exc)
        self._speak_windows_voice(text)

    # ---- public -----------------------------------------------------------
    def prewarm(self, texts) -> None:
        """Part 23: make the sound file for each sentence now (run this in a background thread), so the first time Cole
        says it there is no wait for the internet. Stops quietly at the first failure (offline): say() then works as before."""
        try:
            if self._init_backend() != "edge":
                return
            for t in texts:
                self._edge_file(str(t).strip())
        except Exception:
            return

    def say(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        backend = self._init_backend()
        pipe = self.pipeline
        prepared = None
        if backend == "edge":
            try:
                prepared = self._edge_file(text)        # before the microphone is muted
            except Exception as exc:
                log.warning("natural voice unavailable (%s); using the Windows voice for this sentence", exc)
        if pipe is not None and backend != "print":
            pipe.mic.set_muted(True)
        try:
            if backend == "edge":
                self._speak_edge(text, prepared)
            elif backend == "pywin32":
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
