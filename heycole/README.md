# Hey Cole — AI Voice Assistant & Hardware Control System

This repo is built incrementally as a series of patches, following
`docs/TECHNICAL_PLAN.md` (the v1.2 technical plan).

## Repo layout

```
heycole/
├── pc/                     Everything that runs on the PC (AI + server)
│   ├── app/
│   │   ├── wakeword/       "Hey Cole" detection (openWakeWord)
│   │   ├── asr/            Speech recognition (Qwen3-ASR / Whisper.cpp)
│   │   ├── llm/             Conversation + command interpretation (Qwen3.5-2B)
│   │   ├── tts/             Text-to-speech (Piper)
│   │   ├── verification/   Speaker verification (ECAPA-TDNN) + confidence bands
│   │   ├── commands/        Learned phrase → action database (commands.db)
│   │   ├── credentials/     Admin password + offline recovery code
│   │   ├── validator/       Pydantic schema + allowlist (PC-side check)
│   │   ├── hardware_client/ Typed client that calls the Pi's FastAPI endpoint
│   │   ├── memory/           Conversation memory (conversation.db)
│   │   ├── dashboard_backend/ FastAPI + WebSockets serving the dashboard
│   │   └── dashboard_frontend/ React + Vite dashboard
│   ├── config/              YAML/ENV config for the PC services
│   ├── data/                 SQLite DBs and model files live here (gitignored)
│   └── tests/
│
├── pi/                      Everything that runs on the Raspberry Pi 5
│   ├── app/                 FastAPI hardware service + GPIO control
│   ├── config/               Pin assignments, allowlist copy
│   └── data/                  (intentionally near-empty — Pi holds no AI data)
│
├── docs/                    Technical plan + per-part notes
└── patches/                 patch_NN_*.mjs scripts, applied in order
```

## Setup order (matches the technical plan's development phases)

1. **Part 1 (this zip)** — repo skeleton, configs, stubs. Nothing runs yet.
2. **Part 2** — Pi: FastAPI hardware service + GPIO wiring, allowlist validator.
3. **Part 3** — PC: hardware client + PC↔Pi connection handling.
4. **Part 4** — PC: audio pipeline (mic/speaker, VAD).
5. **Part 5** — PC: wake-word integration.
6. **Part 6** — PC: speaker verification + two-tier confidence scoring.
7. **Part 7** — PC: credentials + offline recovery code.
8. **Part 8** — PC: command learning database.
9. **Part 9** — PC: LLM + ASR integration.
10. **Part 10** — PC: TTS + full voice loop.
11. **Part 11** — PC: dashboard backend + frontend scaffold.
12. **Part 12** — PC: dashboard pages + mini-bot states.

## How patches work

Each `patches/patch_NN_description.mjs` is a self-contained Node script.
Run it from the repo root:

```bash
node patches/patch_02_pi_hardware_service.mjs
```

It only writes/edits files relevant to that part. Patches are safe to
re-run (idempotent) and will tell you if a later patch depends on an
earlier one not yet applied.

## Two machines, one repo

Clone or copy this repo to **both** the PC and the Raspberry Pi 5.
- On the **Pi**, you only ever need the `pi/` folder.
- On the **PC**, you only ever need the `pc/` folder.
- `docs/` and `patches/` are reference material — keep them wherever
  is convenient; they don't need to run on either machine.

See `docs/TECHNICAL_PLAN.md` for the full specification this build
follows, and `docs/PROGRESS.md` for a running log of what's been
patched in so far.
