# Part 16 - one-word wake spellings, slow-path diagnostic

From a real session: the wake model wrote "HECOL", "Hekohl." and "FECOL" for "Hey Cole". These are one word, so the
greeting + name rule did not see them. Now a greeting (hey, he, fe, ha, hay) glued to a name wakes Cole. Plain
"cold", "very cold" and "Here, go" still do not.

Slow path: when the small model's command text is not a clear action, the big model runs (about 3 s). listen now prints
`fast model heard "..."` on that line so we can see why. Paste it and the missing word can be added.

Spoken replies took 2.3 s each: that is the PowerShell fallback. Run `pip install pywin32` and they drop to about 1 s.
