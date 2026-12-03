# Part 23 - speed

Faster start-up, faster voice check and enrolment, faster first replies. PC only. Nothing about what is accepted changes
(same models, same thresholds, same lock rules) and no config edit is needed.

## What was slow and what changed

| Where | Cause | Change |
|---|---|---|
| Voice check, enrolment, recognition test | The voice-activity model calls `torch.set_num_threads(1)`; the speaker model on the same thread ran on **one** CPU thread | The speaker model uses its own thread count while it runs (`verification.cpu_threads`, 0 = automatic) and restores the old value afterwards |
| Every command (Whisper) | Library default of 4 threads | `asr.cpu_threads: 0` now means automatic: about half your logical CPUs, between 4 and 8. A number you set is used as it is |
| Start-up, RAM | The same Whisper model ("base": wake phrase + fast commands) was loaded twice; the dashboard reloaded the speaker model for every enrol / test click | Loaded models are shared (`pc/app/model_cache.py`) |
| Start-up | Models loaded one after another | Whisper, the wake-phrase model and the speaker model load side by side in the background. The dashboard loads the speaker model when it starts |
| First command after start-up | Cold first pass through the speaker model | One throw-away pass at start-up |
| First time a reply is spoken | The natural voice needs the internet to make each new sentence | The usual replies ("Red light on.", "Done.", "Beep." ...) are made in the background at start-up and cached. Offline: it stops quietly and works as before |

## After applying

Restart `python -m app.dashboard_backend` and `python -m app.interpreter listen`.

Look at the `timing` line `listen` prints after each command (`phrase_debug: true`): `listen+check+text` is the voice check plus
speech-to-text, `act` is the Pi, `speak` is the reply. Compare before and after. The numbers depend on your PC; this patch was tested
for logic only, not timed on your machine.

## If you want it faster still (your choice, each has a cost)

- `audio.segmenter.end_silence_ms: 650` -> `500` in pc/config/system.yaml: Cole starts working about 0.15 s sooner after you stop talking,
  but may cut off a sentence when you pause in the middle of it.
- `asr.model_size: small` -> `base`: much faster commands that are not clear English actions, but Tagalog and unusual words are heard less well.
- `asr.cpu_threads` / `verification.cpu_threads`: set a number to override the automatic one. If the PC feels sluggish while Cole listens, lower them.
- Close other heavy programs while enrolling: the speaker model and Whisper both run on the CPU.
