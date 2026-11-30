# Build progress log

Tracks which parts have been generated and applied. Update the status
column yourself as you run each patch.

| Part | Description                                      | Status      |
|------|---------------------------------------------------|-------------|
| 1    | Repo skeleton (this zip)                          | ✅ Delivered |
| 2    | Pi: FastAPI hardware service + GPIO + allowlist   | ✅ Applied (verify on Pi) |
| 3    | PC: hardware client + connection handling          | ✅ Applied (verify against Pi) |
| 4    | PC: audio pipeline (mic/speaker, VAD)              | ✅ Applied (verify on PC) |
| 5    | PC: wake-word integration                           | ✅ Applied (placeholder wake word) |
| 6    | PC: speaker verification + confidence bands        | ✅ Applied (tune threshold) |
| 7    | PC: credentials + offline recovery code             | ⏭ Skipped (school lab) |
| 8    | PC: command learning database                       | ⬜ Not started |
| 9    | PC: LLM + ASR integration                            | 🟡 ASR + rule-based interpreter done; LLM optional |
| 10   | PC: TTS + full voice loop                            | ⬜ Not started |
| 11   | PC: dashboard backend + frontend scaffold           | ⬜ Not started |
| 12   | PC: dashboard pages + mini-bot states                | ⬜ Not started |

## Notes

- Mark a row ✅ once you've run its patch script and confirmed it works.
- If a patch fails or you skip one, note why here so the next patch
  (and the next conversation turn) has context.
