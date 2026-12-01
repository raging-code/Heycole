# Part 12C - Dashboard pages: AI Settings and System Settings

Applied by `patch_12c_pc_dashboard_settings_system.mjs`. PC only. Needs 12A and 12B. Adds the last two pages. No server code
changes: every call below already exists from 11E and 11F. This finishes Part 12 (all five pages).

After applying, rebuild the page: `npm run build` in `pc\app\dashboard_frontend`.

## AI Settings (`#ai`)
**Speaking voice** (the only setting the server can store so far; saved in `system.db`, yaml keeps the defaults):
| Control | Notes |
|---|---|
| Voice | A list of the voices installed in Windows (`GET /api/tts/voices`). Without a list (not Windows, or none found) a text box takes part of a voice name, for example `zira` |
| Speed | -10 (slow) to 10 (fast), 0 = normal |
| Volume | 0 to 100 |
| Speak replies out loud | Off = replies are only printed |
| Save | Sends only the values you changed (`PUT /api/settings/tts`). Disabled until something changed |
| Hear it | Plays the values on screen on this PC without saving them, even if speech is switched off (`POST /api/tts/test`) |
| Undo changes | Throws away what you changed on screen |
| Use default | Shown next to a value you changed earlier. Puts that one value back to the `system.yaml` default |

**When it takes effect:** the voice loop reads the saved values when it starts. Stop `listen` and run it again. "Hear it" always
uses the latest values, so you can hear a change first.

Language and Conversation memory are shown as "not available yet" (no language setting is stored by the server, and there is
no memory service).

## System Settings (`#system`)
| Part | What it does | Server call |
|---|---|---|
| Hardware tests | Live LED and buzzer state. One button per allowed action (the same allowlist the Pi uses), and a red **Everything off**. The result is shown in plain words, a failure in red | `POST /api/hardware/action`, `POST /api/hardware/safe-off` |
| Diagnostics | Pi answering and how fast, which databases exist and how big, speaker model, Python and OS. **Check again** repeats it | `GET /api/diagnostics` |
| Wake word | Read-only: phrase, whether your own model or the placeholder is used, sensitivity, pause after a detection | `GET /api/settings` |
| Logs | The activity history, 30 at a time, with a filter (everything, errors, hardware actions, voice checks, command changes, settings changes, voice changes). **Show older** loads the next 30. While only the first page is shown it updates by itself | `GET /api/activity` |
| Reset saved settings | Needs you to type `reset settings`. Forgets what you changed in AI Settings only | `POST /api/settings/reset` |

Hardware test buttons follow the server's limit (20 per 10 seconds); **Everything off** is never limited. If the Pi is not set up in
`system.yaml` the buttons are switched off and the page says so. A Pi that is down gives a normal red message, not a crash.

Not available yet, and said so on the page: buzzer length, factory reset, password change and recovery code.

## Things to know
1. The "Everything off" and test buttons also appear in the Logs as "Test: ..." and "Dashboard: everything off".
2. The Logs page hides events that are only state changes (idle, thinking), so a page of 30 can show fewer than 30 lines.
3. Diagnostics checks the Pi each time the page opens or you press Check again. It is not repeated by itself.
4. The Pi LED and buzzer line in Hardware tests is the same live reading as on Overview (every 5 s and after an action).

## Check it
```powershell
node patch_12c_pc_dashboard_settings_system.mjs
cd pc\app\dashboard_frontend
npm test              # 35 tests: 29 from 12A/12B and 6 new
npm run build
cd ..\..
pytest -q
python -m app.dashboard_backend
```
Then open http://localhost:8000, sign in and try:
1. AI Settings: pick a voice, move Speed, press **Hear it** (you should hear it), then Save. Stop and restart `listen` and check Cole's new voice.
2. Change something, press **Use default** next to it, and check the value goes back.
3. System Settings: press LED 1 on, then LED 1 off, then **Everything off** (watch the LEDs on the Pi).
4. Switch the Pi off and press a button: you should see a red "I can't reach the hardware controller right now."
5. Diagnostics: check the Pi time and that the databases are listed. Logs: choose Errors.
6. Reset saved settings (type `reset settings`) and check AI Settings shows the yaml values again.

## Next
Part 12 is complete. The remaining open item in the plan is Part 7 (credentials and recovery code), which was skipped for the
school lab: it would add password change and recovery-code regeneration to Voice & Security.
