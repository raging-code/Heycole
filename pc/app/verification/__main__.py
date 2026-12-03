"""Speaker-verification tool (Part 6).

    python -m app.verification download   fetch the ECAPA-TDNN model once (~80 MB, needs internet)
    python -m app.verification status     model + enrollment state
    python -m app.verification enroll     record your voice (5 sentences) and save the voiceprint
                                          (re-records any sample that doesn't match the others)
    python -m app.verification test       say things; see your score and which band each lands in
    python -m app.verification clear      delete the voiceprint (--yes to skip the question)

Options: --input N|name   --vad silero|energy
"""
import argparse
import sys

from ..audio.config import load_audio_config
from ..audio.devices import AudioUnavailable, DeviceNotFound
from ..audio.pipeline import AudioPipeline
from .config import VerificationConfigError, load_verification_config
from .embedder import EcapaEmbedder, SpeakerModelMissing, model_present
from .enroll import EnrollmentSession, run_enrollment
from .busy import VoiceJobFlag                                # Part 22
from .store import VoiceAuthStore, VoiceprintError
from .verifier import AttemptTracker, SpeakerVerifier


def _store(cfg):
    return VoiceAuthStore(cfg.resolve(cfg.voice_auth_db))


def _pipeline(a, end_silence_ms=None):
    acfg = load_audio_config()
    if end_silence_ms:
        acfg.end_silence_ms = end_silence_ms
    if a.input is not None:
        acfg.input_device = a.input
    if a.vad:
        acfg.vad_backend = a.vad
    return AudioPipeline(acfg)


def _drain(pipe):
    while pipe.get_utterance(timeout=0) is not None:
        pass


def cmd_download(cfg, a):
    print(f"Downloading {cfg.model_source} into {cfg.resolve(cfg.model_dir)} ...")
    EcapaEmbedder(cfg).download()
    print("Done.")
    return 0


def cmd_status(cfg, a):
    d = cfg.resolve(cfg.model_dir)
    print(f"Model     : {cfg.model_source}  ->  {'present' if model_present(d) else 'NOT downloaded (run: python -m app.verification download)'}")
    vp = _store(cfg).load()
    if vp:
        print(f"Enrolled  : yes, {vp.n_samples} samples, {vp.enrolled_at}")
    else:
        print("Enrolled  : no (run: python -m app.verification enroll)")
    print(f"Threshold : accept at score >= {cfg.acceptance_threshold}   lock after {cfg.consecutive_failures_to_lock} failed attempts")
    return 0


def cmd_enroll(cfg, a):
    emb = EcapaEmbedder(cfg)
    emb._ensure()     # fail early, before asking you to talk
    store = _store(cfg)
    if store.is_enrolled() and not a.yes:
        if input("A voiceprint already exists and will be replaced. Continue? [y/N] ").strip().lower() != "y":
            print("Cancelled.")
            return 0
    sess = EnrollmentSession(cfg, emb)
    pipe = _pipeline(a, end_silence_ms=1300)    # tolerate the pause after "Hey Cole,"

    def next_sample(prompt, n, total):
        _drain(pipe)
        print(f"\n[{n}/{total}] Say: \"{prompt}\"")
        utt = pipe.get_utterance(timeout=30)
        return None if utt is None else (utt.audio, utt.sample_rate)

    print(f"Enrollment: {cfg.enrollment_samples} sentences. Sit where you normally sit, in a quiet room.")
    print("Say each sentence in one go, at your normal volume.")
    flag = VoiceJobFlag.beside(cfg.resolve(cfg.voice_auth_db))    # Part 22: the running voice loop must not count these voices
    flag.begin("enroll")
    pipe.start()
    try:
        rep = run_enrollment(sess, next_sample, print)
    except KeyboardInterrupt:
        print("\nCancelled - nothing was saved.")
        return 1
    finally:
        flag.end()                                                # Part 22
        pipe.stop()
    print("\nHow consistent your samples are (higher = more consistent):")
    print("  " + "  ".join(f"{x:.2f}" for x in rep.loo_scores) + f"     min {rep.min_score:.2f}   mean {rep.mean_score:.2f}")
    for w in rep.warnings:
        print(f"  WARNING: {w}")
    if not rep.consistent and not a.force:
        print("\nNOT saved: your samples are too inconsistent to make a reliable voiceprint.")
        print("Check the microphone level (Windows Settings > System > Sound > your mic > Properties > Levels),")
        print("sit at your normal distance in a quiet room, and run enroll again. (--force saves it anyway.)")
        return 1
    sess.save(store)
    print("\nVoiceprint saved. Next: python -m app.verification test")
    if rep.suggested_threshold is not None:
        print(f"If you get rejected, set verification.acceptance_threshold to about {rep.suggested_threshold:.2f} in pc/config/system.yaml,")
    print("then ask someone else to speak in test mode and confirm they land well below it.")
    return 0


def cmd_test(cfg, a):
    vp = _store(cfg).load()
    if vp is None:
        print("No voiceprint yet. Run: python -m app.verification enroll")
        return 1
    verifier = SpeakerVerifier(cfg, EcapaEmbedder(cfg), vp)
    verifier.embedder._ensure()
    tracker = AttemptTracker(cfg.consecutive_failures_to_lock)
    pipe = _pipeline(a)
    print(f"Speak (anything, 1+ second). Accepted at score >= {cfg.acceptance_threshold}. Ctrl+C to stop.\n")
    scores = []
    flag = VoiceJobFlag.beside(cfg.resolve(cfg.voice_auth_db))    # Part 22
    flag.begin("test")
    pipe.start()
    try:
        while True:
            utt = pipe.get_utterance(timeout=0.5)
            if utt is None:
                continue
            r = verifier.verify_utterance(utt)
            locked = tracker.record(r)
            if r.score is not None:
                scores.append(r.score)
            print(f"  {r.describe():<60} failures {tracker.consecutive_failures}/{tracker.limit}" + ("  LOCKED" if locked else ""))
    except KeyboardInterrupt:
        pass
    finally:
        flag.end()                                                # Part 22
        pipe.stop()
    if scores:
        print(f"\n{len(scores)} scored: min {min(scores):.2f}  max {max(scores):.2f}  mean {sum(scores) / len(scores):.2f}")
    return 0


def cmd_clear(cfg, a):
    if not a.yes and input("Delete your voiceprint? [y/N] ").strip().lower() != "y":
        print("Cancelled.")
        return 0
    _store(cfg).clear()
    print("Voiceprint deleted.")
    return 0


COMMANDS = {"download": cmd_download, "status": cmd_status, "enroll": cmd_enroll, "test": cmd_test, "clear": cmd_clear}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m app.verification", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=COMMANDS)
    ap.add_argument("--input")
    ap.add_argument("--vad", choices=["silero", "energy"])
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--force", action="store_true", help="enroll: save even if the samples are inconsistent")
    a = ap.parse_args(argv)
    try:
        return COMMANDS[a.command](load_verification_config(), a)
    except (SpeakerModelMissing, VoiceprintError, VerificationConfigError, AudioUnavailable,
            DeviceNotFound, RuntimeError, ValueError) as exc:
        print(f"\nERROR: {exc}")
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
