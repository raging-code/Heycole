# Build progress log

Tracks which parts have been generated and applied. Update the status
column yourself as you run each patch.

| Part | Description                                      | Status      |
|------|---------------------------------------------------|-------------|
| 1    | Repo skeleton (this zip)                          | ✅ Delivered |
| 2    | Pi: FastAPI hardware service + GPIO + allowlist   | ✅ Verified on Pi (starts on boot via systemd) |
| 3    | PC: hardware client + connection handling          | ✅ Verified against Pi |
| 4    | PC: audio pipeline (mic/speaker, VAD)              | ✅ Verified |
| 5    | PC: wake-word integration                           | ✅ Working (placeholder `hey_jarvis`; train `hey_cole.onnx`) |
| 6    | PC: speaker verification + confidence bands        | ✅ Working (threshold may need tuning: one false reject) |
| 7    | PC: credentials + offline recovery code             | ⏭ Skipped (school lab) |
| 8    | PC: command learning database                       | ✅ Applied (patch_08; run tests + try by voice) |
| 9    | PC: LLM + ASR integration                            | ✅ ASR + rule-based interpreter done; LLM optional |
| 10   | PC: TTS + full voice loop                            | ✅ Verified (PowerShell voice; `pip install pywin32` optional) |
| 11   | PC: dashboard backend + frontend scaffold           | 🔨 In progress (11A done: event bus + activity log; 11B done: login + tokens; 11C done: read-only API; 11D done: live events; 11E done: dashboard write API; 11F done: settings + diagnostics; 11G done: voice enrol + test jobs) |
| 12   | PC: dashboard pages + mini-bot states                | 🔨 In progress (12A done: page scaffold, sign-in, Overview, mini-bot; 12B done: Voice & Security, Learned Commands) |

## Notes

- Mark a row ✅ once you've run its patch script and confirmed it works.
- If a patch fails or you skip one, note why here so the next patch
  (and the next conversation turn) has context.
