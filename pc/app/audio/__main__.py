"""Audio test tool (Part 4).

    python -m app.audio devices
    python -m app.audio mic-test      [--seconds 10]   live level + speech meter
    python -m app.audio speaker-test                    plays a 1 s tone
    python -m app.audio listen                          prints each detected utterance, saves WAVs
    python -m app.audio loopback                        record one utterance, play it back

Options:  --input N|name  --output N|name  --vad silero|energy
"""
import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

from .config import PC_ROOT, load_audio_config
from .devices import AudioUnavailable, DeviceNotFound, list_devices, resolve_device
from .pipeline import AudioPipeline
from .speaker import Speaker, make_tone
from .wavio import save_wav


def cmd_devices(_cfg, _a):
    for d in list_devices():
        tags = ("IN " if d.max_input else "   ") + ("OUT" if d.max_output else "   ")
        dflt = " (default in)" if d.default_input else ""
        dflt += " (default out)" if d.default_output else ""
        print(f"[{d.index:>2}] {tags}  {d.name}  <{d.hostapi}>{dflt}")
    print("\nPick one with:  --input <index or part of name>   --output <index or part of name>")
    print("or set audio.input_device / audio.output_device in pc/config/system.yaml")
    return 0


def _bar(v, width=30):
    n = int(min(1.0, v) * width)
    return "#" * n + "." * (width - n)


def cmd_mic_test(cfg, a):
    def level(rms, prob, speaking):
        sys.stdout.write(f"\r mic [{_bar(rms * 8)}]  speech {prob:4.2f}  {'SPEAKING' if speaking else '        '} ")
        sys.stdout.flush()
    pipe = AudioPipeline(cfg, on_level=level)
    print(f"VAD: {pipe.vad.name}.  Talk normally for {a.seconds}s (Ctrl+C to stop)...")
    pipe.start()
    try:
        time.sleep(a.seconds)
    finally:
        pipe.stop()
        print(f"\ndropped frames: {pipe.mic.dropped_frames}, PortAudio status flags: {pipe.mic.status_flags}")
    return 0


def cmd_speaker_test(cfg, a):
    print("Playing a 440 Hz tone for 1 second...")
    Speaker(cfg).play(make_tone(440, 1.0, cfg.sample_rate), cfg.sample_rate)
    print("Done. If you heard nothing, try --output <index> from `devices`.")
    return 0


def cmd_listen(cfg, a):
    pipe = AudioPipeline(cfg)
    out_dir = Path(cfg.debug_dir)
    if not out_dir.is_absolute():
        out_dir = PC_ROOT / out_dir
    print(f"VAD: {pipe.vad.name}. Listening - speak, then pause. Ctrl+C to quit. WAVs -> {out_dir}")
    pipe.start()
    try:
        while True:
            utt = pipe.get_utterance(timeout=0.5)
            if utt:
                name = datetime.now().strftime("utt_%H%M%S_%f")[:-3] + ".wav"
                save_wav(out_dir / name, utt.audio, utt.sample_rate)
                print(f"utterance {utt.duration_s:4.1f}s  speech {utt.speech_ms}ms  ({utt.reason})  -> {name}")
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        pipe.stop()
    return 0


def cmd_loopback(cfg, a):
    pipe = AudioPipeline(cfg)
    print(f"VAD: {pipe.vad.name}. Say something, then stop talking...")
    pipe.start()
    try:
        utt = pipe.get_utterance(timeout=30)
        if not utt:
            print("Nothing heard in 30 s. Check the mic with `mic-test`.")
            return 1
        print(f"Heard {utt.duration_s:.1f}s. Playing it back (mic muted while playing)...")
        pipe.speak(utt.audio, utt.sample_rate)
    finally:
        pipe.stop()
    print("Done.")
    return 0


COMMANDS = {"devices": cmd_devices, "mic-test": cmd_mic_test, "speaker-test": cmd_speaker_test,
            "listen": cmd_listen, "loopback": cmd_loopback}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m app.audio", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=COMMANDS)
    ap.add_argument("--input")
    ap.add_argument("--output")
    ap.add_argument("--vad", choices=["silero", "energy"])
    ap.add_argument("--seconds", type=float, default=10)
    a = ap.parse_args(argv)
    try:
        cfg = load_audio_config()
        if a.input is not None:
            cfg.input_device = a.input
        if a.output is not None:
            cfg.output_device = a.output
        if a.vad:
            cfg.vad_backend = a.vad
        return COMMANDS[a.command](cfg, a)
    except (AudioUnavailable, DeviceNotFound, RuntimeError, ValueError) as exc:
        print(f"\nERROR: {exc}")
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
