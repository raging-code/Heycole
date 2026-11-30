# Part 4 — PC audio pipeline

Applied by `patch_04_pc_audio.mjs`. Everything here runs on the PC only (no Pi needed).

## Install (PowerShell, from the repo root)
```powershell
node .\patch_04_pc_audio.mjs
cd pc
pip install sounddevice numpy PyYAML pytest pytest-asyncio
pip install silero-vad        # pulls in PyTorch (large download). Skip it to use --vad energy
pytest -q
```

## Try it (still inside `pc\`)
```powershell
python -m app.audio devices          # list mics/speakers with index numbers
python -m app.audio speaker-test     # you should hear a 1 second tone
python -m app.audio mic-test         # live level bar + speech probability; talk and watch SPEAKING
python -m app.audio listen           # prints each utterance, saves WAVs to pc\data\audio_debug
python -m app.audio loopback         # say something, it plays it back
```
Pick a specific device: `python -m app.audio mic-test --input "Yeti"` (name part or index), `--output 3`.
No PyTorch yet? Add `--vad energy` to any command. To make a choice permanent, set
`audio.input_device` / `audio.output_device` in `pc\config\system.yaml`.

If the mic is silent or flat: Windows Settings > Privacy & security > Microphone > allow apps (including desktop apps) to access the microphone.

## What's in `pc/app/audio/`
| File | Role |
|---|---|
| `config.py` | `audio:` section of system.yaml (16 kHz mono, 32 ms frames, thresholds) |
| `devices.py` | list/resolve devices; prefers the default host API so one mic isn't picked via MME + WASAPI |
| `capture.py` | `MicStream`: exact 512-sample frames, bounded queue (drops oldest if the consumer stalls), mute switch |
| `vad.py` | `SileroVad` (neural) and `EnergyVad` (no deps) |
| `segmenter.py` | frames -> `Utterance` (pre-roll, min speech, end silence, max length) |
| `speaker.py` | playback + test tone (Part 10 plays Piper audio here) |
| `pipeline.py` | `AudioPipeline`: `start()`, `get_utterance()`, `await next_utterance()`, `speak()` |

## Design notes
- **Half-duplex:** `pipeline.speak()` mutes the mic during playback plus `unmute_tail_ms`, so Cole never reacts to his own voice.
- **Tuning:** if utterances get cut off mid-sentence raise `segmenter.end_silence_ms`; if background noise triggers it raise `vad.threshold`. Use `listen` and play the saved WAVs to hear what the later stages (wake word, speaker verification, ASR) will receive.
- Wake word (Part 5) will consume the same frames; speaker verification (Part 6) and ASR (Part 9) consume `Utterance.audio`.

Re-running the patch overwrites `pc/app/audio/*` and `pc/tests/test_audio.py`; `system.yaml`, `requirements.txt` and `.gitignore` are only appended to.
