# Hey Cole — Technical Plan v1.2 (condensed reference)

Full formatted version: `ACT_8_Hey_Cole_Technical_Plan_v1_2.pdf`
(keep that alongside this repo — this file is a working reference for
build purposes, not a replacement).

## Architecture

- **PC**: wake word, speaker verification, ASR, LLM, TTS, command
  learning, credentials, dashboard backend + frontend. All AI lives
  here.
- **Raspberry Pi 5 (2GB)**: FastAPI service exposing only the approved
  LED/buzzer action schema. No AI, no persistent app data beyond its
  own service config. Independently re-validates every request against
  its own allowlist before touching GPIO.

## Allowed hardware actions

| Device              | Allowed operations          |
|---------------------|------------------------------|
| LED 1, LED 2, LED 3  | ON, OFF, TOGGLE, BLINK       |
| All LEDs             | ALL ON, ALL OFF, BLINK ALL   |
| Buzzer                | BEEP, REPEATED BEEP, SIREN, STOP |

## System states

BOOTING, SETUP_REQUIRED, ARMED, VERIFYING, READY, PROCESSING,
EXECUTING, LOCKED, OFFLINE, PI_UNREACHABLE.

## Two-tier verification confidence (Section 6.2 of the plan)

| Band              | Condition                                   | Effect                        |
|-------------------|----------------------------------------------|-------------------------------|
| Very-low           | Audio too degraded/short for reliable scoring | Retry prompt, no counter increment |
| Medium-low         | Clear audio, below acceptance threshold       | Counts as 1 failed attempt    |
| At/above threshold | Match meets acceptance threshold               | Owner recognized, counter resets |

Exact numeric thresholds are tuned during Phase 5 testing — not fixed
in code as magic numbers; they live in `pc/config/verification.yaml`.

## Lockout / recovery

- 3 consecutive valid failed attempts → LOCKED.
- Unlock via: verified owner voice, admin password, or offline
  recovery code.
- Recovery code use **forces an immediate admin password reset**.
- Recovery code and admin password hashes live in
  `pc/data/credentials.db` only — never shared with other services.

## Data isolation (Section 4 / 10 of the plan)

Each service owns exactly one database and must never cascade-delete
into another:

| DB                  | Owned by                         |
|----------------------|-------------------------------------|
| voice_auth.db         | Voice auth / re-enrollment service |
| wakeword/             | Wake-word management               |
| commands.db           | Command learning                    |
| conversation.db        | Memory service                      |
| system.db              | Settings service                    |
| credentials.db          | Auth/recovery service               |
| activity.db              | Append-only event log               |

Re-enrolling the owner voice must **never** touch any DB other than
`voice_auth.db`.

## Processing sequence

1. Mic (PC) captures audio, VAD detects speech.
2. openWakeWord (PC) detects "Hey Cole".
3. ECAPA-TDNN (PC) scores speaker match (two-tier rule).
4. ASR (PC) transcribes.
5. Command learner (PC) checks known phrases; else LLM (PC) interprets.
6. Pydantic + allowlist (PC) validate the proposed action.
7. PC sends validated action to Pi's FastAPI endpoint over LAN.
8. Pi re-validates independently, then GPIO executes.
9. TTS (PC) responds; WebSockets update dashboard.

## Full plan

See the PDF for full prose, electrical requirements, dashboard specs,
and the full acceptance-testing checklist — this file only captures
what's needed to keep patches consistent with each other.
