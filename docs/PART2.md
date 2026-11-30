# Part 2 — Pi hardware service

Applied by `patch_02_pi_fastapi.mjs`. Adds the Pi-side FastAPI actuator.

## Run it
```bash
cd pi && source .venv/bin/activate
pip install -r requirements.txt
HEYCOLE_GPIO_MOCK=1 ./scripts/run_service.sh   # no hardware: test the API
./scripts/run_service.sh                        # real GPIO (after wiring)
```

## Try it (from the PC)
```bash
curl http://<pi-ip>:8420/health
curl -X POST http://<pi-ip>:8420/action -H 'Content-Type: application/json' \
     -d '{"device":"led_1","action":"blink"}'
curl -X POST http://<pi-ip>:8420/safe-off
```
If you set `HARDWARE_API_TOKEN` in `pi/.env`, add `-H 'X-API-Token: <token>'`
(except for /health and /schema). Use the same token in `pc/.env` for Part 3.

## Safety behaviour
- Outputs forced OFF on boot, on shutdown (SIGTERM), and when GPIO init fails.
- GPIO init failure => service stays up in fault mode: /health and /action return 503. It never silently mocks.
- Buzzer auto-stops after `buzzer.max_duration_seconds`; blinking after `blink.max_duration_seconds`.
- Only allowlisted {device, action} pairs run; unknown fields are rejected (422), unknown pairs (400).

## Tests
```bash
cd pi && pytest -q
```

## Autostart
See `pi/deploy/heycole-hardware.service`.

## Re-running the patch
Re-running overwrites `pi/app/*`, `pi/tests/*`, `pi/scripts/*`, `pi/deploy/*`. Don't hand-edit those;
change `docs/hardware_action_schema.json` and re-run to regenerate `pi/app/allowlist.py`.
`hardware.yaml`, `.env.example` and `requirements.txt` are only appended to, never overwritten.
