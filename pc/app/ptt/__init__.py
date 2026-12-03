"""Hold-to-talk (Part 18): hold the button on the dashboard, speak, let go. No "Hey Cole" needed.

    signal = PttSignal()          # two tiny files in pc/data/ptt/ (the dashboard and the voice loop are separate programs)
    signal.set_down(True)         # dashboard side: the button is held (repeated about every 0.4 s as a heartbeat)
    ptt = PushToTalk(signal, 16000, 32)    # voice-loop side: records the microphone while the button is held
    pipe.add_frame_hook(ptt.feed); ptt.start()
    utt = ptt.take()              # an Utterance once the button is let go, else None

See docs/PART18.md.
"""
from .recorder import PushToTalk
from .button import PttSignal

__all__ = ["PttSignal", "PushToTalk"]
