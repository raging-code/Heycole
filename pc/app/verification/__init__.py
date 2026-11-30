"""Speaker verification (Part 6): ECAPA-TDNN voiceprint + two-tier confidence bands.

    from app.verification import load_verification_config, SpeakerVerifier, VoiceAuthStore, EcapaEmbedder

    cfg = load_verification_config()
    verifier = SpeakerVerifier(cfg, EcapaEmbedder(cfg), VoiceAuthStore(cfg.resolve(cfg.voice_auth_db)).load())
    result = verifier.verify_utterance(cmd.utterance)      # cmd comes from the WakeGate (Part 5)
    result.band   # ACCEPTED | FAILED | VERY_LOW | NOT_ENROLLED

Test from PowerShell (inside pc\\):
    python -m app.verification download
    python -m app.verification enroll
    python -m app.verification test
"""
from .config import VerificationConfig, VerificationConfigError, load_verification_config
from .embedder import EcapaEmbedder, SpeakerModelMissing
from .enroll import EnrollmentReport, EnrollmentSession
from .quality import QualityReport, assess_quality
from .store import VoiceAuthStore, Voiceprint, VoiceprintError
from .verifier import AttemptTracker, Band, SpeakerVerifier, VerificationResult

__all__ = [
    "AttemptTracker", "Band", "EcapaEmbedder", "EnrollmentReport", "EnrollmentSession",
    "QualityReport", "SpeakerModelMissing", "SpeakerVerifier", "VerificationConfig",
    "VerificationConfigError", "VerificationResult", "VoiceAuthStore", "Voiceprint",
    "VoiceprintError", "assess_quality", "load_verification_config",
]
