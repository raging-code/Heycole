"""Speech-to-text tool (Part 9a).

    python -m app.asr download        fetch the Whisper model once (needs internet; small.en is ~500 MB)
    python -m app.asr status          show which model is configured and whether it is downloaded
    python -m app.asr file X.wav      transcribe a WAV file (e.g. one saved by wakeword gate-test)
    python -m app.asr listen          full chain: wake word -> your voice check -> text

Options for listen: --input N|name   --vad silero|energy   --no-verify (skip the voice check)
                    --save (write each command's full and wake-word-trimmed audio to data/audio_debug)
"""
import argparse
import sys
import time

from ..audio.config import load_audio_config
from ..audio.devices import AudioUnavailable, DeviceNotFound
from ..audio.pipeline import AudioPipeline
from .chain import Outcome, VoiceInput
from .config import ASRConfigError, load_asr_config
from .transcriber import ASRModelMissing, FasterWhisperBackend, Transcriber, model_present
from .wake_phrase import strip_wake_phrase
from .wake_trim import trim_command
from .wavfile import read_wav_16k


def cmd_download(cfg, a):
    print(f"Downloading faster-whisper '{cfg.model_size}' into {cfg.model_path()} ...")
    FasterWhisperBackend(cfg).download()
    if cfg.wake_model_size and cfg.wake_model_size != cfg.model_size:      # Part 14: the small wake-phrase model
        wcfg = cfg.wake_config()
        print(f"Downloading faster-whisper '{wcfg.model_size}' (wake phrase) into {wcfg.model_path()} ...")
        FasterWhisperBackend(wcfg).download()
    print("Done.")
    return 0


def cmd_status(cfg, a):
    ok = model_present(cfg.model_path())
    print(f"Model    : faster-whisper {cfg.model_size}  ({cfg.device}, {cfg.compute_type}, beam {cfg.beam_size})  ->  "
          + ("present" if ok else "NOT downloaded (run: python -m app.asr download)"))
    if cfg.wake_model_size and cfg.wake_model_size != cfg.model_size:      # Part 14
        wok = model_present(cfg.wake_config().model_path())
        print(f"Wake     : faster-whisper {cfg.wake_model_size}  ->  " + ("present" if wok else "NOT downloaded (run: python -m app.asr download)"))
    print(f"Language : {cfg.language or 'auto-detect'}")
    return 0


def cmd_file(cfg, a):
    if not a.path:
        print("Usage: python -m app.asr file path\\to\\audio.wav")
        return 1
    audio, rate = read_wav_16k(a.path)
    t = Transcriber(cfg)
    print("Loading model ...")
    t.warmup()
    tr = t.transcribe(audio, rate)
    print(f'Heard   : "{tr.text}"' if tr.ok else f"Heard   : (nothing usable: {tr.reason})")
    print(f"Command : \"{strip_wake_phrase(tr.text, cfg.wake_phrase_names)}\"" if tr.ok else "")
    print(f"Audio {tr.duration_s:.1f} s, transcribed in {tr.processing_s:.2f} s")
    return 0


def _cut_note(cut_s, utt):
    return f"   [wake word cut: {cut_s:.2f} s of {utt.duration_s:.2f} s]" if cut_s > 0 else ""


def _save_debug(acfg, utt, cmd, cfg):
    """Write the full utterance and the trimmed audio so you can listen to where the cut fell."""
    from pathlib import Path

    from ..audio.config import PC_ROOT
    from ..audio.wavio import save_wav
    base = Path(acfg.debug_dir)
    base = base if base.is_absolute() else PC_ROOT / base
    stamp = time.strftime("%H%M%S")
    save_wav(base / f"trim_{stamp}_full.wav", utt.audio, utt.sample_rate)
    t = trim_command(cmd, cfg.wake_trim_before_s, cfg.wake_trim_after_s)
    save_wav(base / f"trim_{stamp}_cut.wav", t.audio, utt.sample_rate)
    print(f"  saved trim_{stamp}_full.wav and trim_{stamp}_cut.wav in {base}  (cut method: {t.method})")


def cmd_listen(cfg, a):
    from ..verification import (AttemptTracker, EcapaEmbedder, SpeakerVerifier, VoiceAuthStore,
                                load_verification_config)
    from ..wakeword import WakeGate, WakeWordDetector, load_wakeword_config

    acfg = load_audio_config()
    if a.input is not None:
        acfg.input_device = a.input
    if a.vad:
        acfg.vad_backend = a.vad
    transcriber = Transcriber(cfg)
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
    vi = (VoiceInput(verifier, tracker, transcriber, cfg.wake_phrase_names, trim=cfg.wake_trim,
                     trim_before_s=cfg.wake_trim_before_s, trim_after_s=cfg.wake_trim_after_s)
          if verifier else None)
    print(det.description)
    print("Say the wake phrase and a command. Ctrl+C to stop.")
    pipe.start()
    try:
        while True:
            cmd = gate.get_command(timeout=0.5)
            if not cmd:
                continue
            u = cmd.utterance
            if a.save:
                _save_debug(acfg, u, cmd, cfg)
            if vi:
                o = vi.process(cmd)
                score = "" if o.verification.score is None else f" (voice score {o.verification.score:.2f})"
                if o.kind is Outcome.COMMAND:
                    print(f'  COMMAND: "{o.text}"{score}   [{o.transcript.processing_s:.2f} s]{_cut_note(o.cut_s, u)}')
                    if o.transcript.text != o.text:
                        print(f'           (Whisper heard: "{o.transcript.text}")')
                else:
                    print(f"  {o.kind.value.upper()}: {o.hint}{score}")
            else:
                t = (trim_command(cmd, cfg.wake_trim_before_s, cfg.wake_trim_after_s) if cfg.wake_trim
                     else None)
                audio = t.audio if t else u.audio
                tr = transcriber.transcribe(audio, u.sample_rate)
                text = tr.text if cmd.followup else strip_wake_phrase(tr.text, cfg.wake_phrase_names)
                print(f'  COMMAND: "{text}"   [{tr.processing_s:.2f} s]{_cut_note(t.cut_s if t else 0.0, u)}'
                      if tr.ok else f"  (nothing usable: {tr.reason})")
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        pipe.stop()
    return 0


COMMANDS = {"download": cmd_download, "status": cmd_status, "file": cmd_file, "listen": cmd_listen}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m app.asr", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=COMMANDS)
    ap.add_argument("path", nargs="?")
    ap.add_argument("--input")
    ap.add_argument("--vad", choices=["silero", "energy"])
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--save", action="store_true")
    a = ap.parse_args(argv)
    try:
        return COMMANDS[a.command](load_asr_config(), a)
    except (ASRModelMissing, ASRConfigError, AudioUnavailable, DeviceNotFound, FileNotFoundError,
            RuntimeError, ValueError) as exc:
        print(f"\nERROR: {exc}")
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
