"""PC audio pipeline (Part 4): microphone -> VAD -> utterance segmenter, plus speaker output.

    from app.audio import AudioPipeline, load_audio_config

Test from PowerShell (inside pc\\, venv active):
    python -m app.audio devices
    python -m app.audio mic-test
    python -m app.audio speaker-test
    python -m app.audio listen
    python -m app.audio loopback
"""
from .config import AudioConfig, load_audio_config
from .pipeline import AudioPipeline
from .segmenter import Utterance, UtteranceSegmenter
from .vad import EnergyVad, make_vad

__all__ = [
    "AudioConfig", "AudioPipeline", "EnergyVad", "Utterance",
    "UtteranceSegmenter", "load_audio_config", "make_vad",
]
