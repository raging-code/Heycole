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
| 7    | PC: credentials + offline recovery code             | ✅ Applied (patch_07: admin password in credentials.db, recovery code, unlock; see docs/PART7.md) |
| 8    | PC: command learning database                       | ✅ Applied (patch_08; run tests + try by voice) |
| 9    | PC: LLM + ASR integration                            | ✅ ASR + rule-based interpreter done; LLM optional |
| 10   | PC: TTS + full voice loop                            | ✅ Verified (PowerShell voice; `pip install pywin32` optional) |
| 11   | PC: dashboard backend + frontend scaffold           | ✅ Applied (11A-11G: activity log, login, read API, live events, write API, settings + diagnostics, voice jobs) |
| 12   | PC: dashboard pages + mini-bot states                | ✅ Applied (12A-12C: sign-in, Overview, Voice & Security, Learned Commands, AI Settings, System Settings; try each page in the browser) |
| 13a  | PC: wake by phrase ("Hey Cole" without a trained model) | Applied (docs/PART13A.md; train hey_cole.onnx later and auto switches to it) |
| 13b  | PC: Tagalog / Taglish commands | Applied (docs/PART13B.md; --multilingual switches the speech model) |
| 13c  | PC: join short "Hey Cole ..." fragments (fixes RETRY too short) | Applied (docs/PART13C.md) |
| 13d  | PC: print the voice score in listen | Applied (docs/PART13D.md) |
| 13e  | PC: Tagalog repairs, listen window fix, one transcription per command | Applied (docs/PART13E.md) |
| 13f  | PC: split-word paandarin | Applied (docs/PART13F.md) |
| 14   | PC: small fast model for the wake phrase | Applied (docs/PART14.md; run python -m app.asr download) |
| 14b  | PC: wake model listens for English | Applied (docs/PART14B.md) |
| 14c  | PC: more spellings of the wake name | Applied (docs/PART14C.md) |
| 14d  | PC: goal / gold / cold as wake name spellings | Applied (docs/PART14D.md) |
| 15   | PC: faster replies (fast path, shorter silence, timing line) | Applied (docs/PART15.md) |
| 16   | PC: one-word wake spellings (HECOL), slow-path diagnostic | Applied (docs/PART16.md) |
| 17   | PC: fast-model hint, quicker spoken replies, more wake spellings | Applied (docs/PART17.md) |
| 18   | PC: Hold-to-talk button on the dashboard (no wake phrase) | Applied (docs/PART18.md; rebuild the page: npm run build) |
| 19   | PC: natural voice (Andrew) with Windows-voice fallback | Applied (docs/PART19.md; pip install -U edge-tts) |
| 20   | PC: beep on unrecognised voice, lock after 3 (even if not enrolled), steadier Pi link, .gitignore | Applied (docs/PART20.md) |
| 21   | PC: lock screen (only a password box after 3 unrecognised voices; only the password unlocks) | Applied (docs/PART21.md; rebuild the page: npm run build) |
| 22   | PC: enrolling / voice test no longer counts towards the 3-unrecognised-voices lock | Applied (docs/PART22.md) |
| 23   | PC: speed (speaker model threads, automatic Whisper threads, shared models, parallel start-up, pre-made replies) | Applied (docs/PART23.md) |
| 24   | PC: "unrecognised voice" wording instead of "not enrolled" | Applied (docs/PART24.md; rebuild the page: npm run build) |
| 25   | Timed actions: "siren for 3 seconds" / "blink all for 10 seconds" now run exactly that long (Pi + PC) | Applied (docs/PART25.md; copy BOTH pi/ and pc/ and restart the Pi service) |

## Notes

- Mark a row ✅ once you've run its patch script and confirmed it works.
- If a patch fails or you skip one, note why here so the next patch
  (and the next conversation turn) has context.
