"""Hear 3 natural voices for Cole. Run from the heycole\\pc folder:

    pip install piper-tts
    python voice_samples.py

It downloads three free Piper voices once (about 60-120 MB each, needs internet), then plays each one saying a few
Cole replies and saves the .wav files in data\\voice_samples so you can replay them. Nothing in Cole is changed.
"""
import subprocess
import sys
import wave
from pathlib import Path

VOICES = [
    ("1  Amy    (US woman, warm and clear)", "en_US-amy-medium"),
    ("2  Ryan   (US man, natural and relaxed)", "en_US-ryan-high"),
    ("3  Jenny  (UK woman, soft and friendly)", "en_GB-jenny_dioco-medium"),
]
LINES = [
    "Hi, I'm Cole. How can I help?",
    "Red light on.",
    "Okay, I've turned off all the lights.",
    "Sorry, I didn't catch that. Could you say it again?",
]
OUT = Path(__file__).resolve().parent / "data" / "voice_samples"


def play(path: Path) -> None:
    try:
        import winsound
        winsound.PlaySound(str(path), winsound.SND_FILENAME)
    except ImportError:
        print(f"    (not Windows: open {path} to listen)")


def main() -> int:
    try:
        from piper import PiperVoice
    except ImportError:
        print("Run this first:  pip install piper-tts")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    for label, name in VOICES:
        if not (OUT / f"{name}.onnx").exists():
            print(f"Downloading {name} ...")
            r = subprocess.run([sys.executable, "-m", "piper.download_voices", "--download-dir", str(OUT), name])
            if r.returncode != 0 or not (OUT / f"{name}.onnx").exists():
                print(f"  could not download {name}; skipping")
                continue
        voice = PiperVoice.load(str(OUT / f"{name}.onnx"))
        print(f"\nVoice {label}")
        for i, text in enumerate(LINES, 1):
            wav = OUT / f"{name}_{i}.wav"
            with wave.open(str(wav), "wb") as f:
                voice.synthesize_wav(text, f)
            print(f'  "{text}"')
            play(wav)
    print(f"\nSaved in {OUT}. Tell me which number you like (1, 2 or 3).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
