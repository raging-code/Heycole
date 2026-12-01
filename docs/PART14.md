# Part 14 - a fast model for "Hey Cole"

Applied by `patch_14_pc_fast_wake_model.mjs`.

Every utterance used to be transcribed by the `small` model just to find out whether it starts with "Hey Cole". `small`
always processes a fixed 30 s window, so even a 1 s clip took about 2.8 s. Now a smaller model, `asr.wake_model_size: base`,
does that check, and `small` only reads the command.

- "Hey Cole" ... pause ... command: the small model reads only the command (once).
- One breath ("Hey Cole, pailawin mo ..."): `base` finds the wake phrase, then `small` reads the sentence. The `base`
  text is NOT used for the command, so Tagalog accuracy stays the same as before.
- Nothing else changes: speaker check, interpreter and allowlist are the same.

Setup (once, needs internet, about 150 MB):

    cd pc
    python -m app.asr download        # also fetches the wake model
    python -m app.asr status          # shows both models

If "Hey Cole" is missed too often, `base` is hearing it badly: set `wake_model_size: small` (the old behaviour, slower)
or `tiny` (faster, less accurate). `wake_model_size: ""` also restores the old behaviour. Compare the
`(heard ..., transcribed in ... s)` lines. A command is always read by `model_size`, so the wake model does not affect
what the interpreter understands.
