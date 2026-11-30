"""Command interpreter tool (Part 9c).

    python -m app.interpreter "turn on the red light"    interpret one sentence
    python -m app.interpreter shell                      type sentences, one per line (empty line quits)
    python -m app.interpreter listen                     speak: wake word -> voice check -> text -> action

`listen` only PRINTS the action it would send. Nothing is sent to the Pi yet.
Options for listen: --input N|name   --vad silero|energy   --no-verify (skip the voice check)
"""
import argparse
import sys

from .config import InterpreterConfigError, load_interpreter_config
from .parser import Interpretation, Kind, interpret


def show(r: Interpretation) -> None:
    if r.kind is Kind.ACTION:
        for a in r.actions:
            print(f"  ACTION  {a.device} -> {a.action}")
    else:
        print(f"  {r.kind.value.upper()}")
    print(f'  say     "{r.reply}"')


def cmd_one(cfg, text):
    show(interpret(text, cfg))
    return 0


def cmd_shell(cfg):
    print("Type a command (empty line to quit).")
    while True:
        try:
            line = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            return 0
        show(interpret(line, cfg))


def cmd_listen(cfg, a):
    from ..asr import Outcome, Transcriber, VoiceInput, load_asr_config
    from ..asr.wake_phrase import strip_wake_phrase
    from ..asr.wake_trim import trim_command
    from ..audio.config import load_audio_config
    from ..audio.pipeline import AudioPipeline
    from ..verification import (AttemptTracker, EcapaEmbedder, SpeakerVerifier, VoiceAuthStore,
                                load_verification_config)
    from ..wakeword import WakeGate, WakeWordDetector, load_wakeword_config

    acfg = load_audio_config()
    if a.input is not None:
        acfg.input_device = a.input
    if a.vad:
        acfg.vad_backend = a.vad
    scfg = load_asr_config()
    transcriber = Transcriber(scfg)
    print("Loading speech model ...")
    print(f"  ready in {transcriber.warmup():.1f} s")
    verifier = tracker = None
    if not a.no_verify:
        vcfg = load_verification_config()
        vp = VoiceAuthStore(vcfg.resolve(vcfg.voice_auth_db)).load()
        if vp is None:
            print("No voiceprint yet: run  python -m app.verification enroll  (or use --no-verify).")
            return 1
        verifier = SpeakerVerifier(vcfg, EcapaEmbedder(vcfg), vp)
        verifier.embedder._ensure()
        tracker = AttemptTracker(vcfg.consecutive_failures_to_lock)
    det = WakeWordDetector.from_config(load_wakeword_config())
    pipe = AudioPipeline(acfg)
    gate = WakeGate(pipe, det, acfg, on_wake=lambda ev: print(f"\n[wake] score {ev.score:.2f}"))
    vi = (VoiceInput(verifier, tracker, transcriber, scfg.wake_phrase_names, trim=scfg.wake_trim,
                     trim_before_s=scfg.wake_trim_before_s, trim_after_s=scfg.wake_trim_after_s)
          if verifier else None)
    print(det.description)
    print("Say the wake phrase and a command. Nothing is sent to the Pi. Ctrl+C to stop.")
    pipe.start()
    try:
        while True:
            cmd = gate.get_command(timeout=0.5)
            if not cmd:
                continue
            if vi:
                o = vi.process(cmd)
                if o.kind is not Outcome.COMMAND:
                    print(f"  {o.kind.value.upper()}: {o.hint}")
                    continue
                text = o.text
            else:
                u = cmd.utterance
                t = trim_command(cmd, scfg.wake_trim_before_s, scfg.wake_trim_after_s) if scfg.wake_trim else None
                tr = transcriber.transcribe(t.audio if t else u.audio, u.sample_rate)
                if not tr.ok:
                    print(f"  (nothing usable: {tr.reason})")
                    continue
                text = tr.text if cmd.followup else strip_wake_phrase(tr.text, scfg.wake_phrase_names)
            print(f'  HEARD   "{text}"')
            show(interpret(text, cfg))
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        pipe.stop()
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m app.interpreter", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", help='"shell", "listen", or the sentence to interpret')
    ap.add_argument("--input")
    ap.add_argument("--vad", choices=["silero", "energy"])
    ap.add_argument("--no-verify", action="store_true")
    a = ap.parse_args(argv)
    try:
        cfg = load_interpreter_config()
        if a.what == "shell":
            return cmd_shell(cfg)
        if a.what == "listen":
            return cmd_listen(cfg, a)
        return cmd_one(cfg, a.what)
    except InterpreterConfigError as exc:
        print(f"\nERROR: {exc}")
        return 1
    except Exception as exc:   # audio / model errors from `listen` get a readable message
        from ..asr import ASRModelMissing
        from ..audio.devices import AudioUnavailable, DeviceNotFound
        if isinstance(exc, (ASRModelMissing, AudioUnavailable, DeviceNotFound, RuntimeError, ValueError, FileNotFoundError)):
            print(f"\nERROR: {exc}")
            return 1
        raise


if __name__ == "__main__":
    sys.exit(main())
