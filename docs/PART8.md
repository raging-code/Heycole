# Part 8 - Command learning (commands.db)

Applied by `patch_08_pc_commands.mjs`. PC only. Needs Part 9c/9d (interpreter + runner).

Cole remembers phrases you teach him. A learned phrase maps to one or more normal hardware actions.

## Say it
| You say | Cole does |
|---|---|
| "Hey Cole, **when I say party mode, blink all the lights and beep**" | learns it: "Got it. Party mode means: All lights blinking. Beep." |
| "Hey Cole, **party mode**" | sends those actions to the Pi: "Running party mode." |
| "Hey Cole, **forget party mode**" | deletes it |
| "Hey Cole, **what commands do you know?**" | reads the list |

Other ways to teach: `learn party mode: blink all the lights`, `remember that party mode means ...`,
`teach you party mode to do ...`. If Whisper drops the comma it still works: the actions start at the
first action word (turn, blink, beep, siren, ...). Teaching the same phrase again replaces it.

## Try it without voice (PowerShell, inside pc\)
```powershell
pytest -q tests/test_commands.py
python -m app.commands say "when I say party mode, blink all the lights and beep"
python -m app.commands say "party mode"
python -m app.commands list
python -m app.commands forget "party mode"
python -m app.interpreter listen          # the real thing: teach and run by voice
```
`python -m app.commands` never contacts the Pi; it only shows what would be sent.

## Safety rules (all tested)
- What you teach must be a normal command Cole already understands, so a learned command can only
  contain allowlisted actions. Actions are validated when saved **and** when loaded: a hand-edited
  database row with a forbidden action is ignored, never run.
- A phrase that is already a built-in command ("turn on the red light", "stop", "is the red light on")
  cannot be taught, so nothing can hide or override `stop`.
- An unclear action part ("turn on the light") is refused, not guessed.
- Teach / forget / list never send anything to the Pi.
- Speech-to-text slips ("party mood") still match, but only when exactly one stored phrase is very close
  (similarity >= 0.9). Two close candidates: Cole does nothing.
- Max 50 learned commands, phrases up to 6 words. Everything goes through the speaker check first, as usual.
- Only `app/commands/store.py` touches `data/commands.db` (git-ignored; path from `databases.commands`).
