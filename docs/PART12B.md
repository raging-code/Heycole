# Part 12B - Dashboard pages: Voice & Security and Learned Commands

Applied by `patch_12b_pc_dashboard_voice_commands.mjs`. PC only. Needs 12A (and through it 11A-11G). Adds two pages to the
React page in `pc/app/dashboard_frontend/`. No server code changes: every call below already exists from 11E and 11G.

After applying, rebuild the page: `npm run build` in `pc\app\dashboard_frontend`. The server serves the new build at once.

## Voice & Security (`#voice`)
| Part | What it does | Server call |
|---|---|---|
| Owner voice | Shows enrolled or not, the number of samples, the date, and whether the speaker model is downloaded | `GET /api/voice` |
| Enrol / Re-enrol | Records the enrolment sentences. Re-enrolling needs you to type `re-enroll` first | `POST /api/voice/enroll` |
| Test recognition | 3, 5, 8 or 10 attempts. Each one shows Recognised or Not recognised with its score, or the advice (too short, too quiet, distorted) | `POST /api/voice/test` |
| Stop | Cancels a running job. Nothing is changed | `POST /api/voice/job/cancel` |
| Delete voice | Needs you to type `delete voice`. Commands, settings and history are not touched | `POST /api/voice/clear` |
| Security settings | Threshold, failed attempts before lock, shortest recording, number of sentences. Read-only | `GET /api/voice` |
| Security log | The last voice checks and voice changes, newest first. Updates live | `GET /api/activity?type=verified` and `type=voice` |

How a job looks on the page: a progress bar, the sentence to say ("Sentence 3 of 5"), then the result in plain words. While a
job runs the page asks for progress once a second (never stacking requests, and not while the tab is hidden), and all the
other buttons are switched off. If you reload the page during a job, it picks the job up again.

Rules (the page follows the server's rules from 11G, it adds none of its own):
- The old voiceprint is replaced only when the new samples agree with each other. A stopped, failed or inconsistent run changes nothing, and the page says so.
- The page cannot save inconsistent samples: there is no "save anyway".
- A recognition test with 1 or 2 of 3 attempts accepted is shown in amber, not green.
- The suggested threshold from an enrolment is shown but never applied.

## Learned Commands (`#commands`)
| Part | What it does | Server call |
|---|---|---|
| Add a command | A name and one or more device + action rows (up to 8 rows here; the server also applies the `max_actions` setting) | `POST /api/commands` |
| List | Name, what it does, how often it was used. Alphabetical. A search box appears above 8 commands | `GET /api/commands` |
| Switch on/off | A switched-off command is kept and listed but Cole never runs it | `PATCH /api/commands/{name}` |
| Edit | Change the actions. The name and the on/off state stay | `PUT /api/commands/{name}` |
| Delete | Asks "Delete it?" first | `DELETE /api/commands/{name}` |
| Delete all | Needs you to type `reset commands`. Commands only | `POST /api/commands/reset` |

- The device and action lists come from the server (`GET /api/hardware`, the same allowlist the Pi uses). If the Pi is not set
  up, the page uses a built-in copy of the same list.
- The name hint on the page (too short, too long) is only a hint. The server decides: a name that is a built-in command, or
  already exists, comes back as a message under the heading.
- When you teach Cole by voice, the list updates by itself (the page reloads it on a `learned` event).

## Things to know
1. The page cannot tell whether the voice loop (`listen`) is running. The Voice page says in words to stop it first, because
   both would use the same microphone.
2. "Dismiss" on a finished job only hides it in this tab. Opening the page again shows the most recent job.
3. Password change and recovery code are shown as "not available yet" (they need Part 7, which was skipped).
4. The page does not change the acceptance threshold or other voice-check settings. They are read-only here.

## Check it
```powershell
node patch_12b_pc_dashboard_voice_commands.mjs
cd pc\app\dashboard_frontend
npm test              # 29 tests: 17 from 12A and 12 new
npm run build
cd ..\..
pytest -q
python -m app.dashboard_backend
```
Then open http://localhost:8000, sign in and try, in this order:
1. Learned Commands: add "party mode" with two actions, switch it off and on, edit it, delete it.
2. Say "Hey Cole, when I say disco, blink all the lights and beep" with `listen` running, and watch "disco" appear by itself.
3. Stop `listen`. Voice & Security: Test recognition with 3 attempts. Say something each time.
4. Re-enrol (type `re-enroll`), press Stop halfway, and check the voice test still works afterwards (nothing was changed).

## Next
12C: AI Settings and System Settings pages.
