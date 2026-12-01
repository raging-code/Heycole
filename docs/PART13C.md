# Part 13c - "RETRY: too short" in phrase mode

Applied by `patch_13c_pc_phrase_join.mjs`.

## The problem
In phrase mode every utterance (a stretch of speech closed by a pause) is judged on its own. If it starts with
"Hey Cole", whatever text follows counts as the whole command, and the speaker check then needs at least
`verification.min_audio_seconds` (1.0 s) of audio. When the utterance was only a short fragment, for example
"Hey Cole, pailawin mo nga" said before a pause, or "Hey Cole" that Whisper turned into extra words, the speaker check
answered `RETRY: too short`, and the rest of the sentence was thrown away. That is why the RETRY appeared before
you had finished the command.

## What changed
- `wakeword.phrase_min_command_seconds: 1.0` - a "Hey Cole ..." utterance shorter than this is not treated as a
  complete command. Keep it equal to `verification.min_audio_seconds`.
- `wakeword.phrase_join_fragments: true` - such a fragment (and "Hey Cole" on its own) is kept for
  `listen_window_seconds`, and the next utterance is joined onto it. The speaker check and Whisper get the whole
  sentence; the wake phrase is removed from the text as for a sentence said in one breath.
- `wakeword.phrase_debug: true` is switched on: every transcript is printed as `(heard 0.8 s) "..."`, so you can see
  what Whisper wrote and how long each piece was. Turn it off again when things work (it prints what was said).
- A RETRY now shows how much audio there was: `RETRY: ... [0.7 s of audio]`.

Both new settings default to off in the code, so nothing changes unless `system.yaml` turns them on (this patch does).

## Try it
```powershell
node .\patch_13c_pc_phrase_join.mjs
cd pc
pytest -q
python -m app.interpreter listen --dry-run
```
Say "Hey Cole, pailawin mo nga yung red LED" with the pauses you normally make, then "Hey Cole", a pause, and a
short command. If it still fails, copy the `(heard ... s) "..."` and `RETRY ... [... s of audio]` lines.

## Limits
- A real command that is really short ("Hey Cole, off") is also held back until you say more; it is not run on its own.
- Joining makes the speaker check and Whisper process a little more audio.
- Not tried with your voice. Tested with scripted transcripts and synthetic audio only.
