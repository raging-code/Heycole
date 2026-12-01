# Part 14b - the wake model listens for English

With `wake_model_size: base` and auto-detect, one-second "Hey Cole" clips were guessed to be Danish and Arabic
("Hej, kol!", Arabic script), so the phrase was never matched. "Hey Cole" is always English, so the wake model now
uses `asr.wake_language: en`. Commands are unaffected: they are read by `model_size` with `language` (auto-detect), so
Tagalog still works. In a one-breath Tagalog sentence the wake model may spell the Tagalog part oddly; that does not matter
because only the start ("Hey Cole") is checked and the big model reads the command.

Back to auto-detect for the wake model: `wake_language: null`.
