# Part 20 - unrecognised voice beeps and locks, steadier Pi link

## Unrecognised voice

- Every unrecognised voice sounds the Pi buzzer: **one beep** (not the owner, or nobody enrolled), **repeated beeps** once locked.
  Unclear audio (too short, quiet, distorted) is a "try again": no beep, no count.
- **3 unrecognised voices in a row lock Cole** (`verification.consecutive_failures_to_lock`), also when no voice is enrolled.
  While locked, voice commands are refused and hold-to-talk is off.
- Unlock: the admin password (dashboard, or `python -m app.credentials`), or the owner's voice being recognised.
- If the Pi is unreachable the beep cannot sound; the line `(buzzer not sounded: ...)` is printed instead.
- `listen --dry-run` prints `(dry run: the buzzer would beep)`.

## Pi link flapping (CONNECTED <-> PI_UNREACHABLE)

The PC kept one HTTP connection open between the dashboard's 5-second probes. The Pi's web server closes idle connections
after about 5 seconds, so a probe that landed on the just-closed connection failed and was reported as "Pi down"; the next
probe used a fresh connection and worked. Fixed in `app/hardware_client/client.py`:

- every request opens a fresh connection (no reuse);
- a `/health` probe tries twice and waits up to 4 s (`pi_connection.probe_timeout_seconds`, `probe_attempts`);
- a CONNECTED link only drops after 2 failed probes in a row (`pi_connection.probe_failures_before_down`);
- a failed hardware **command** still marks the Pi unreachable immediately.

All three keys are optional in `pc/config/system.yaml` under `pi_connection:`.
If it still drops now and then, it is the Pi's Wi-Fi going to sleep. On the Pi: `sudo iw dev wlan0 set power_save off`
(to keep it: NetworkManager `wifi.powersave = 2`), or use an Ethernet cable.

## Large files and git

`.gitignore` now skips `*.onnx`, `data/voice_samples*/` and other model files. A .gitignore does not remove files that are
already committed; see the commands in the patch output.
