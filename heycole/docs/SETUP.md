# Environment setup (do this before running Part 2)

## On the Raspberry Pi 5

1. Flash Raspberry Pi OS (64-bit, Lite is fine — no desktop needed).
2. Copy the `pi/` folder onto the Pi (e.g. via `git clone`, `scp`, or a
   USB drive).
3. Create a virtual environment and install dependencies:
   ```bash
   cd pi
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
4. Copy `.env.example` to `.env`:
   ```bash
   cp .env.example .env
   ```
5. Find the Pi's LAN IP address (you'll need this for the PC config):
   ```bash
   hostname -I
   ```
6. Confirm your actual LED/buzzer wiring, then edit
   `pi/config/hardware.yaml` to match — the pin numbers currently in
   there are placeholders (see Section 8.1 of the technical plan on
   confirming GPIO assignments before wiring).

## On the PC

1. Copy the `pc/` folder onto the PC.
2. Create a virtual environment:
   ```bash
   cd pc
   python3 -m venv .venv
   source .venv/bin/activate       # or .venv\Scripts\activate on Windows
   pip install -r requirements.txt
   ```
   Note: not everything in `requirements.txt` is needed yet — Part 1
   only requires `httpx`, `pydantic`, and `PyYAML` to exist as a target
   environment. Installing the rest now is fine too; it just means a
   longer first install.
3. Copy `.env.example` to `.env`:
   ```bash
   cp .env.example .env
   ```
4. Edit `pc/config/system.yaml` — set `pi_connection.host` to the Pi's
   LAN IP address you found above.

## Network

- Confirm the PC can reach the Pi before Part 2's patch is applied:
  ```bash
  ping <pi-ip-address>
  ```
- Wired Ethernet is recommended for the PC↔Pi link (Section 8 of the
  plan); Wi-Fi is acceptable if you confirm stable latency once Part 2
  and Part 3 are both running.

## What "done" looks like for Part 1

- Both machines have their virtual environments created.
- Both `.env` files exist (even if mostly blank).
- You can `ping` the Pi from the PC.
- `pi/config/hardware.yaml` reflects your actual (or planned) wiring.

Nothing runs yet — there's no server code until Part 2. This step is
just making sure both machines are reachable and ready.
