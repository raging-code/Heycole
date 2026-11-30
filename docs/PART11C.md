# Part 11C - Dashboard server: read-only data

Applied by `patch_11c_pc_dashboard_read.mjs`. PC only. Needs 11A and 11B. The Pi is not involved.

Four new endpoints. All need the login token and all only read: nothing here can change a command,
a setting, or send anything to the Pi.

| Endpoint | Returns |
|---|---|
| `GET /api/status` | one-page summary: number of commands, number of saved events, the last event, whether the voice check is set up |
| `GET /api/commands` | every learned command: phrase, the actions it runs, how often it was used |
| `GET /api/verification` | voice-check state (model downloaded, enrolled, sample count) and its settings |
| `GET /api/activity` | event history, newest first. `?limit=50` (1-200), `?before_id=123` for the next page, `?type=heard` to filter |

## Try it
```powershell
cd pc
$env:HEYCOLE_DASHBOARD_PASSWORD = "pick-something-long"
python -m app.dashboard_backend
```
In a second PowerShell window:
```powershell
$r = Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/login -ContentType application/json -Body '{"password":"pick-something-long"}'
$h = @{Authorization="Bearer $($r.token)"}
Invoke-RestMethod http://127.0.0.1:8000/api/status -Headers $h
Invoke-RestMethod http://127.0.0.1:8000/api/commands -Headers $h
Invoke-RestMethod "http://127.0.0.1:8000/api/activity?limit=5" -Headers $h
```
Activity is empty until 11D connects the voice loop to the event bus. That is expected.

## Rules (all tested)
- No token, a bad token or an expired token gives 401 on every endpoint.
- Only GET works. POST, PUT, PATCH and DELETE give 405.
- The voiceprint itself (the numbers that identify your voice) and file paths are never returned.
- A damaged voiceprint or a bad system.yaml is reported as an error message in the answer. It never crashes the server.
- Bad `limit`, `before_id` or `type` values are rejected.
- API answers carry `Cache-Control: no-store`, so a browser never keeps old data or tokens.

## Check it
```powershell
cd pc
pytest -q tests/test_dashboard_read.py
pytest -q
```
