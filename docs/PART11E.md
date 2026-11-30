# Part 11E - Dashboard server: changing things

Applied by `patch_11e_pc_dashboard_write.mjs`. PC only. Needs 11A-11D. Every route needs the login token.

## Learned commands (touches `commands.db` only)
| Endpoint | Body | Does |
|---|---|---|
| `POST /api/commands` | `{"phrase": "party mode", "actions": [{"device": "all_leds", "action": "blink_all"}]}` | add (201) |
| `PUT /api/commands/{phrase}` | `{"actions": [...]}` | replace the actions; enabled/disabled state is kept |
| `PATCH /api/commands/{phrase}` | `{"enabled": false}` | switch off/on. A disabled command is kept and listed, but Cole never runs it |
| `DELETE /api/commands/{phrase}` | | delete one |
| `POST /api/commands/reset` | `{"confirm": "reset commands"}` | delete ALL learned commands |

`GET /api/commands` now has `enabled` on every item and lists disabled commands too.

## Hardware tests (through the PC, never straight to the Pi)
| Endpoint | Does |
|---|---|
| `GET /api/hardware` | link state, the Pi's LED/buzzer state, list of allowed actions |
| `POST /api/hardware/action` | `{"device": "led_1", "action": "on"}` one test action |
| `POST /api/hardware/safe-off` | everything off. Never rate limited |

## Try it
```powershell
cd pc
$env:HEYCOLE_DASHBOARD_PASSWORD = "pick-something-long"
$env:PI_API_TOKEN = "<same token the Pi uses>"     # only needed for the hardware routes
python -m app.dashboard_backend
```
Second window:
```powershell
$r = Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/login -ContentType application/json -Body '{"password":"pick-something-long"}'
$h = @{Authorization="Bearer $($r.token)"}
$j = '{"phrase":"party mode","actions":[{"device":"all_leds","action":"blink_all"},{"device":"buzzer","action":"beep"}]}'
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/commands -Headers $h -ContentType application/json -Body $j
Invoke-RestMethod -Method Patch "http://127.0.0.1:8000/api/commands/party mode" -Headers $h -ContentType application/json -Body '{"enabled":false}'
Invoke-RestMethod http://127.0.0.1:8000/api/hardware -Headers $h
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/hardware/action -Headers $h -ContentType application/json -Body '{"device":"led_1","action":"on"}'
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/hardware/safe-off -Headers $h
```

## Rules (all tested)
- No token, a bad token or an expired token gives 401 on every route, and nothing happens.
- Every action is checked against the allowlist on the PC before it is saved or sent. Anything else is 400.
- A new phrase follows the same rules as teaching by voice (not a built-in command, 6 words at most),
  plus a 40-character cap. A name that already exists is 409. The 50-command limit still applies.
- Reset needs the exact words `reset commands`. It deletes commands only: voice profile, history,
  settings and wake word are untouched.
- Hardware test actions are limited to 20 per 10 seconds (429). `safe-off` is never limited.
- If the Pi is down you get `ok: false, error_code: PI_UNREACHABLE` and an `error` event, never an `action` event.
- If the Pi is not configured (no `pi_connection.host` / `PI_HOST`), `GET /api/hardware` says so and the
  other hardware routes answer 503. The rest of the dashboard keeps working.
- Every change is written to the activity history with `source: "dashboard"` (type `learned`, `action` or
  `error`), so it appears live on every open dashboard. If the history cannot be written, the change still stands.
- Old `commands.db` files are upgraded automatically (a new `enabled` column, every old command stays on).

## Security note
`system.yaml` has `dashboard.host: "0.0.0.0"`, which makes the dashboard reachable from the whole network,
and it is plain HTTP. Until now that only exposed read-only data. These routes can now delete commands and
switch LEDs. At a school lab, set `dashboard.host: "127.0.0.1"` unless you really need other devices.

## Check it
```powershell
cd pc
pytest -q tests/test_dashboard_write.py
pytest -q
```
