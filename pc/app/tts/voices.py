"""List the speaking voices installed in Windows (Part 11F), for the dashboard's voice picker.

Uses PowerShell's System.Speech, the same route the speaker falls back to. Returns [] on any other system or
on any problem; it never raises.
"""
from __future__ import annotations

import subprocess
import sys
from typing import Callable, List

_SCRIPT = ("Add-Type -AssemblyName System.Speech; "
           "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() | "
           "ForEach-Object { $_.VoiceInfo.Name }")
MAX_VOICES = 50
MAX_NAME_CHARS = 80


def parse_voice_names(text: str) -> List[str]:
    names: List[str] = []
    for line in (text or "").splitlines():
        name = line.strip()
        if name and len(name) <= MAX_NAME_CHARS and name not in names:
            names.append(name)
    return names[:MAX_VOICES]


def list_voices(run: Callable = subprocess.run, platform: str = sys.platform, timeout: float = 10.0) -> List[str]:
    if not platform.startswith("win"):
        return []
    try:
        res = run(["powershell", "-NoProfile", "-Command", _SCRIPT], capture_output=True, text=True,
                  timeout=timeout)
        if getattr(res, "returncode", 1) != 0:
            return []
        return parse_voice_names(res.stdout)
    except Exception:
        return []
