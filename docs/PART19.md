# Part 19 - the voice loop follows the voiceprint on disk

## The bug

`python -m app.interpreter listen` read the voiceprint once, when it started. Deleting your voice on the dashboard only
emptied `voice_auth.db`, so the running loop still held the old voiceprint in memory and kept recognising you until you
restarted it.

## What changed

- Before every voice check the loop re-reads `voice_auth.db` (`app/verification/watch.py`).
  - **Voice deleted** -> nobody is accepted. The reply is `NOT_ENROLLED`, no command runs, nothing is sent to the Pi.
  - **Voice enrolled / re-enrolled** -> used straight away. No restart.
  - Unreadable database or a voiceprint from another model -> treated as "not enrolled" (fail closed).
  - Any change clears the failed-attempt counter and any lock.
- `listen` no longer quits at start when nothing is enrolled. It stays up and refuses every voice until you enrol.
- Hold-to-talk skips the voice check, so it is refused while Cole is **locked** (otherwise the lock could be bypassed).

## Locking (unchanged, for reference)

`verification.consecutive_failures_to_lock: 3` in `pc/config/system.yaml`. Three clear-audio voices in a row that are not
the owner -> LOCKED. Unclear audio (too short, quiet, distorted) is a retry and never counts. While locked, the admin
password (dashboard or `python -m app.credentials`) unlocks, and so does the owner's voice being recognised.
With no voice enrolled, nobody is "the owner", so those attempts show as `NOT_ENROLLED` and do not count towards a lock.

## Check it

```
cd pc
pytest -q tests/test_voiceprint_watch.py
python -m app.interpreter listen --dry-run
# say "Hey Cole, turn on LED 1" -> accepted
# dashboard -> Voice -> delete voice, then say it again -> NOT_ENROLLED: Your voice is not enrolled yet.
```
