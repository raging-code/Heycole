"""Voice jobs (Part 11G): enrol / re-enrol the owner voice and the recognition test, run in the background.

    from app.voice_jobs import VoiceJobManager, JobBusy, JobRefused

Touches voice_auth.db only (through the existing VoiceAuthStore). Never stores or returns audio.
"""
from .manager import JobBusy, JobRefused, VoiceJobManager

__all__ = ["JobBusy", "JobRefused", "VoiceJobManager"]
