"""Command interpreter tool (Part 9c).

    python -m app.interpreter "turn on the red light"    interpret one sentence
    python -m app.interpreter shell                      type sentences, one per line (empty line quits)
    python -m app.interpreter listen                     speak: wake word -> voice check -> text -> Pi -> spoken reply

`listen` SENDS the action to the Pi (pi_connection in system.yaml) and speaks the result.
Options for listen: --input N|name   --vad silero|energy   --no-verify (skip the voice check)
                    --no-dashboard (do not publish live events to the dashboard)
                    --no-ptt (switch off the dashboard Hold-to-talk button)   --ptt-verify (voice check for it too)
                    --dry-run (print what would be sent; send nothing)   --mute (print replies, do not speak)
"""
import argparse
import asyncio
import sys
import time

from .config import InterpreterConfigError, load_interpreter_config
from .parser import Interpretation, Kind, interpret
from .runner import run_turn


def show(r: Interpretation) -> None:
    if r.kind is Kind.ACTION:
        for a in r.actions:
            span = f"  for {a.duration_seconds:g} s" if a.duration_seconds else ""
            print(f"  ACTION  {a.device} -> {a.action}{span}")
    else:
        print(f"  {r.kind.value.upper()}")
    print(f'  say     "{r.reply}"')


def cmd_one(cfg, text):
    from ..commands import CommandStore, understand
    store = CommandStore()
    try:
        show(understand(text, cfg, store))
    finally:
        store.close()
    return 0


