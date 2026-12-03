# Part 24 - "unrecognised voice" wording

When a voice is not accepted, Cole now says the same thing whether nobody is enrolled or a stranger spoke.

| Where | Before | Now |
|---|---|---|
| Voice loop console, nobody enrolled | `NOT_ENROLLED: Your voice is not enrolled yet.` | `UNRECOGNISED: I don't recognise that voice.` |
| Voice loop console, a stranger | `REJECTED: I don't recognise that voice.` | `UNRECOGNISED: I don't recognise that voice.` |
| Dashboard activity feed / Overview "last voice check" | "No voice enrolled (yet)" | "Voice not recognised" |
| Dashboard recognition-test line | "No voice enrolled" | "Not recognised" |

Nothing else changes: an unrecognised voice still beeps once, three in a row still lock Cole (also with nobody enrolled), and
only the admin password unlocks.

Kept on purpose, because they are set-up messages and not a voice being rejected: the start-up line
"No voiceprint enrolled: ...", the "voiceprint deleted" note, and "No voice is enrolled yet. Enrol first." on the Test button.

## After applying

```
cd pc/app/dashboard_frontend
npm run build
```
Then restart `python -m app.dashboard_backend` and `python -m app.interpreter listen`.
