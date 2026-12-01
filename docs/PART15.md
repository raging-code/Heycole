# Part 15 - faster replies

Where the time went (from a real session): about 0.9 s of silence before Cole decided you had stopped (twice per
"Hey Cole ... command"), 0.5 s to find "Hey Cole", then 2.8 s for the big model to transcribe the command, then
the spoken reply.

What changed
- **Fast path.** After the speaker check, the small model's text (the one that finds "Hey Cole") is used when the
  rules turn it into a clear ACTION, for example "Turn off the red LED". The big model is then skipped (about 2.8 s
  saved). If the text is not a clear action (Tagalog, a misheard word, a question), the big model runs as before, so
  Tagalog works exactly as in Part 13e/13f. For a command said after a separate "Hey Cole" the small model gets the
  first try (0.5 s) and the big model runs only if it fails. The speaker check still runs first: audio from another
  voice is never turned into text. Turn it off with `asr.fast_command_path: false`.
- **Shorter end-of-speech wait.** `audio.segmenter.end_silence_ms` 900 -> 650. If Cole cuts you off in the middle of a
  sentence, raise it again (750, 900).
- **Timing line.** With `phrase_debug: true`, listen prints
  `timing  listen+check+text 0.9 s (fast), act 0.0, speak 1.1 s`. `listen+check+text` is the speaker check plus
  speech-to-text; the word in brackets says which way: fast, full or reused.
- **Slow voice warning.** Without pywin32, spoken replies go through PowerShell, which adds 1-2 s to every reply. listen
  now says so at start. Fix: `pip install pywin32`.

Trade-off: the small model can mishear more often. A wrong word either gives no action (then the big model runs) or a
valid action on the allowlist. If you see wrong lights, set `asr.fast_command_path: false`.

Still slow? Set `asr.cpu_threads` in system.yaml to the number of physical cores of your CPU (0 = library default).
