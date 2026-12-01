# Part 11G - Dashboard server: enrol / re-enrol your voice and the recognition test

Applied by `patch_11g_pc_dashboard_voice.mjs`. PC only. Needs 11A-11F. Every route needs the login token.

These two things use the PC's microphone, so they run as a **background job**: the request returns at once and the page
asks for progress about once a second. One job runs at a time.

| Endpoint | Body | Does |
|---|---|---|
| `GET /api/voice` | | voice-check state (enrolled? samples? speaker model downloaded?) plus the current job |
| `POST /api/voice/enroll` | `{"confirm": "re-enroll"}` | start recording the 5 enrollment sentences. `confirm` is only needed when a voice is already enrolled |
| `POST /api/voice/test` | `{"attempts": 5}` | start the recognition test (1 to 10 attempts). Say anything; each attempt gives a score and a band |
| `GET /api/voice/job` | | progress of the current or most recent job |
| `POST /api/voice/job/cancel` | | stop the running job. Nothing is changed |
| `POST /api/voice/clear` | `{"confirm": "delete voice"}` | delete the saved voiceprint |

## What a job looks like
`GET /api/voice/job` returns `{"job": {...}}`:

| Field | Meaning |
|---|---|
| `status` | `idle`, `running`, `done`, `failed` or `cancelled` |
| `step` | `starting`, `loading`, `recording` (enrol), `listening` (test), `saving`, `stopping`, `done`, `failed`, `stopped` |
| `prompt`, `n`, `total` | the sentence to say now, and which one it is (3 of 5) |
| `log` | short messages ("Sample accepted.", "I could barely hear that ...") |
| `report` | enrol: `scores`, `min_score`, `mean_score`, `consistent`, `suggested_threshold`, `warnings`. Test: `attempts`, `accepted`, `min_score`, `max_score`, `mean_score`, `threshold` |
| `samples` | test only: one item per attempt: `band`, `score`, `accepted`, `hint` |
| `saved` | enrol only: true once the new voiceprint is stored |
| `message` | the outcome in plain words |

## Rules (all tested)
- **Re-enrolling touches `voice_auth.db` only** (plan Sections 4 and 10). Commands, settings, history and the wake word are never touched.
- **The old voiceprint is replaced in one step at the very end.** A cancelled, failed or inconsistent run leaves the old voiceprint exactly as it was.
- Samples that do not agree with each other are not saved (the dashboard has no "save anyway"). One odd sample is replaced automatically, up to 3 times, like the command-line `enroll`.
- Replacing an enrolled voice needs the exact word `re-enroll`; deleting it needs the exact words `delete voice`.
- The recognition test saves nothing and never counts towards the lockout. It only shows scores.
- Only voiceprint numbers are stored, never recordings. Audio, voiceprints, scores in the history and file paths are never returned.
- A silent or missing microphone ends the job as `failed` with a clear message (3 sentences in a row with nothing heard). The microphone is always released, even on errors.
- Starting a second job while one runs gives 409. So does enrolling without the speaker model (`python -m app.verification download`) or testing with nobody enrolled.
- Stopping the dashboard server stops a running job and releases the microphone.
- Each job start and finish is written to the activity history as a new event type `voice` (`change`: enroll, test, job or clear; `status`), so it shows live on open dashboards. Scores are not put in the history.

## Two things to know
1. **After a new enrolment, stop the voice loop (`listen`) and start it again.** It reads the voiceprint when it starts.
2. **Do not run a job while `listen` is running.** Both would listen to the same microphone.

## Try it
```powershell
cd pc
$env:HEYCOLE_DASHBOARD_PASSWORD = "pick-something-long"
python -m app.dashboard_backend
```
Second window:
```powershell
$r = Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/login -ContentType application/json -Body '{"password":"pick-something-long"}'
$h = @{Authorization="Bearer $($r.token)"}
Invoke-RestMethod http://127.0.0.1:8000/api/voice -Headers $h
# test (needs an enrolled voice): say a few things
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/voice/test -Headers $h -ContentType application/json -Body '{"attempts":3}'
# watch it
1..20 | % { (Invoke-RestMethod http://127.0.0.1:8000/api/voice/job -Headers $h).job | Select status,step,prompt,n,message; Start-Sleep 1 }
# re-enrol (add the confirm if a voice already exists)
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/voice/enroll -Headers $h -ContentType application/json -Body '{"confirm":"re-enroll"}'
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/voice/job/cancel -Headers $h
```

## Not here yet
- Password change and recovery-code regeneration (needs Part 7, credentials, which was skipped).
- Conversation memory controls (no memory service exists yet), language, buzzer duration and factory reset.
