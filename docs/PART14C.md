# Part 14c - more spellings of "Cole"

The base wake model wrote "Hey, Coll." for "Hey Cole", which was not in `asr.wake_phrase_names`, so Cole did not wake.
Added: coll, kol, kole, cohl. Deliberately NOT added: "call" and "cool" ("okay, call me later" and "hey cool" are
ordinary sentences). Anyone who is not you is still stopped by the speaker check.

If another spelling shows up in a `(heard ...)` line, add it to `wake_phrase_names` in `pc/config/system.yaml`.
