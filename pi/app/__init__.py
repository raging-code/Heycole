"""
Hey Cole — Raspberry Pi hardware service (Part 2)

A deliberately tiny FastAPI actuator: it accepts only the {device, action}
pairs in the allowlist (generated from docs/hardware_action_schema.json)
and drives 3 LEDs + 1 buzzer. No AI, no arbitrary code execution.

Modules:
    allowlist.py   GENERATED from the shared schema - do not hand-edit
    config.py      loads config/hardware.yaml
    drivers.py     GPIO backends (gpiozero/lgpio, and a mock for tests)
    controller.py  executes allowed actions, blink/siren tasks, auto-stop
    main.py        FastAPI app (run with: uvicorn app.main:app)
"""
