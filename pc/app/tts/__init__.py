"""Text-to-speech (patch 09d): Windows SAPI voices, no download.

    from app.tts import Speaker
    Speaker().say("Red light on.")

Try it (inside pc\\):   python -m app.tts "Red light on."
"""
from .config import TTSConfig, TTSConfigError, load_tts_config
from .speaker import Speaker

__all__ = ["Speaker", "TTSConfig", "TTSConfigError", "load_tts_config"]
