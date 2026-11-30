"""Speech-to-text (Part 9a): faster-whisper + hallucination guards + voice-input chain.

    from app.asr import Transcriber, load_asr_config, VoiceInput, Outcome

    cfg = load_asr_config()
    t = Transcriber(cfg)
    t.warmup()
    print(t.transcribe(utt.audio, utt.sample_rate).text)

Test from PowerShell (inside pc\\):
    pip install faster-whisper
    python -m app.asr download
    python -m app.asr status
    python -m app.asr file data\\audio_debug\\cmd_184829.wav
    python -m app.asr listen
"""
from .chain import CommandOutcome, Outcome, VoiceInput
from .config import ASRConfig, ASRConfigError, load_asr_config
from .transcriber import ASRModelMissing, RawSegment, Transcript, Transcriber
from .wake_phrase import strip_wake_phrase

__all__ = [
    "ASRConfig", "ASRConfigError", "ASRModelMissing", "CommandOutcome", "Outcome", "RawSegment",
    "Transcript", "Transcriber", "VoiceInput", "load_asr_config", "strip_wake_phrase",
]
