# Part 11F - Dashboard server: settings and diagnostics

Applied by `patch_11f_pc_dashboard_settings.mjs`. PC only. Needs 11A-11E. Every route needs the login token.

## What you can change
Only the speaking voice, for now. Values are saved in `system.db` (the settings service owns that file and nothing else).
`system.yaml` keeps the defaults: a value saved from the dashboard wins, and removing it brings the yaml value back.

| Endpoint | Body | Does |
|---|---|---|
| `GET /api/settings` | | speaking-voice settings (in effect, yaml defaults, which ones you customised) and read-only wake-word info |
| `PUT /api/settings/tts` | `{"voice": "zira", "rate": 2, "volume": 90, "enabled": true}` | save any of the four. `null` puts one back to the yaml value. `"voice": ""` = the Windows default voice |
| `POST /api/settings/reset` | `{"confirm": "reset settings"}` | forget every saved setting (settings only) |
| `GET /api/tts/voices` | | voices installed in Windows, for a picker (empty list on other systems) |
| `POST /api/tts/test` | `{"text": "...", "voice": "...", "rate": 0, "volume": 100}` | speak once on the PC. Every field is optional. Voice, rate and volume are only tried, never saved |
| `GET /api/diagnostics` | | Pi link check with timing, which databases and models exist, PC details |

**When it takes effect:** the voice loop reads `system.db` when it starts. After saving, stop `listen` and run it again.
(`/api/tts/test` always uses the latest saved values, so you can hear a change before restarting.)

## Try it
```powershell
cd pc
$env:HEYCOLE_DASHBOARD_PASSWORD = "pick-something-long"
$env:PI_API_TOKEN = "<same token the Pi uses>"
python -m app.dashboard_backend
```
Second window:
```powershell
$r = Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/login -ContentType application/json -Body '{"password":"pick-something-long"}'
$h = @{Authorization="Bearer $($r.token)"}
Invoke-RestMethod http://127.0.0.1:8000/api/tts/voices -Headers $h
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/tts/test -Headers $h -ContentType application/json -Body '{"text":"Testing one two three","rate":2}'
Invoke-RestMethod -Method Put http://127.0.0.1:8000/api/settings/tts -Headers $h -ContentType application/json -Body '{"rate":2}'
Invoke-RestMethod http://127.0.0.1:8000/api/settings -Headers $h
Invoke-RestMethod http://127.0.0.1:8000/api/diagnostics -Headers $h
```

## Rules (all tested)
- No token, a bad token or an expired token gives 401 on every route, and nothing happens.
- Only these four values can be stored: `tts.voice`, `tts.rate` (-10..10), `tts.volume` (0..100), `tts.enabled`. Anything
  else is refused, and a request with one bad value saves none of its values.
- A voice name may only contain letters, digits, spaces and `. ( ) -`. The name is later placed inside a PowerShell
  command by the speech fallback, so quotes, `$`, backticks and `;` are refused.
- Reading never breaks Cole: if `system.db` is missing, locked or damaged, the voice loop just uses the yaml values.
  Reading never creates the file. A hand-edited bad row is skipped, never trusted.
- Reset needs the exact words `reset settings`. It removes saved settings only: commands, voice profile, history and
  wake word are untouched.
- A speech test never runs twice at once (409 if Cole is already speaking), and is heard even if speech is switched off.
- A broken `system.yaml` gives a 503 message on the settings routes. It never crashes the server.
- Diagnostics reports a Pi that is down or not set up as a normal answer (`healthy: false`, with a reason). No file path,
  voiceprint, password or token is ever returned.
- Every change is written to the activity history as a new event type `settings` (`source: "dashboard"`), so it appears
  live on every open dashboard. If the history cannot be written, the change still stands.

## Not here yet
These need parts that were skipped or need the PC's microphone, so they come later:
- Password change and recovery-code regeneration (needs Part 7, credentials).
- Enrol / re-enrol the owner voice and the recognition test (they need the PC's microphone, so they will run as a
  background job). Re-enrolling must touch `voice_auth.db` only.
- Conversation memory controls (there is no memory service yet), language, buzzer duration, factory reset.
- Security log: already available as `GET /api/activity?type=verified` (and `type=error`).

## Check it
```powershell
cd pc
pytest -q tests/test_system_settings.py tests/test_dashboard_settings.py
pytest -q
```
