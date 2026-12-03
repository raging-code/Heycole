# Part 18 - hold to talk

A **Hold to talk** button on the dashboard Overview page. Hold it, speak, let go: Cole transcribes what you said as the
command. No "Hey Cole" is needed. Everything else is unchanged: saying "Hey Cole ..." still works exactly as before, the
same commands, the same replies, the same hardware actions, and the mini-bot follows along (Listening, Thinking ...).

## How to use

1. Start the voice loop as usual: `python -m app.interpreter listen`
2. Start the dashboard: `python -m app.dashboard_backend`, sign in, open Overview.
3. Hold the button (mouse, finger, or Space / Enter while it has focus), speak, let go.

The button is greyed out with a hint while `listen` is not running. The PC's own microphone does the listening, the browser
only says "button down / up". A press shorter than 0.3 s is ignored ("hold the button while you speak" is printed).
If the browser tab is closed or the connection drops while the button is down, recording stops by itself after about 1.5 s.
The longest hold is 30 s.

## What it does and does not check

- The wake phrase is not needed. If you say it anyway ("Hey Cole, turn on the red LED") it is removed from the text.
- **The voice (speaker) check is skipped** for the button: you already signed in to the dashboard with the admin password,
  and a short command is often too short for a reliable voice score. To keep the voice check for the button too, start with
  `python -m app.interpreter listen --ptt-verify`.
- The small fast model is tried first, then the full model, same as for spoken commands.
- Switch the button off with `listen --no-ptt` (the dashboard then shows it greyed out).

## What changed

- `pc/app/ptt/` (new): `button.py` (two small files in `pc/data/ptt/` through which the dashboard and the voice loop
  talk) and `recorder.py` (records the mic while the button is held).
- `pc/app/dashboard_backend/routes_ptt.py` (new): `GET/POST /api/ptt`, needs the login token. `app.py` registers it.
- `pc/app/interpreter/__main__.py`: the listen loop also takes a recording from the button. Options `--no-ptt`, `--ptt-verify`.
- Dashboard page: `components/HoldToTalk.jsx`, `ptt.css`, one line in `pages/Overview.jsx`. **Rebuild the page once:**
  `cd pc/app/dashboard_frontend && npm run build`
- `pc/tests/test_ptt.py`.

Not changed: wake word, speaker check, ASR models, interpreter, Pi, `system.yaml`.
