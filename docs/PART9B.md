# Part 9b - Cut the wake word off the audio

Applied by `patch_09b_pc_wake_trim.mjs`. Fixes the problem where Whisper wrote "hey jarvis" as
"Hey HRVs" or "These are the" and left it in the command text.

## What changed
Before: the whole utterance ("hey jarvis, turn on the red light") went to Whisper and the wake phrase was
removed from the *text* by spelling. That only works if Whisper spells the wake word the way we expect.

Now: the wake gate tells the voice chain *when* the wake word was detected (`wake_offset_s`). The chain
cuts the audio there and Whisper only hears "turn on the red light". This works for any wake word,
including the real "Hey Cole" model later.

Details:
- The detector fires close to the end of the wake word, not exactly at it. The cut looks for the quietest
  moment (the tiny gap between the wake word and the command) within 0.30 s before to 0.10 s after the
  detection point, and cuts there.
- If there is no clear gap, it cuts 0.10 s *before* the detection point. A sliver of the wake word may
  remain; the first syllable of the command is never clipped on purpose.
- The speaker check still hears the **whole** utterance (more audio gives a more reliable score).
- If you said the wake word, paused, then said the command (follow-up), nothing is cut.
- The text-based removal of "cole / jarvis ..." still runs afterwards as a second safety net.

## Try it (PowerShell, from the repo root)
```powershell
node .\patch_09b_pc_wake_trim.mjs
cd pc
pytest -q
python -m app.asr listen --save
```
Say "hey jarvis, turn on the red light" in one breath, three or four times.

`--save` writes two WAV files per command into `pc\data\audio_debug\`:
- `trim_HHMMSS_full.wav`  the whole utterance
- `trim_HHMMSS_cut.wav`   what Whisper actually heard after the cut

Play the `_cut` file. It should start at "turn" with no (or only a tiny bit of) "hey jarvis".
The console also prints how much was cut, e.g. `[wake word cut: 0.84 s of 1.52 s]`, and, if the text
changed after the wake phrase was stripped, what Whisper originally heard.

## Settings (pc/config/system.yaml -> asr)
| Setting | Default | Meaning |
|---|---|---|
| `wake_trim` | true | cut the wake word off before transcribing (false = old behaviour) |
| `wake_trim_before_s` | 0.30 | how far before the detection point to look for the gap |
| `wake_trim_after_s` | 0.10 | how far after it to look |

Tuning from what you hear in the `_cut` files:
- Command starts clipped ("urn on the red light"): lower `wake_trim_after_s` to 0.05, or set
  `wake_trim_before_s: 0.40`, so the cut happens earlier.
- A bit of the wake word is left ("vis, turn on..."): raise `wake_trim_after_s` to 0.15.
- Still unsure: set `wake_trim: false`; the old text-based removal is used.

## Not covered
Real wake-word timing differs between models. This was checked on synthetic audio and with the gate
tests, not on your voice. The `--save` files are how we find out.
