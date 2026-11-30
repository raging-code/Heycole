# Part 11D - Live events (voice loop to dashboard)

Applied by `patch_11d_pc_live_events.mjs`. PC only. Needs 11A, 11B and 11C. The Pi is not involved.

The voice loop (`python -m app.interpreter listen`) and the dashboard server are two separate programs.
They now talk through `pc/data/activity.db`:

```
voice loop  --(Reporter saves each event)-->  activity.db  --(server tails it)-->  WebSocket /api/ws  -->  browser
```

## What changed
| File | Change |
|---|---|
| `app/activity/reporter.py` (new) | `Reporter`: what the voice loop uses to publish events. Never raises. |
| `app/activity/turn_events.py` (new) | small helpers: wake, verified, heard, thinking, action, speaking, idle, error |
| `app/activity/log.py` | WAL mode (one program reads while the other writes), `last_id()`, `since()` |
| `app/dashboard_backend/live.py` (new) | WebSocket `/api/ws` and the `EventTail` that follows the database |
| `app/dashboard_backend/app.py`, `routes_read.py` | register the socket and share one database connection |
| `app/interpreter/__main__.py` | `listen` now reports each step. New option `--no-dashboard` |
| `.gitignore` | ignores the `-wal` and `-shm` files SQLite makes |

## Events for one spoken command
`wake -> verified -> heard -> thinking -> action -> speaking -> idle`

- A voice that is not yours, or a recording that is too quiet, ends early: `wake -> verified -> idle`.
- If the Pi cannot be reached you get an `error` event instead of `action`.
- `--dry-run` still reports an `action`, marked `dry_run: true`.
- Events hold text only, never audio.

## The WebSocket
Browsers cannot set an Authorization header on a WebSocket and a token in the URL ends up in logs, so the
token is the FIRST MESSAGE:

```
-> {"type":"auth","token":"<from /api/login>","replay":20}     replay (0-100) is optional
<- {"type":"ready","last_id":123,"replay":20}
<- {"type":"event","event":{"id":124,"ts":1.7e9,"type":"heard","data":{"text":"party mode"}}}
<- {"type":"hb","ts":...}                                      every 15 s
-> {"type":"ping"}   <- {"type":"pong"}
```

Close codes: `4401` not logged in, token expired or no login message within 5 s; `4429` more than 5 viewers;
`1009` message too big; `1011` history could not be read.

## Try it
Window 1, the dashboard server:
```powershell
cd pc
pip install -r requirements.txt
$env:HEYCOLE_DASHBOARD_PASSWORD = "pick-something-long"
python -m app.dashboard_backend
```
Window 2, the voice loop (add `--dry-run` to send nothing to the Pi):
```powershell
cd pc
python -m app.interpreter listen --dry-run
```
Window 3, watch the live feed (needs `pip install websockets`, already in requirements.txt):
```powershell
cd pc
@'
import asyncio, json, urllib.request, websockets
req = urllib.request.Request("http://127.0.0.1:8000/api/login", json.dumps({"password": "pick-something-long"}).encode(),
                             {"Content-Type": "application/json"})
token = json.load(urllib.request.urlopen(req))["token"]
async def main():
    async with websockets.connect("ws://127.0.0.1:8000/api/ws") as ws:
        await ws.send(json.dumps({"type": "auth", "token": token, "replay": 5}))
        async for m in ws:
            print(m)
asyncio.run(main())
'@ | python -
```
Say the wake phrase and a command: the events appear in window 3 as you speak.

## Rules (all tested)
- The socket is receive-only. Nothing a browser sends can reach the Pi, the voice loop or the database.
- No login message, a bad token or an expired token closes the socket (4401). A token that expires while
  connected closes it too.
- Reporting can never stop Cole answering. If `activity.db` is missing, locked or full, the event is dropped
  and the next one tries again. If it cannot be opened at start, `listen` prints
  `(dashboard events are off: ...)` and carries on.
- `--no-dashboard` turns reporting off completely.
- Old events are not replayed unless the browser asks (`replay`).

## Check it
```powershell
cd pc
pytest -q tests/test_live_events.py tests/test_dashboard_ws.py
pytest -q
```
`test_live_events.py` needs no web framework. `test_dashboard_ws.py` needs FastAPI and httpx.
