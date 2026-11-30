# Part 3 — PC hardware client

Applied by `patch_03_pc_hardware_client.mjs`.

## What you get
- `pc/app/validator/` — Pydantic `HardwareAction` + `validate_action()`. `allowlist.py` is GENERATED from `docs/hardware_action_schema.json` (same source as the Pi). Anything the AI proposes goes through this before the network.
- `pc/app/hardware_client/` — async `HardwareClient`, `LinkState`, `load_client()`, and a CLI tester.

## Test the link (real Pi running Part 2)
```bash
cd pc && source .venv/bin/activate
cp .env.example .env     # set PI_HOST (and PI_API_TOKEN if you set one on the Pi)
export $(grep -v '^#' .env | xargs)
python -m app.hardware_client health
python -m app.hardware_client send led_1 blink
python -m app.hardware_client send buzzer beep
python -m app.hardware_client safe-off
```
Unplug the Pi's network cable and run `send led_1 on`: you should get `PI_UNREACHABLE` after ~3 quick retries, and later commands are rejected instantly until the Pi answers again (re-checked every `recovery_probe_interval_seconds`).

## Link states
| State | Meaning | Commands |
|---|---|---|
| UNKNOWN | nothing tried yet | sent |
| CONNECTED | Pi answering | sent |
| PI_FAULT | Pi up, GPIO fault (503) | sent (Pi decides) |
| PI_UNREACHABLE | network failure after retries | rejected instantly; voice/AI keeps running |

## Design notes
- Only connect failures are retried. A read timeout means the Pi might have run the action, so it is NOT retried (re-sending `toggle` would undo it) and the result has `maybe_executed=True`.
- Results never raise for link problems; check `result.ok` / `result.error_code`. `result.spoken_summary()` gives text for the voice layer.
- `client.on_state_change(cb)` and `client.start_monitor()` are for the dashboard/mini-bot in Part 11-12.

## Tests
```bash
cd pc && pip install pytest pytest-asyncio httpx pydantic PyYAML && pytest -q
```
Re-running the patch overwrites `pc/app/validator/*`, `pc/app/hardware_client/*`, `pc/tests/*`; config/env files are only appended to.
