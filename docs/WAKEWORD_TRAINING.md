# Training the "Hey Cole" wake-word model

openWakeWord has no pre-made "hey cole" model, so you train one. The project provides a Google Colab notebook
that does it with synthetic (text-to-speech) voices. You need a Google account, no coding, and roughly an hour.

Sources: the openWakeWord README (https://github.com/dscripka/openWakeWord#training-new-models).

## Steps
1. Open the automatic training notebook:
   https://colab.research.google.com/drive/1q1oe2zOyZp7UsB3jJiQ1IFn8z5YfjwEb?usp=sharing
2. Switch the Colab runtime to a GPU (Runtime > Change runtime type), then follow the notebook's cells.
3. Set the target phrase to `hey cole` (see "Pronunciation" below), give the model a name such as `hey_cole`,
   and use at least several thousand synthetic examples (the README recommends a minimum of a few thousand).
4. Run all cells and download the resulting **.onnx** file.
   (Windows can only run ONNX models. If the notebook gives you just a `.tflite` file, tell me and we will sort it out.)
5. Save it as `pc\data\wakeword\hey_cole.onnx`, then check:
   ```powershell
   cd pc
   python -m app.wakeword status      # should say: custom model "hey cole"
   python -m app.wakeword test        # say "hey cole" at your normal sitting distance
   ```

## Pronunciation
"Cole" can be misspelled by text-to-speech as "col" or "coal". Try the spelling `hey coal` or `hey kohl` in the notebook's
target phrase if the voices don't sound like the name you say, and check by listening to the generated samples.

## Expect to tune
- The README warns that the Colab-trained model can perform poorly in some real deployments, and recommends testing
  in the real environment (your room, your mic, your distance).
- Short phrases such as "hey cole" are generally easier to trigger by accident than longer ones. If you get false
  triggers, raise `wakeword.threshold` first (0.5 -> 0.6 or 0.7). If you still do, consider a longer phrase like "okay cole".
- The README also describes "custom verifier models" trained on your own voice recordings, which can greatly reduce false
  activations. Part 6 (speaker verification) already restricts who can give commands, so this is optional.
- Record yourself with `python -m app.audio listen` and keep the WAVs: real recordings of you saying the phrase are the best
  test data you can get.
