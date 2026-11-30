# Part 9c - Command interpreter (text -> hardware action)

Applied by `patch_09c_pc_interpreter.mjs`. PC only. Needs Parts 3 and 9a/9b.

It turns the text from speech-to-text ("Turn on the red light.") into a validated hardware action
(`led_1` -> `on`). It is **rule based, not a language model**: it needs nothing installed, answers
instantly, and gives the same result every time for the same words. (The plan used a small language
model here. For a fixed list of LEDs and a buzzer, rules are simpler and easier to explain in a lab report.
A language model can be added later behind the same `interpret()` function.)

## Try it (PowerShell, from the repo root)
```powershell
node .\patch_09c_pc_interpreter.mjs
cd pc
pytest -q
python -m app.interpreter "turn on the red light"
python -m app.interpreter shell          # type many sentences
python -m app.interpreter listen         # speak: wake word -> voice check -> text -> action
```
`listen` only **prints** the action it would send. Nothing is sent to the Pi yet; that is the next part.

## Which LED is which colour?
The repo does not say how your LEDs are coloured, so the default is **led_1 = red, led_2 = green,
led_3 = yellow**. If yours differ, change `interpreter.led_names` in `pc/config/system.yaml`:
```yaml
interpreter:
  led_names:
    led_1: [red, read]       # "read" is there because Whisper sometimes writes "red" that way
    led_2: [green]
    led_3: [yellow, amber]
```
One word per name, letters only; a word can belong to only one LED. You can also say "light 1", "light number 2"
or "led 3" whatever the colours are.

## What it understands
| You say | Result |
|---|---|
| turn on / switch off / blink / toggle the red light | `led_1` on / off / blink / toggle |
| red light on, light 2 off | same, other word orders |
| turn on the red and green lights | two actions |
| turn on the red light and turn off the green light | two actions |
| all lights on / off, blink all the lights | `all_leds` all_on / all_off / blink_all |
| beep, beep twice, beep three times | `buzzer` beep / repeated_beep |
| siren, sound the alarm | `buzzer` siren |
| stop, stop beeping, turn off the buzzer or the siren | `buzzer` stop |
| stop blinking the red light | `led_1` off (the Pi has no "stop blink", so off it is) |
| stop everything / turn everything off | `all_leds` all_off and `buzzer` stop |
| what is the status of the hardware | STATUS (the voice loop will read the Pi's state) |

Filler words are ignored: please, could you, hey cole, the...

## It asks instead of guessing
- "turn on the light" -> **"Which light? red, green or yellow?"** (nothing happens)
- "blink", "turn on", "the red light" -> asks what to do
- "beep the red light", "turn on and off the red light" -> asks again
- "toggle all the lights", "blink the buzzer" -> says it can't
- "open the door", "play music", "Thank you." -> UNKNOWN, nothing happens
- more than 4 things in one sentence -> refused (`interpreter.max_actions`)

## Safety
Every action it produces goes through `validate_action()` from Part 3 (the allowlist) before it is returned, and the
Pi checks again on its own. A test feeds it 4000 random word mixes and checks that nothing outside the allowlist
ever comes out.

## From code
```python
from app.interpreter import interpret, Kind
r = interpret(outcome.text)          # outcome comes from the voice chain (Part 9a)
if r.kind is Kind.ACTION:
    for a in r.actions: ...          # HardwareAction(device="led_1", action="on")
r.reply                              # "Red light on."  or a question like "Which light? ..."
```
