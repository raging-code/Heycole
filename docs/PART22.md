# Part 22 - enrolling must not count towards the lock

## The problem

Every enrolment sentence starts with "Hey Cole,". The running voice loop (`python -m app.interpreter listen`) hears the same
microphone, wakes on it, fails the voice check (nothing enrolled yet, or a different voice) and counted each sentence as an
unrecognised voice. Five sentences meant the third one locked Cole, in the middle of enrolling.

## The fix

- While an **enrol** or a **recognition test** runs (dashboard buttons, or `python -m app.verification enroll` / `test`),
  it keeps a small flag file, `pc/data/voice_job_active.json`, next to `voice_auth.db`.
- Before every voice check the voice loop looks at that flag. While it is on, the loop **does not check the voice, does not
  count a failure, does not beep and does not run any command**. It prints one line:
  `(enrol / voice test is running: the voice check is paused ...)`.
- Failures counted just before the enrolment started are forgiven (unless Cole is already locked).
- After the job ends the pause lasts about 5 more seconds, so the tail of the last sentence is not counted either.
  That means: after "Voiceprint saved", wait a few seconds before your first command.
- A crashed job or a switched-off PC cannot leave the pause on: the flag expires by itself after 15 s without a heartbeat.
- An existing lock is never lifted by this. Only the admin password unlocks.

## After applying

Restart `python -m app.dashboard_backend` and `python -m app.interpreter listen`. No frontend rebuild, nothing on the Pi.
To test: with `listen` running, enrol (or delete the voice and enrol again) and say all the sentences. The listen window shows
the "paused" line, the buzzer stays quiet and Cole does not lock. Then say "Hey Cole" three times with a voice that is not
enrolled: it still locks.
