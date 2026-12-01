# Part 7 - Admin password and offline recovery code

Applied by `patch_07_pc_credentials.mjs`. PC only. Needs 12C (it adds a card to Voice & Security and a link on the sign-in page).
Part 7 was skipped earlier for the school lab; this adds it without changing anything that already works.

After applying: `npm test` and `npm run build` in `pc\app\dashboard_frontend`, then `pytest -q` in `pc`.

## What it does
| Piece | How it works |
|---|---|
| Admin password | Saved in `pc/data/credentials.db` as a salted scrypt hash (Python standard library, no `argon2` needed). Once one is saved, it **replaces** the start-up password (`HEYCOLE_DASHBOARD_PASSWORD` or the random one printed at start). Until then nothing changes |
| Recovery code | 20 letters and digits in groups of four (`ABCD-EFGH-JKLM-NPQR-STUV`, no `I O 0 1`). Shown **once** when you make it; only its hash is kept. Making a new one stops the old one. It works **once** |
| Using the code | On the sign-in page: **Forgot the password?** Enter the code **and** a new password in the same step. The password is changed, the code is used up, and you are signed in. A new password that is too short does not use up the code |
| Unlock | After 3 failed voice checks Cole locks. Voice accepted again still unlocks it, as before. Now the admin password (or the recovery code) can too: the dashboard or the command line leaves a note in `credentials.db`, and `listen` sees it within half a second |
| Limits | Wrong passwords and wrong codes count towards the same limit as the sign-in: 5 a minute per address |
| History | The activity history says that the password or code was changed or used, never what it was |

## Dashboard (Voice & Security, last card)
- **Change the password**: current password, new password twice. Needs 8 to 200 characters.
- **Make a recovery code**: asks for your password, shows the code once with a Copy button. Write it down and keep it off this PC.
- **Unlock Cole**: asks for your password, then tells the voice loop to unlock.

A wrong password here shows "That password is wrong" and does not sign you out.

## Command line (works without the dashboard)
```
python -m app.credentials status           what is saved (never the secrets)
python -m app.credentials set-password     set or change the admin password
python -m app.credentials recovery-code    make a new code (asks for the password)
python -m app.credentials recover          use the code: set a new password
python -m app.credentials unlock           unlock the voice loop
```

## Server calls
`GET /api/security`, `POST /api/security/password`, `/security/recovery-code`, `/security/unlock` (login token **and** password),
`POST /api/login/recover` (no login). Code: `app/credentials/`, `app/dashboard_backend/routes_security.py`.

## If you lose both the password and the code
You have the PC, so you can start over: stop the dashboard, delete `pc\data\credentials.db`, and start it again. It goes back to the
start-up password (`HEYCOLE_DASHBOARD_PASSWORD`, or the random one printed at start). Then set a new password and make a new code.

## Hand check (about 5 minutes)
1. Voice & Security, last card: change the password. Sign out and in with the new one; the old one must fail.
2. Make a recovery code and write it down. Press **I have saved it**; the code must not show again.
3. Sign out. **Forgot the password?** Enter the code and a new password. You should be signed in, and the card should say there is no recovery code.
4. Make a new code, then run `python -m app.credentials status` to see both are saved.
5. Lock Cole: with `listen` running, let three strangers' voices fail (or lower the acceptance threshold briefly). Press **Unlock Cole**; `listen` prints `[unlock]`.

## Known limits
- Changing the password does not sign out windows that are already signed in; they stop working when their 12 hours end.
- The voice loop does not ask for the password by voice. Unlocking is done from the dashboard or the command line.
- Nothing here is shown on the Pi. The password and code never leave the PC.
