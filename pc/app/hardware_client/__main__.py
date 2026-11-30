"""Command-line tester for the PC<->Pi link (Part 3).

    python -m app.hardware_client health
    python -m app.hardware_client state
    python -m app.hardware_client send led_1 on
    python -m app.hardware_client send buzzer beep
    python -m app.hardware_client safe-off

Reads PI_HOST / PI_PORT / PI_API_TOKEN from the environment (or pc/.env if
you `export $(grep -v '^#' .env | xargs)` first) and pc/config/system.yaml.
"""
import asyncio
import sys

from . import load_client

USAGE = __doc__


async def main(argv):
    if not argv or argv[0] not in ("health", "state", "send", "safe-off"):
        print(USAGE)
        return 2
    try:
        client = load_client()
    except ValueError as exc:
        print(f"CONFIG ERROR: {exc}")
        return 2
    async with client:
        cmd = argv[0]
        if cmd == "health":
            ok = await client.health()
            print(f"{client.base_url}  ->  {client.link_state.value}")
            return 0 if ok else 1
        if cmd == "send":
            if len(argv) != 3:
                print("usage: send <device> <action>")
                return 2
            res = await client.send({"device": argv[1], "action": argv[2]})
        elif cmd == "state":
            res = await client.get_state()
        else:
            res = await client.safe_off()
        print(f"ok={res.ok}  link={res.link_state.value}")
        if res.ok:
            print(f"pi_state={res.pi_state}")
        else:
            print(f"error={res.error_code}: {res.message}")
        return 0 if res.ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
