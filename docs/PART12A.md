# Part 12A - Dashboard page: sign-in, Overview and the mini-bot

Applied by `patch_12a_pc_dashboard_frontend.mjs`. PC only. Needs 11A-11G. Adds the React + Vite page in
`pc/app/dashboard_frontend/` and lets the dashboard server serve it.

12A builds the page frame (sign-in, navigation, live connection) and the **Overview**. The other four pages
(Voice & Security, Learned Commands, AI Settings, System Settings) show "not built yet" until 12B and 12C. Their
server side already exists (11E-11G).

## Build and run
First time only (needs internet once, to download React and Vite; afterwards the dashboard works offline):
```powershell
cd pc\app\dashboard_frontend
npm install
npm run build
cd ..\..
$env:HEYCOLE_DASHBOARD_PASSWORD = "pick-something-long"
python -m app.dashboard_backend
```
Open `http://localhost:8000` and sign in. Run `npm run build` again after any change to the page.

To edit the page and see it change at once, keep the server running and in a second window:
```powershell
cd pc\app\dashboard_frontend
npm run dev
```
Open `http://localhost:5173`. It forwards `/api` and the live socket to the server on port 8000.

## The mini-bot (plan Section 9.1)
One face per state, drawn as SVG, no images. The face follows the voice loop's events:

| Face | Shows when |
|---|---|
| Idle | waiting for the wake word |
| Listening | `wake` event |
| Thinking | `heard`, `thinking` or `action` event |
| Speaking | `speaking` event |
| Owner recognised | `verified` event with outcome `command` or `no_speech` (about 4 s) |
| Unknown voice | `verified` event with outcome `rejected` (about 5 s) |
| Locked | `verified` event with outcome `locked`. Stays until the owner's voice is accepted again |
| Hardware fault | the Pi link is `PI_UNREACHABLE` or `PI_FAULT`, and nothing else is happening. Different face and colour from Locked |

Rules (all tested in `npm test`):
- **Locked wins over everything.** Hardware fault never hides a conversation: it only shows while Cole is idle.
- A state whose follow-up event never arrives (for example the voice loop was stopped) falls back to idle after 12 to 30 s.
- When the page opens, the last 30 events are replayed. They update "last heard", "last voice check" and the locked state, but never start an animation.
- With the voice check switched off (`listen --no-verify`) the face goes to Listening, never to "Owner recognised".
- Animations stop if the system asks for reduced motion.

## Overview contents
Mini-bot and state, last thing heard, then rows for: owner voice (enrolled, samples, speaker model), last voice check,
Raspberry Pi link, LEDs and buzzer (live), this dashboard's connection, internet as the browser sees it, and the last 8
events in plain words. The Pi state is asked from the dashboard server every 5 s while the tab is visible, and again right
after an action. The page never calls the Pi itself.

## Server side
`dashboard_backend/static.py` serves `dist/`:
- `/` and any non-API path give `index.html`, so a refresh on `#voice` works. `/assets/...` is cached for a year.
- An unknown `/api/...` path is a plain 404. A missing `.js` or `.css` is a 404, not the app page.
- Nothing outside `dist/` can be reached (no `..`, no backslashes, no hidden files, no symlinks out).
- Pages carry a strict content policy (own scripts only, no framing) and `nosniff`.
- No build yet: a short page explains how to build, and the API keeps working.

## Things to know
1. The token is kept in the browser's session storage: a refresh keeps you signed in, closing the tab signs you out. An
   expired login returns you to the sign-in page.
2. The Locked face is remembered by the page, not by the voice loop. If you restart `listen` while it is locked, the voice
   loop starts unlocked but the page still shows Locked until the next accepted voice.
3. "Internet (this browser)" is the browser's own online flag. The PC makes no internet check.
4. The Hardware fault face uses the dashboard server's own Pi connection (checked every 5 s), not the voice loop's.
5. If `listen` is not running, the face stays on Idle (or Hardware fault), because nothing sends events.

## Check it
```powershell
cd pc\app\dashboard_frontend
npm test                      # 17 tests, no install needed
cd ..\..
pytest -q tests/test_dashboard_static.py
pytest -q
```
Then try it by hand with the voice loop running in another window (`python -m app.interpreter listen --dry-run`):
say "Hey Cole, turn on the red light" and watch the face go Listening, Owner recognised, Thinking, Speaking, Idle.
Switch the Pi off, or set a wrong `pi_connection.host`, to see the Hardware fault face within about 5 to 10 s.

## Next
12B: Voice & Security and Learned Commands pages. 12C: AI Settings and System Settings.
