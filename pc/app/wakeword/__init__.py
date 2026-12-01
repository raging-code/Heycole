"""Wake-word detection and gating (Parts 5 and 13a).

    from app.wakeword import WakeWordDetector, WakeGate, load_wakeword_config

    pipe = AudioPipeline(load_audio_config())
    gate = WakeGate(pipe, WakeWordDetector.from_config(load_wakeword_config()), cfg)
    pipe.start()
    cmd = gate.get_command(timeout=30)     # CommandUtterance after "Hey Cole ..."

Without a trained hey_cole.onnx, PhraseGate (Part 13a) recognises "Hey Cole" from the transcript instead.
`effective_mode(cfg)` says which of the two to use ("model" or "phrase").

Test from PowerShell (inside pc\\):
    python -m app.wakeword download
    python -m app.wakeword status
    python -m app.wakeword test
    python -m app.wakeword gate-test
"""
from .config import WakeWordConfig, WakeModelMissing, effective_mode, load_wakeword_config, phrase_description
from .detector import WakeEvent, WakeWordDetector
from .gate import CommandUtterance, WakeGate
from .phrase_gate import PhraseGate, match_wake_phrase

__all__ = [
    "CommandUtterance", "PhraseGate", "WakeEvent", "WakeGate", "WakeModelMissing",
    "WakeWordConfig", "WakeWordDetector", "effective_mode", "load_wakeword_config",
    "match_wake_phrase", "phrase_description",
]
