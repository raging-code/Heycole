# Part 13e - Tagalog repairs, a listen window that no longer expires mid-sentence, fewer transcriptions

Applied by `patch_13e_pc_responsive_tagalog.mjs`.

What your `listen` log showed: Whisper did hear Tagalog ("Pailawin mo ang red LED." came out right), but commands were
lost and everything felt slow. Three causes, three fixes.

1. **The "Hey Cole" window closed while you were still talking.** After "Hey Cole" the gate waits `listen_window_seconds`
   (8 s) for the command. Transcribing "Hey Cole" took a few seconds, you waited for the `[wake]` line, and the window
   closed *by the clock* while you were halfway through the command. The command then arrived late and was ignored
   (that is the `(heard 1.8 s) "Pailawin mo ang red LED."` lines with no result). Now the window is judged by when your
   command STARTED, and is never closed while you are speaking or a finished utterance is waiting.
2. **Every command was transcribed twice.** The phrase gate transcribes to find "Hey Cole", then the voice chain
   transcribed the same audio again. Now the gate's text is reused for a one-breath sentence, and when "Hey Cole" and the
   command are joined (13c) only the command part is transcribed. A joined "Hey Cole" + Tagalog clip also pushed Whisper
   towards English, which is a likely source of "panderin" for "pailawin". The speaker check still gets the whole audio.
3. **Misspelled Tagalog verbs.** A word of 6+ letters that is at least 0.8 similar to a known verb and starts with the same
   letter is read as that verb ("panderin" -> paandarin -> turn on; "pailawen", "patayen", "bukasan"). English words are
   untouched. It only ever produces "turn on / turn off / blink / stop", so the allowlist still decides what happens.

Also: `end_silence_ms` 1200 -> 900 (the join makes long gaps unnecessary), and `phrase_debug` now prints how long each
transcription took: `(heard 1.0 s, transcribed in 2.3 s) "Hey Cole."`.

**Reading the new number.** If "transcribed in" is above about 1.5 s for a 1-2 s clip, the speech model is the slow part:
set `asr.cpu_threads` to your number of physical CPU cores, or go back to `small.en` for English-only use (much faster).
`beam_size` stays at 1 (fastest).

Not fixed: a word Whisper hears as something far from the real one ("Payla yellow") cannot be repaired. Paste the
`(heard ...)` line and add it to the word list, or try `language: tl`.
