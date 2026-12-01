# Part 13b - Tagalog / Taglish commands

Applied by `patch_13b_pc_tagalog.mjs`.

## Why
The speech model was `small.en`, which only knows English, and the interpreter only knew English words.
"Pailawin mo nga yung red LED" came out as garbled English text, and the interpreter could not read it anyway.

## What changed
**1. The interpreter understands Tagalog and Taglish.** `pc/app/interpreter/tagalog.py` rewrites Tagalog command
words as the English words the rules already know, before parsing. It is plain word replacement, so every action
still goes through the allowlist and nothing new can be switched.

| You say | Read as |
|---|---|
| pailawin, ilawan, sindihan, buksan | turn on |
| patayin, isara | turn off |
| pakurapin, pakislap, pakisap | blink |
| itigil, tumigil, ihinto | stop |
| patunugin, tumunog | beep (buzzer) |
| ilaw / lahat ng ilaw | light / all lights |
| pula, berde, dilaw (also pulang, berdeng, "dilaw na") | red, green, yellow LED |
| at, saka, tsaka / tapos | and / then |
| bukas ba ang pulang ilaw? / ano ang nakabukas? | a status question (nothing is switched) |

Filler words (paki, po, nga, mo, yung, ang, ng, mga, naman, lang, na ...) are ignored. Mixed sentences already
worked as long as Whisper wrote the English verb ("i-on mo yung red LED"). Colour words are matched against
`interpreter.led_names`, so changing those names still works.

**2. Optional: a speech model that can hear Tagalog.** With `--multilingual` the patch sets, in `asr:`
`model_size: small`, `language: null` (auto-detect) and a Tagalog-flavoured `initial_prompt`. Download it first-time:

```powershell
node .\patch_13b_pc_tagalog.mjs --multilingual
cd pc
python -m app.asr download        # about 0.5 GB, one time
python -m app.interpreter listen --dry-run
```
To go back to English-only: `model_size: small.en` and `language: en`.

## Limits (read this)
- Not tested with your voice. The tests use typed sentences. Whisper `small` knows Tagalog less well than English;
  it may still mis-hear short commands. Try `beam_size: 5`, then `model_size: medium` (and download it).
- Auto-detect can pick the wrong language on very short clips. If it writes Indonesian or Malay-looking text,
  set `language: tl`; if your English then gets worse, go back to `null`.
- Words not in the table above are ignored or make Cole ask / say sorry. They never trigger an action.
  Paste the `HEARD "..."` line of anything that fails and the word list can be extended.
- `buksan ang pinto` ("open the door") reads as "turn on" and then asks "Which light?". It does nothing.
- Replies are still spoken in English.
- Learned commands (Part 8) are matched on the same rewritten text, so a taught Tagalog phrase and the same phrase
  heard later still match each other.
- Wake phrase: "Hey Cole" is unchanged. With a multilingual model Whisper may spell it differently; use
  `wakeword.phrase_debug: true` as described in docs/PART13A.md.
