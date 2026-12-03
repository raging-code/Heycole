# Part 21 - lock screen

After **3 unrecognised voices in a row** Cole locks and the dashboard turns into **one password box**: no menu, no bot, no buttons.

## How it works

- The voice loop (`python -m app.interpreter listen`) writes the lock to `pc/data/lock_state.json`; the dashboard reads it
  (it appears within about 1.5 s, also on a page that is not signed in). The lock survives a restart of `listen`.
- While locked, the dashboard server answers every other `/api` request with **423**, so nothing can be read, changed or
  triggered behind the screen. Only the lock status, the unlock, the login and the recovery code stay open.
- **Only the admin password unlocks.** Type it in the box. (Also: `python -m app.credentials unlock`, the Unlock card under Voice &
  Security, or the recovery code.) The owner's voice no longer unlocks by itself and no command gets through while locked.
- The box opens at once; the voice loop notices within a second or two and prints `[unlock] Unlocked with the admin password`.
- Wrong passwords count against the same limit as the login (5 a minute); the box says "Wrong password." or "Too many attempts".

## Why it "would not unlock" before

Unlocking asked the voice loop to unlock, but the dashboard's mini-bot only cleared its "Locked" face when an owner voice was
accepted. With no voice enrolled that never happens, so it stayed "Locked" for ever. Now an `unlocked` event clears it.

## After applying

```
cd pc/app/dashboard_frontend
npm run build
```
Then restart the dashboard and `listen`. To test: say "Hey Cole" three times with a voice that is not enrolled (or with nobody enrolled).
The dashboard page switches to the password box and the buzzer beeps. Enter the admin password: the page returns.
If `listen` is not running and the lock is stuck, the password box (or `python -m app.credentials unlock`) clears it.
