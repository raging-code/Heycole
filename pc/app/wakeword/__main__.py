"""Wake-word test tool (Part 5).

    python -m app.wakeword download     fetch openWakeWord's feature models + the placeholder model
    python -m app.wakeword status       show which wake-word model will be used
    python -m app.wakeword test         live score meter - say the wake phrase, watch the bar
    python -m app.wakeword gate-test    full gate: wake phrase + command -> prints the command utterance

Options: --input N|name   --vad silero|energy   --threshold 0.5
"""
import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

from ..audio.config import PC_ROOT, load_audio_config
from ..audio.devices import AudioUnavailable, DeviceNotFound
from ..audio.pipeline import AudioPipeline
from ..audio.wavio import save_wav
from .config import WakeModelMissing, effective_mode, load_wakeword_config, phrase_description, resolve_model
from .detector import WakeWordDetector
from .gate import WakeGate


def cmd_download(wcfg, a):
    import openwakeword.utils as u
    names = [wcfg.placeholder_model] if wcfg.placeholder_model else []
    print("Downloading openWakeWord feature models" + (f" and '{names[0]}'" if names else "") + " ...")
    u.download_models(names)
    print("Done.")
    return 0


def cmd_status(wcfg, a):
    if effective_mode(wcfg) == "phrase":      # Part 13a: no trained model, so the phrase is recognised from speech-to-text
        print(f"Mode      : {wcfg.mode}  ->  {phrase_description(wcfg)}")
        print("Needs the speech model: python -m app.asr status")
        return 0
    spec, placeholder, desc = resolve_model(wcfg)
    print(f"Model     : {desc}")
    print(f"Threshold : {wcfg.threshold}   cooldown {wcfg.cooldown_seconds}s   framework {wcfg.inference_framework}")
    WakeWordDetector.from_config(wcfg)   # raises WakeModelMissing with a clear hint if files are absent
    print("openWakeWord is ready.")
    return 0


def _bar(v, width=30):
    n = int(min(1.0, v) * width)
    return "#" * n + "." * (width - n)


def cmd_test(wcfg, a):
    acfg = load_audio_config()
    _apply_audio_opts(acfg, a)
    det = WakeWordDetector.from_config(wcfg)
    pipe = AudioPipeline(acfg)
    hits = []

    def hook(frame, idx):
        ev = det.process(frame, idx)
        sys.stdout.write(f"\r score [{_bar(det.last_score)}] {det.last_score:4.2f}  best {det.max_score:4.2f}   ")
        sys.stdout.flush()
        if ev:
            hits.append(ev)
            sys.stdout.write(f"\n >>> WAKE detected (score {ev.score:.2f})\n")
    pipe.add_frame_hook(hook)
    print(det.description)
    print(f"Say the wake phrase. Detection at score >= {wcfg.threshold}. Ctrl+C to stop...")
    pipe.start()
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        pipe.stop()
    print(f"\n{len(hits)} detection(s). Highest score seen: {det.max_score:.2f}")
    return 0


def cmd_gate_test(wcfg, a):
    acfg = load_audio_config()
    _apply_audio_opts(acfg, a)
    det = WakeWordDetector.from_config(wcfg)
    pipe = AudioPipeline(acfg)
    gate = WakeGate(pipe, det, acfg,
                    on_wake=lambda ev: print(f"\n[wake] score {ev.score:.2f}"),
                    on_state=lambda s: print(f"[state] {s}"))
    out_dir = Path(acfg.debug_dir)
    if not out_dir.is_absolute():
        out_dir = PC_ROOT / out_dir
    print(det.description)
    print("Say the wake phrase followed by a command (or the phrase, a pause, then the command). Ctrl+C to stop.")
    pipe.start()
    try:
        while True:
            cmd = gate.get_command(timeout=0.5)
            if cmd:
                u = cmd.utterance
                name = datetime.now().strftime("cmd_%H%M%S.wav")
                save_wav(out_dir / name, u.audio, u.sample_rate)
                kind = "follow-up" if cmd.followup else f"{cmd.seconds_after_wake:.1f}s after wake word"
                print(f"COMMAND  {u.duration_s:.1f}s ({kind})  -> {name}   [ignored so far: {gate.ignored_utterances}]")
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        pipe.stop()
    return 0


def _apply_audio_opts(acfg, a):
    if a.input is not None:
        acfg.input_device = a.input
    if a.vad:
        acfg.vad_backend = a.vad


COMMANDS = {"download": cmd_download, "status": cmd_status, "test": cmd_test, "gate-test": cmd_gate_test}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m app.wakeword", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=COMMANDS)
    ap.add_argument("--input")
    ap.add_argument("--vad", choices=["silero", "energy"])
    ap.add_argument("--threshold", type=float)
    a = ap.parse_args(argv)
    try:
        wcfg = load_wakeword_config()
        if a.threshold:
            wcfg.threshold = a.threshold
        return COMMANDS[a.command](wcfg, a)
    except (WakeModelMissing, AudioUnavailable, DeviceNotFound, RuntimeError, ValueError) as exc:
        print(f"\nERROR: {exc}")
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
