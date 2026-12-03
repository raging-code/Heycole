# Part 25 - Timed actions (siren / blink / on for N seconds)

## The bug
"Turn on the siren for 3 seconds" ran 10 s, and "blink all LEDs for 10 seconds" ran 60 s.
Nothing in the pipeline carried a duration: the interpreter ignored "for 3 seconds", the action was just
`{device, action}`, and the Pi fell back to its safety limits (buzzer 10 s, blink 60 s).

## The fix
`duration_seconds` is now an optional field all the way through:

| Layer | Change |
|-------|--------|
| `pc/app/interpreter/parser.py` | Understands "for 3 seconds", "three seconds", "10-second", "half a minute", "1 minute", "5 segundo". Each action in a sentence gets its OWN time. "in 3 seconds" / "after 3 seconds" are delays and are ignored. |
| `pc/app/validator/actions.py` | `HardwareAction.duration_seconds` (0.5 - 60 s). Only allowed on: on, blink, all_on, blink_all, beep, repeated_beep, siren. |
| `pc/app/interpreter/runner.py`, `hardware_client/client.py` | Send it to the Pi. If the Pi shortened it, Cole says so ("My safety limit is 10 seconds"). |
| `pi/app/controller.py`, `main.py` | Honours it exactly, never beyond the safety limits. Reply now includes `duration_seconds` and `clamped`. |
| `pc/app/commands/store.py` | Learned commands keep their duration ("when I say party mode, blink all lights for 10 seconds"). Old rows still load. |

Also fixed: the blink loop could sleep one whole interval past its deadline.

## Behaviour
- `beep for 3 seconds` / `turn on the buzzer for 3 seconds` = one steady tone for 3 s. `keep beeping for 4 seconds` = repeated beeps for 4 s.
- `turn on the red light for 5 seconds` = on, then off by itself. A newer command for that light cancels the timer.
- No duration = exactly as before (siren/blink still stop at the safety limits in `pi/config/hardware.yaml`).
- Asking for more than 60 s is capped at 60 and Cole says so. The buzzer limit on the Pi (10 s by default) still applies:
  raise `buzzer.max_duration_seconds` in `pi/config/hardware.yaml` if you want longer sirens.

## Deploy
Copy BOTH `pi/` and `pc/`, then restart the Pi service. A new PC talking to an old Pi gets
"The hardware controller refused that action" for timed commands (the old Pi rejects the extra field);
it never runs them too long.
Do not re-run `patch_02_pi_fastapi.mjs` or `patch_03_*`: they would overwrite these files.