def cmd_shell(cfg):
    from ..commands import CommandStore, understand
    store = CommandStore()
    print("Type a command (empty line to quit). You can teach one too: when I say party mode, blink all lights.")
    try:
        while True:
            try:
                line = input("> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            if not line:
                return 0
            show(understand(line, cfg, store))
    finally:
        store.close()


def cmd_listen(cfg, a):
    from ..commands import CommandStore, understand
    from ..asr import Outcome, Transcriber, VoiceInput, load_asr_config
    from ..asr.wake_phrase import strip_wake_phrase
    from ..asr.wake_trim import trim_command
    from ..audio.config import load_audio_config
    from ..audio.pipeline import AudioPipeline
    from ..activity import Reporter, turn_events as ev
    from ..verification import (AttemptTracker, EcapaEmbedder, SpeakerVerifier, VoiceAuthStore,
                                load_verification_config)
    from ..hardware_client import load_client
    from ..credentials import UnlockWatcher
    from ..credentials.lock import LockState                # Part 21
    from ..verification.busy import VoiceJobFlag            # Part 22
    from ..verification.watch import VoiceprintWatcher    # Part 19
    from ..ptt import PttSignal, PushToTalk                  # Part 18: hold-to-talk button
    from ..wakeword.detector import WakeEvent
    from ..wakeword.gate import CommandUtterance
    from ..tts import Speaker, load_tts_config
    from ..wakeword import (PhraseGate, WakeGate, WakeWordDetector, effective_mode, load_wakeword_config,
                            phrase_description)

    acfg = load_audio_config()
    if a.input is not None:
        acfg.input_device = a.input
    if a.vad:
        acfg.vad_backend = a.vad
    scfg = load_asr_config()
    try:     # Part 23: load the big models side by side in the background instead of one after the other
        from ..startup import start_preload
        start_preload(scfg, None if a.no_verify else load_verification_config())
    except Exception:
        pass
    transcriber = Transcriber(scfg)
    print("Loading speech model ...")
    print(f"  ready in {transcriber.warmup():.1f} s")
    verifier = tracker = vwatch = None
    if not a.no_verify:
        vcfg = load_verification_config()
        vstore = VoiceAuthStore(vcfg.resolve(vcfg.voice_auth_db))
        vp = vstore.load()
        if vp is None:       # Part 19: stay up, but accept no voice until one is enrolled (no restart needed)
            print("No voiceprint enrolled: Cole will not obey any voice until you enrol one (dashboard, or  python -m app.verification enroll).")
        verifier = SpeakerVerifier(vcfg, EcapaEmbedder(vcfg), vp)
        verifier.embedder._ensure()
        getattr(verifier.embedder, "warmup", lambda: None)()      # Part 23: the first real voice check is not the slow one
        tracker = AttemptTracker(vcfg.consecutive_failures_to_lock, count_not_enrolled=True, voice_unlocks=False)   # Part 20 + 21: only the admin password unlocks
        vwatch = VoiceprintWatcher(vstore, verifier, tracker)     # Part 19: follows enrol / delete on the dashboard
    unlock = UnlockWatcher()     # Part 7: lets the admin password (dashboard or python -m app.credentials) unlock a locked Cole
    lockfile = LockState.beside(unlock.store.path)           # Part 21: the dashboard shows its lock screen from this file
    jobflag = VoiceJobFlag.beside(vcfg.resolve(vcfg.voice_auth_db)) if verifier else None    # Part 22: enrol / test running?
    job_note = False
    if tracker is not None and lockfile.is_locked():         # still locked from before this start
        tracker.locked = True
        tracker.consecutive_failures = tracker.limit
        print("Cole is LOCKED (from before). Unlock with the admin password on the dashboard, or  python -m app.credentials unlock")
    elif tracker is None:
        lockfile.set(False)
    wcfg = load_wakeword_config()
    phrase_mode = effective_mode(wcfg) == "phrase"     # Part 13a: no hey_cole.onnx -> recognise the phrase from the transcript
    det = None if phrase_mode else WakeWordDetector.from_config(wcfg)
    pipe = AudioPipeline(acfg)
    ptt = None                                   # Part 18: hold-to-talk (dashboard button). Off with --no-ptt
    if not a.no_ptt:
        ptt = PushToTalk(PttSignal(), acfg.sample_rate, acfg.frame_ms)
        pipe.add_frame_hook(ptt.feed)
        pipe.add_reset_hook(ptt.clear_pre_roll)
    rep = Reporter.disabled() if a.no_dashboard else Reporter.open()   # live events for the dashboard (11D)

    def on_wake(event):
        print(f"\n[wake] score {event.score:.2f}")
        ev.wake(rep, event)

    wake_tr = transcriber
    if phrase_mode and scfg.wake_model_size and scfg.wake_model_size != scfg.model_size:   # Part 14: a faster model just for "Hey Cole"
        wake_tr = Transcriber(scfg.wake_config())
        print(f"Loading wake-phrase model ({scfg.wake_model_size}) ...")
        print(f"  ready in {wake_tr.warmup():.1f} s")
    if phrase_mode:
        gate = PhraseGate(pipe, wake_tr, acfg, wcfg, scfg.wake_phrase_names, on_wake=on_wake,
                          on_heard=((lambda t, d: print(f'  (heard {d:.1f} s, transcribed in {gate.last_transcribe_s:.1f} s) "{t}"'))
                                    if wcfg.phrase_debug else None))
    else:
        gate = WakeGate(pipe, det, acfg, on_wake=on_wake)
    if phrase_mode:
        gate.reuse_transcript = wake_tr is transcriber      # the small model's text is only good enough to find "Hey Cole"
    fast_tr = None                  # Part 15: the small model also gets the first try at a command
    if scfg.fast_command_path and scfg.wake_model_size and scfg.wake_model_size != scfg.model_size:
        import dataclasses
        fast_tr = Transcriber(dataclasses.replace(scfg.wake_config(), initial_prompt=scfg.fast_command_prompt))   # Part 17: hint for LED words
        print(f"Loading fast command model ({scfg.wake_model_size}) ...")
        print(f"  ready in {fast_tr.warmup():.1f} s")
    vi = (VoiceInput(verifier, tracker, transcriber, scfg.wake_phrase_names, trim=scfg.wake_trim,
                     trim_before_s=scfg.wake_trim_before_s, trim_after_s=scfg.wake_trim_after_s,
                     fast_transcriber=fast_tr,
                     fast_accept=lambda t: understand(t, cfg, store).kind is Kind.ACTION)
          if verifier else None)
    tcfg = load_tts_config()
    if a.mute:
        tcfg.enabled = False
    speaker = Speaker(tcfg, pipeline=pipe)
    if tcfg.enabled:       # Part 23: make the usual replies ahead of time (background), so the first one is not slow
        import threading
        from ..startup import common_replies
        threading.Thread(target=getattr(speaker, "prewarm", lambda texts: None), args=(common_replies(cfg),),
                         name="tts-prewarm", daemon=True).start()
    if tcfg.enabled and sys.platform.startswith("win") and speaker._init_backend() == "powershell":
        print("  Note: spoken replies are slow (the PowerShell fallback adds 1-2 s to each). Fix: pip install pywin32")
    store = CommandStore()                   # learned phrases (commands.db)
    loop = asyncio.new_event_loop()          # one event loop for the whole session
    client = None
    if not a.dry_run:
        client = load_client()               # raises a readable error if pi_connection.host is not set
        ok = loop.run_until_complete(client.health())
        print(f"Pi at {client.base_url}: " + ("connected" if ok else "NOT reachable yet (will keep retrying)"))
    print(phrase_description(wcfg) if phrase_mode else det.description)
    print("Say the wake phrase and a command. "
          + ("DRY RUN: nothing is sent to the Pi. " if a.dry_run else "Commands are sent to the Pi. ") + "Ctrl+C to stop.")
    pipe.start()
    ptt_dirty = False                            # Part 18: a button turn just ran: drop what the mic cut out meanwhile
    ptt_quiet_until = 0.0
    ptt_announced = False
    if ptt is not None:
        ptt.start()
        print("Hold-to-talk: hold the button on the dashboard Overview page and speak (no wake phrase needed).")
    try:
        while True:
            if tracker is not None and tracker.locked and unlock.requested():
                tracker.reset()
                lockfile.set(False)                                  # Part 21
                print("\n[unlock] Unlocked with the admin password. Say the wake phrase again.")
                ev.unlocked(rep)
                ev.idle(rep)
            cmd = None
            via_ptt = False
            if ptt is not None:                          # Part 18: hold-to-talk
                if ptt.holding:
                    if not ptt_announced:
                        ptt_announced = True
                        print("\n[hold-to-talk] listening ...")
                        ev.wake(rep, WakeEvent(1.0, 0, "ptt"))
                    time.sleep(0.03)
                    continue
                ptt_announced = False
                if ptt_dirty or time.monotonic() < ptt_quiet_until:
                    if ptt_dirty:
                        ptt_dirty = False
                        ptt_quiet_until = time.monotonic() + 0.8
                    while pipe.get_utterance(timeout=0) is not None:     # speech from the button turn must not wake Cole again
                        pass
                    gate.reset()
                pu = ptt.take()
                if pu is not None:
                    ptt_dirty = True
                    via_ptt = True
                    print(f"[hold-to-talk] heard {pu.duration_s:.1f} s of audio")
                    cmd = CommandUtterance(pu, WakeEvent(1.0, pu.start_frame, "ptt"), followup=True,
                                           seconds_after_wake=pu.duration_s)
                elif ptt.take_short():
                    print("  (button released too fast: hold it while you speak)")
                    ev.idle(rep)
                    continue
            if cmd is None:
                cmd = gate.get_command(timeout=0.2 if ptt is not None else 0.5)
                if not cmd:
                    continue
            t_cmd = time.perf_counter()
            t_proc = 0.0
            if vi and (not via_ptt or a.ptt_verify):         # Part 18: the button skips the voice check (see --ptt-verify)
                if jobflag is not None and jobflag.active():     # Part 22: enrolling / testing a voice right now
                    if not job_note:
                        job_note = True
                        print("  (enrol / voice test is running: the voice check is paused. Nothing is counted, beeped or sent.)")
                    if tracker is not None and not tracker.locked:
                        tracker.reset()                          # forgive anything counted just before enrolment started
                    ev.idle(rep)
                    continue
                job_note = False
                note = vwatch.sync() if vwatch else None         # Part 19: voice deleted / enrolled since the last command?
                if note:
                    print(f"\n  [voice] {note}")
                o = vi.process(cmd)
                t_proc = time.perf_counter() - t_cmd
                ev.voice_check(rep, o)
                if tracker is not None and tracker.locked:           # Part 21: tell the dashboard (full-screen lock)
                    lockfile.set(True)
                vr = o.verification
                if vr.score is not None:       # Part 13d: the number behind ACCEPTED / REJECTED
                    secs = f", {vr.quality.duration_s:.1f} s of audio" if vr.quality else ""
                    print(f"  voice score {vr.score:.2f} (accepted at {vcfg.acceptance_threshold:.2f} or more{secs})")
                if o.kind is not Outcome.COMMAND:
                    q = o.verification.quality
                    extra = f" [{q.duration_s:.1f} s of audio]" if o.kind is Outcome.RETRY and q else ""
                    label = "UNRECOGNISED" if o.kind in (Outcome.REJECTED, Outcome.NOT_ENROLLED) else o.kind.value.upper()     # Part 24
                    print(f"  {label}: {o.hint}{extra}")
                    if o.kind in (Outcome.REJECTED, Outcome.NOT_ENROLLED, Outcome.LOCKED):
                        # Part 20: beep the Pi buzzer so you can hear that this voice was not recognised
                        beep = "repeated_beep" if o.kind is Outcome.LOCKED else "beep"
                        if client is None:
                            print(f"  (dry run: the buzzer would {beep.replace('_', ' ')})")
                        else:
                            try:
                                bres = loop.run_until_complete(client.send({"device": "buzzer", "action": beep}))
                                if not bres.ok:
                                    print(f"  (buzzer not sounded: {bres.message})")
                            except Exception as exc:
                                print(f"  (buzzer not sounded: {exc})")
                    ev.idle(rep)
                    continue
                text = o.text
            else:
                if via_ptt and tracker is not None and tracker.locked:     # Part 19: the button must not walk around the lock
                    print("  LOCKED: hold-to-talk is off while locked. Unlock with the admin password or the owner's voice.")
                    ev.idle(rep)
                    continue
                ev.voice_check_skipped(rep)
                u = cmd.utterance
                t = trim_command(cmd, scfg.wake_trim_before_s, scfg.wake_trim_after_s) if (scfg.wake_trim and not via_ptt) else None
                tr = None
                if via_ptt and fast_tr is not None:          # Part 18: the small model first, as for spoken commands
                    ft = fast_tr.transcribe(u.audio, u.sample_rate)
                    if ft.ok and understand(ft.text, cfg, store).kind is Kind.ACTION:
                        tr = ft
                if tr is None:
                    tr = transcriber.transcribe(t.audio if t else u.audio, u.sample_rate)
                if not tr.ok:
                    print(f"  (nothing usable: {tr.reason})")
                    ev.nothing_usable(rep, tr.reason)
                    ev.idle(rep)
                    continue
                text = tr.text if cmd.followup else strip_wake_phrase(tr.text, scfg.wake_phrase_names)
            if via_ptt:                                      # Part 18: "Hey Cole, ..." said while holding: drop the phrase
                text = strip_wake_phrase(text, scfg.wake_phrase_names) or text
            print(f'  HEARD   "{text}"')
            ev.heard(rep, text)
            t_act0 = time.perf_counter()
            result = understand(text, cfg, store)
            show(result)
            if client is None:
                reply = result.reply
            else:
                reply = loop.run_until_complete(run_turn(result, client, cfg))
                if reply != result.reply:
                    print(f'  RESULT  "{reply}"')
            t_act = time.perf_counter() - t_act0
            ev.result(rep, result, reply, client is None)
            ev.speaking(rep, reply)
            t_say = time.perf_counter()
            speaker.say(reply)
            if wcfg.phrase_debug:
                path = getattr(vi, "last_path", "-") if vi else "no voice check"
                if vi and getattr(vi, "last_fast_text", ""):
                    print(f'  fast model heard "{vi.last_fast_text}" (not a clear action, so the full model ran)')
                print(f"  timing  listen+check+text {t_proc:.1f} s ({path}), act {t_act:.1f} s, speak {time.perf_counter() - t_say:.1f} s")
            ev.idle(rep)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        if ptt is not None:
            ptt.stop()
        pipe.stop()
        store.close()
        rep.close()
        if client is not None:
            loop.run_until_complete(client.aclose())
        loop.close()
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m app.interpreter", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", help='"shell", "listen", or the sentence to interpret')
    ap.add_argument("--input")
    ap.add_argument("--vad", choices=["silero", "energy"])
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="listen: print actions, send nothing to the Pi")
    ap.add_argument("--mute", action="store_true", help="listen: print replies instead of speaking them")
    ap.add_argument("--no-dashboard", action="store_true", help="listen: do not publish live events to the dashboard")
    ap.add_argument("--no-ptt", action="store_true", help="listen: switch off the dashboard hold-to-talk button")
    ap.add_argument("--ptt-verify", action="store_true", help="listen: also run the voice check on hold-to-talk commands")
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
