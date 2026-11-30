# Part 11B - Dashboard server: login and tokens

Applied by `patch_11b_pc_dashboard_auth.mjs`. PC only. Needs 11A. The Pi is not involved.

A small web server (FastAPI) with three endpoints. The real pages come in 12A; for now you test with PowerShell.

| Endpoint | Login needed | Does |
|---|---|---|
| `GET /api/health` | no | `{"ok": true}` |
| `POST /api/login` | no | send `{"password": "..."}`, get back a token |
| `GET /api/me` | yes | confirms the token works |

## Set a password and start it
```powershell
pip install -r requirements.txt
$env:HEYCOLE_DASHBOARD_PASSWORD = "pick-something-long"
python -m app.dashboard_backend
```
If you skip the password line, a random one is made and printed at start. Tokens last 12 hours
(`dashboard.token_ttl_hours` in system.yaml) and everyone is logged out when the server restarts unless you
also set `HEYCOLE_DASHBOARD_SECRET` (16+ characters).

## Try it
```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health
$r = Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/login -ContentType application/json -Body '{"password":"pick-something-long"}'
Invoke-RestMethod http://127.0.0.1:8000/api/me -Headers @{Authorization="Bearer $($r.token)"}
```

## Rules (all tested)
- Passwords are stored only as a salted scrypt hash and compared in constant time.
- Tokens are signed, expire, and are rejected if edited or signed with another secret.
- 5 wrong passwords in a minute from one address blocks that address, even for the right password.
- The auto-generated docs pages are switched off.
- The default host is 127.0.0.1 (this PC only) unless system.yaml says otherwise. Your system.yaml currently
  has `host: "0.0.0.0"`, which lets other devices on your network reach the login page. That is what you want
  for a phone; just use a strong password. The server speaks plain HTTP, so use it on a trusted network.

## Check it
```powershell
cd pc
pytest -q tests/test_dashboard_auth.py tests/test_dashboard_api.py
pytest -q
```
