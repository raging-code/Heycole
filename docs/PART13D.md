# Part 13d - show the voice score in `listen`

Applied by `patch_13d_pc_show_voice_score.mjs`.

`listen` said `REJECTED: I don't recognise that voice.` without the number behind it, so there was no way to tell
"just under the threshold" from "nowhere near". Now every speaker check prints a line before the result:

    voice score 0.36 (accepted at 0.40 or more, 2.1 s of audio)

How to read it (ECAPA scores; see docs/PART6.md):
- Your own voice usually lands between about 0.4 and 0.8. Slightly under the threshold, for example 0.30-0.39:
  the threshold is a little strict for your mic and room. Re-enroll in your normal speaking position, or lower
  `verification.acceptance_threshold` a bit. Every step down makes it easier for someone else to be accepted.
- Far under (below about 0.2): a different microphone or input device than at enrollment, a very quiet or noisy take,
  or enrollment done with very different speech. Check `audio.input_device`, then re-enroll.
- Compare with `python -m app.verification test`, which scores a single utterance. If `test` scores you much higher
  than `listen` does, the difference is the joined "Hey Cole" + command audio from Part 13c.

Nothing about who is accepted changes: only the printing.
