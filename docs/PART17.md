# Part 17 - reply speed and a hint for the fast model

From a real session: the fast model heard "Turn on the radio at 8D" for "Turn on the red LED", so the full model had to run
(3.3 s instead of 0.5 s). The fast model now gets `asr.fast_command_prompt` ("LED, red LED, green LED, yellow LED, all LEDs.")
as a vocabulary hint. It has no verbs on purpose: Whisper can echo a prompt on noise, and an echoed command would be an
action. The wake listener keeps no prompt, as before. Costs one more small model in memory and about 1 s at start-up.
Switch it off with `fast_command_prompt: ""`.

Spoken replies took 2.0 s (the microphone is off while Cole speaks): `tts.rate` 0 -> 3 and `audio.unmute_tail_ms` 250 -> 150.
If Cole hears his own reply, put `unmute_tail_ms` back to 250.

More wake spellings: "Heikol", "Hicole", "Haicol" (a greeting glued to the name). "Nicole" is NOT accepted: it is a real name.
