"""Wake-word detection and gating (Part 5).

    from app.wakeword import WakeWordDetector, WakeGate, load_wakeword_config

    pipe = AudioPipeline(load_audio_config())
    gate = WakeGate(pipe, WakeWordDetector.from_config(load_wakeword_config()), cfg)
    pipe.start()
    cmd = gate.get_command(timeout=30)     # CommandUtterance after "Hey Cole ..."

Test from PowerShell (inside pc\\):
    python -m app.wakeword download
    python -m app.wakeword status
    python -m app.wakeword test
    python -m app.wakeword gate-test
"""
from .config import WakeWordConfig, WakeModelMissing, load_wakeword_config
from .detector import WakeEvent, WakeWordDetector
from .gate import CommandUtterance, WakeGate

__all__ = [
    "CommandUtterance", "WakeEvent", "WakeGate", "WakeModelMissing",
    "WakeWordConfig", "WakeWordDetector", "load_wakeword_config",
]
