# Part 9a - Speech-to-text

Applied by `patch_09_pc_asr.mjs`. PC only. Needs Parts 4, 5 and 6. (Part 7 is skipped for the school-lab version
and Part 8, the command database, is postponed.)

## Install and try (PowerShell, from the repo root)
```powershell
node .\patch_09_pc_asr.mjs
cd pc
pip install faster-whisper
pytest -q
python -m app.asr download        # one-time, about 500 MB for small.en, needs internet
python -m app.asr status
python -m app.asr file data\audio_debug\cmd_184829.wav     # any WAV saved by 'wakeword gate-test'
python -m app.asr listen          # say: "hey jarvis, turn on the red light"
```
Do not run `pip install -r requirements.txt` yet: it also lists `llama-cpp-python` (needed in the next part),
which needs a C++ compiler on Windows. Install packages one at a time as each part asks.

## What it does
`python -m app.asr listen` runs the whole chain built so far:

wake word -> **speaker check** (Part 6) -> **transcription** -> wake phrase removed -> command text.

Rules built into it:
- Speech is transcribed **only after your voice is accepted**. A stranger's words are never turned into text.
- If the audio is too short or quiet you get a retry message, and it does not count as a failed attempt.
- Three failed voice checks in a row report LOCKED. Your own voice, accepted, unlocks it again.
- Whisper sometimes invents text (like "Thank you.") on noise. Segments it flags as non-speech, and repetitive
  output, are dropped; you get "didn't catch that" instead of a made-up command.
- "Hey Cole, turn on the light" becomes `turn on the light`. Whisper may spell the name "Coal" or "Kohl", so the
  accepted spellings are in `asr.wake_phrase_names` (the placeholder "jarvis" is included for now).
- `--no-verify` skips the voice check, which is useful to test speech recognition on its own.

## Model choice
The plan named Qwen3-ASR with whisper.cpp as the fallback. This part uses **faster-whisper** instead because it
installs with one `pip` command on Windows and runs on the CPU. The model is `small.en` (English only). To use
another language set `asr.model_size: small` and `asr.language: null`. Faster/less accurate: `base.en`. More
accurate/slower: `medium.en`.

`asr.initial_prompt` gives Whisper a hint about your vocabulary (LED, buzzer, siren). If it keeps mishearing a
word, add it there.

## Speed
On a CPU, `small.en` usually needs about 1-3 seconds for a short command (not measured on your PC yet:
`listen` prints the real time per command). If that feels slow, try `model_size: base.en`.

## Settings (pc/config/system.yaml -> asr)
| Setting | Meaning |
|---|---|
| `model_size`, `language` | which Whisper model, and the language |
| `device` (cpu), `compute_type` (int8) | how it runs |
| `beam_size` (1) | 1 = fastest, 5 = slightly more accurate |
| `no_speech_threshold`, `logprob_threshold`, `compression_ratio_threshold` | hallucination guards |
| `wake_phrase_names` | spellings of the wake word to strip from the start of a command |

## From code
```python
vi = VoiceInput(verifier, AttemptTracker(3), Transcriber(load_asr_config()), cfg.wake_phrase_names)
outcome = vi.process(gate.get_command())          # Outcome.COMMAND, RETRY, REJECTED, LOCKED, ...
outcome.text                                      # "turn on the red light"
outcome.hint                                      # a short sentence the voice layer can speak
```
The next part (the language model) turns `outcome.text` into a validated hardware action.
