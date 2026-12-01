# Part 14d - three more mishearings of "Cole"

The fast base wake model sometimes writes "Hey, goal." / "Hey, Gold." / "Hey, Cold." for "Hey Cole", so you had to repeat yourself.
Added to `asr.wake_phrase_names`: goal, gold, cold. Not added: "go, will" and "very cold" (no "Hey", too far from the name).
Anyone who is not you is still stopped by the speaker check. Rare cost: a sentence that starts with "Hey cold" or "Gold," now wakes Cole.

If it wakes too often by accident, delete those three names from `pc/config/system.yaml`.
If it still misses, try `wake_model_size: small` (slower, about 2.8 s) or `wake_initial_prompt` (see docs/PART14.md).
