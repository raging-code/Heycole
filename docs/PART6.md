# Part 6 - Speaker verification

Applied by `patch_06_pc_speaker_verification.mjs`. PC only. Needs Parts 4 and 5.

## Install and try (PowerShell, from the repo root)
```powershell
node .\patch_06_pc_speaker_verification.mjs
cd pc
pip install speechbrain          # PyTorch is already installed from Part 4
pytest -q
python -m app.verification download     # one-time model download (needs internet)
python -m app.verification status
python -m app.verification enroll       # read 5 sentences aloud
python -m app.verification test         # speak; see score + band for each utterance
```
If `pytest` or `download` complains about `torchaudio`, tell me the exact error: SpeechBrain and PyTorch
versions have to match, and I could only check SpeechBrain's API from its source, not run it.

## What it does
`SpeakerVerifier` compares each command's voice with your stored voiceprint (cosine similarity of ECAPA-TDNN
embeddings, 1.0 = identical) and puts it in one of the plan's bands:

| Band | When | Effect |
|---|---|---|
| `ACCEPTED` | score >= `acceptance_threshold` | owner recognised, failure counter resets |
| `FAILED` | clear audio, score below threshold | counts as 1 failed attempt |
| `VERY_LOW` | audio too short / quiet / distorted | "try again", does **not** count |
| `NOT_ENROLLED` | no voiceprint yet | setup required, not a failure |

`AttemptTracker` counts consecutive `FAILED` results and reports `locked` after
`consecutive_failures_to_lock` (3). `ACCEPTED` resets it and unlocks. The LOCKED state itself, the admin password
and the recovery code arrive with Part 7 and later parts.

### One deliberate change from the placeholder config
`very_low_confidence_max: 0.35` in `system.yaml` described a *score* band. That would mean a stranger with a clear
voice (low score) lands in "very low", gets a retry, and never counts towards the lockout - so the lockout could
never trigger on an impostor. The plan defines the band as audio that is "too degraded/short for reliable scoring",
so Part 6 decides it from audio quality (`min_audio_seconds`, `min_rms`, `max_clipping_fraction`). The old keys are
still accepted but unused.

## Enrollment
`enroll` asks for 5 sentences, rejects bad takes (too short/quiet/distorted), then shows how consistent your own
samples are (each scored against the others). Only the embeddings are stored in `pc\data\voice_auth.db`, never the
recordings. Re-enrolling replaces the old voiceprint in a single transaction and touches no other database.
`pc\data\*.db` is already in `.gitignore`: do not remove that, a voiceprint is biometric data.

### If enrollment keeps rejecting you
The tool prints what it heard (`heard 0.7 s, level 0.003`), so you can see why a take was refused.
- **"barely hear that" / low level (under about 0.01):** the microphone input is too quiet. Raise it in Windows
  Settings > System > Sound > your mic > Properties > Levels (and turn on any "boost"). This also matters for speech
  recognition later.
- **"too short":** say each sentence in one go. Enrollment waits 1.3 s of silence before cutting a take, so a short
  pause after "Hey Cole," is fine.
- **"didn't match the others":** enrollment drops that sample and asks for a replacement (up to 3 times). It will not
  save a voiceprint whose samples disagree (any sample scoring under 0.50 against the rest); `--force` overrides that.

## Tuning the threshold (important)
The `0.70` default is a placeholder. ECAPA scores for the same speaker commonly sit anywhere from about 0.4 to 0.8
and depend on your microphone and distance, so with a webcam mic 0.70 may reject you. Procedure:
1. `enroll`: it prints a suggested threshold based on your own samples.
2. `test`: say several normal commands. Note the lowest score you get.
3. Ask someone else to speak in `test`. Their scores should be clearly below yours.
4. Set `verification.acceptance_threshold` between the two groups, closer to the stranger's highest score
   than your lowest (a false accept is worse than a retry).

## Settings (pc/config/system.yaml -> verification)
| Setting | Meaning |
|---|---|
| `acceptance_threshold` | score needed to be recognised |
| `consecutive_failures_to_lock` | failed attempts before LOCKED |
| `min_audio_seconds` (1.0) | shorter audio is "very low" (retry) |
| `min_rms` (0.005) | quieter speech is "very low" |
| `max_clipping_fraction` (0.02) | more clipping than this is "very low" |
| `enrollment_samples` (5), `enrollment_min_seconds` (1.5) | enrollment size / minimum take length |
| `model_source`, `model_dir`, `device` | where the model comes from / lives / `cpu` |

## Using it from code
```python
cfg = load_verification_config()
store = VoiceAuthStore(cfg.resolve(cfg.voice_auth_db))
verifier = SpeakerVerifier(cfg, EcapaEmbedder(cfg), store.load())
tracker = AttemptTracker(cfg.consecutive_failures_to_lock)
result = verifier.verify_utterance(cmd.utterance)    # cmd from WakeGate.get_command()
locked = tracker.record(result)
```
The model loads from local files only; a missing model raises `SpeakerModelMissing` instead of downloading.

## Limits (be honest about them)
Voice verification can be fooled by a good recording of you or a voice clone. Treat it as one layer; the plan's
allowlist and the Pi's own validation still apply to every command.
