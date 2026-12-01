# Part 13a - "Hey Cole" without a trained model

Applied by `patch_13a_pc_phrase_wake.mjs`.

## Why
openWakeWord can only hear the phrase it was trained on. There is no ready-made "hey cole" model, so until
you train `hey_cole.onnx` (docs/WAKEWORD_TRAINING.md) Cole could only be woken with "Hey Jarvis".

## What changed
A second way to wake Cole: **by phrase**. Every utterance the microphone picks up is turned into text by the
speech model (Whisper). If the text starts with "hey cole" (or "ok cole", "cole, ..."), it counts as a wake.
The rest of the loop (speaker check, interpreter, Pi, spoken reply) is unchanged.

`wakeword.mode` in `pc/config/system.yaml`:

| mode | meaning |
|---|---|
| `auto` (set by this patch) | use the trained model if `pc\data\wakeword\hey_cole.onnx` exists, otherwise wake by phrase |
| `phrase` | always wake by phrase, even if a model file exists |
| `model` | the old behaviour: only the model (the `hey_jarvis` placeholder until you train `hey_cole.onnx`) |

So when you train and copy in `hey_cole.onnx` later, `auto` switches to it by itself. Nothing to edit.

## Trade-offs (read this)
- **Privacy.** The model gate never turns speech into text before the speaker check. The phrase gate does:
  anyone's speech that the microphone detects is transcribed in memory, to look for the phrase. The text is
  not saved, not sent to the dashboard and not printed (unless `phrase_debug: true`). Utterances without the
  phrase are dropped. The speaker check still decides who may give commands.
- **Speed.** Each detected utterance costs one Whisper run before anything else happens, so the reply is
  slower than with the model gate (not measured on your PC; `python -m app.asr listen` prints how long one
  run takes). A command that starts with the phrase is transcribed a second time by the voice chain.
- **CPU.** TV, other people talking or a long conversation near the mic keep Whisper busy. Speech longer
  than `phrase_max_utterance_seconds` (default 10 s) is skipped without being transcribed.
- **Spelling.** Whisper may write "Cole" as "Coal", "Kohl", "Call". The accepted spellings are
  `asr.wake_phrase_names` in system.yaml. "hey" / "hi" / "hello" / "ok" / "okay" before the name are accepted.
  The name alone only counts when followed by punctuation ("Cole, turn on ...").
- **False wakes.** Anyone saying "hey cole" gets as far as the speaker check, like with the model.
  A stranger saying it counts as one failed voice attempt towards the lockout, as before.

## Try it (PowerShell, from the repo root)
```powershell
node .\patch_13a_pc_phrase_wake.mjs
cd pc
pytest -q
python -m app.wakeword status
python -m app.interpreter listen --dry-run
```
`status` should say `PHRASE mode`. Then say "Hey Cole, turn on the red light" in one breath, and also
"Hey Cole" ... pause ... "turn on the red light".

## If it does not wake
Set `phrase_debug: true` under `wakeword:` in system.yaml and restart `listen`. Every utterance that was
**not** recognised as the wake phrase is printed, for example `(not the wake phrase) "Hey Call, turn on..."`.
Add the spelling Whisper used (here `call`) to `asr.wake_phrase_names`. Turn `phrase_debug` off again afterwards,
because it prints what was said.

## Not covered
- `python -m app.wakeword test` and `gate-test` still use the model detector (the placeholder). They do not
  test phrase mode; use `python -m app.interpreter listen --dry-run` for that.
- `python -m app.asr listen` still uses the model gate.
- The dashboard's wake-word card still reads "Placeholder (hey_jarvis)" while phrase mode is active.
- Checked here with scripted transcripts, not with your voice and microphone.
