# Part 5 — Wake word ("Hey Cole")

Applied by `patch_05_pc_wakeword.mjs`. PC only. Needs Part 4.

## Install and try (PowerShell, from the repo root)
```powershell
node .\patch_05_pc_wakeword.mjs
cd pc
pip install openwakeword
python -m app.wakeword download      # feature models + the placeholder model (from GitHub)
python -m app.wakeword status        # shows which model is in use
pytest -q
python -m app.wakeword test          # live score bar - say "hey jarvis" (see below)
python -m app.wakeword gate-test     # say "hey jarvis, turn on the red light"
```

## Important: "Hey Cole" is not trained yet
openWakeWord ships ready-made models for a few phrases (`hey_jarvis`, `alexa`, `hey_mycroft`, `hey_rhasspy`)
but not for "Hey Cole". Until you train one, the system uses the **placeholder `hey_jarvis`**
(`wakeword.placeholder_model` in `system.yaml`), so everything downstream can be built and tested now.
Say **"hey jarvis"** while testing. To switch to "Hey Cole" follow `docs/WAKEWORD_TRAINING.md`, save the file as
`pc\data\wakeword\hey_cole.onnx`, and it is picked up automatically. Set `placeholder_model: ""` when you
want a missing custom model to be an error instead of a silent fallback.

## How the gate works
`WakeGate` sits between the audio pipeline and everything after it. Frames carry global index numbers, so a wake
detection can be matched to the exact utterance it belongs to:

| You say | Result |
|---|---|
| "Hey Cole, turn on the red light" (one breath) | delivered immediately as a command |
| "Hey Cole" ... pause ... "turn on the red light" | wake word alone arms the gate for `listen_window_seconds` (8 s); the next utterance is delivered as a follow-up |
| anything else | ignored, never leaves the gate |

```python
pipe = AudioPipeline(load_audio_config())
gate = WakeGate(pipe, WakeWordDetector.from_config(load_wakeword_config()), pipe.cfg,
                on_wake=..., on_state=...)       # callbacks for the dashboard / mini-bot
pipe.start()
cmd = gate.get_command(timeout=30)               # or: cmd = await gate.next_command()
cmd.utterance.audio  # int16 16 kHz audio -> speaker verification (Part 6) and ASR (Part 9)
```
`pipeline.speak()` resets the gate, so Cole's own voice can never trigger him.

## Tuning (pc/config/system.yaml -> wakeword)
| Setting | Raise it if... | Lower it if... |
|---|---|---|
| `threshold` (0.5) | it triggers on other words / TV | it misses you |
| `min_command_after_wake_seconds` (0.6) | "Hey Cole" alone is wrongly treated as a command | short commands ("on") are treated as wake-only |
| `cooldown_seconds` (2.0) | it double-triggers | |
| `listen_window_seconds` (8) | you pause long before the command | |

`python -m app.wakeword test` prints the live score and the best score seen, which is the quickest way to pick a threshold.
Your webcam microphone is far from your mouth, so expect lower scores than a headset: test at your normal sitting distance.

## Security note
The wake word is a convenience, **not** security. Speaker verification (Part 6) is what decides whether a command is
accepted.

Re-running the patch overwrites `pc/app/wakeword/*`, `pc/app/audio/segmenter.py`, `pc/app/audio/pipeline.py` and
`pc/tests/test_wakeword.py` (Part 5 extends the two audio files with frame numbering and hooks; Part 4's tests still pass).
