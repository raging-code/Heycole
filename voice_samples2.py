"""Hear 3 MORE natural voices for Cole (much smoother than Piper). Run from the heycole\\pc folder:

    pip install edge-tts kokoro-onnx soundfile
    python voice_samples2.py

  Voice 1  Ava     online  (US woman, Microsoft neural voice: needs internet each time Cole speaks)
  Voice 2  Andrew  online  (US man, same engine)
  Voice 3  Heart   offline (US woman, Kokoro: runs on this PC; downloads ~90 MB once)

Each voice says a few Cole replies. Files are saved in data\\voice_samples2. Nothing in Cole is changed.
If one voice fails (no internet, blocked download) the others still play.
"""
import asyncio
import ctypes
import sys
import urllib.request
import wave
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parent / "data" / "voice_samples2"
LINES = [
    "Hi, I'm Cole. How can I help?",
    "Red light on.",
    "Okay, I've turned off all the lights.",
    "Sorry, I didn't catch that. Could you say it again?",
]
KOKORO_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
KOKORO_FILES = ["kokoro-v1.0.int8.onnx", "voices-v1.0.bin"]


def play_mp3(path: Path) -> None:
    if not sys.platform.startswith("win"):
        return print(f"    (not Windows: open {path} to listen)")
    mci = ctypes.windll.winmm.mciSendStringW
    mci('close cole', None, 0, 0)
    mci(f'open "{path}" type mpegvideo alias cole', None, 0, 0)
    mci('play cole wait', None, 0, 0)
    mci('close cole', None, 0, 0)


def play_wav(path: Path) -> None:
    try:
        import winsound
        winsound.PlaySound(str(path), winsound.SND_FILENAME)
    except ImportError:
        print(f"    (not Windows: open {path} to listen)")


def edge_voice(label: str, voice: str) -> None:
    import edge_tts
    print(f"\nVoice {label}")
    for i, text in enumerate(LINES, 1):
        mp3 = OUT / f"{voice}_{i}.mp3"
        asyncio.run(edge_tts.Communicate(text, voice).save(str(mp3)))
        print(f'  "{text}"')
        play_mp3(mp3)


def kokoro_voice(label: str, voice: str) -> None:
    from kokoro_onnx import Kokoro
    for f in KOKORO_FILES:
        if not (OUT / f).exists():
            print(f"Downloading {f} ...")
            urllib.request.urlretrieve(KOKORO_URL + f, OUT / f)
    k = Kokoro(str(OUT / KOKORO_FILES[0]), str(OUT / KOKORO_FILES[1]))
    print(f"\nVoice {label}")
    for i, text in enumerate(LINES, 1):
        samples, sr = k.create(text, voice=voice, speed=1.0, lang="en-us")
        wav = OUT / f"kokoro_{voice}_{i}.wav"
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes((np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes())
        print(f'  "{text}"')
        play_wav(wav)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    jobs = [
        ("1  Ava (online)", lambda: edge_voice("1  Ava (online)", "en-US-AvaMultilingualNeural")),
        ("2  Andrew (online)", lambda: edge_voice("2  Andrew (online)", "en-US-AndrewMultilingualNeural")),
        ("3  Heart (offline)", lambda: kokoro_voice("3  Heart (offline)", "af_heart")),
    ]
    for label, job in jobs:
        try:
            job()
        except Exception as exc:
            print(f"\nVoice {label} failed: {exc}")
    print(f"\nSaved in {OUT}. Tell me which number you like (1, 2 or 3).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
