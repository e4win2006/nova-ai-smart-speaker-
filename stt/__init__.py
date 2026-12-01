"""stt/__init__.py — Factory function to instantiate the configured STT provider."""

from config.settings import settings
from utils.logger import get_logger

log = get_logger(__name__)


def get_stt():
    """Return the configured STT provider instance."""
    provider = settings.stt.provider.lower()
    log.info("Initialising STT provider: %s", provider)

    if provider == "whisper":
        try:
            from stt.whisper_stt import WhisperSTT
            return WhisperSTT()
        except Exception as exc:
            if settings.ai.groq_api_key:
                log.info("Local Whisper not available (%s) — falling back to ultra-fast Groq Whisper STT", exc)
                from stt.groq_stt import GroqSTT
                return GroqSTT()
            raise
    elif provider in ("groq", "groq_whisper"):
        from stt.groq_stt import GroqSTT
        return GroqSTT()
    elif provider == "google":
        from stt.google_stt import GoogleSTT
        return GoogleSTT()
    elif provider == "deepgram":
        from stt.deepgram_stt import DeepgramSTT
        return DeepgramSTT()
    else:
        raise ValueError(
            "Unknown STT provider: '%s'. Choose: whisper, groq_whisper, google, deepgram." % provider
        )
