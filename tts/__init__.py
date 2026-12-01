"""tts/__init__.py — Factory to get the configured TTS provider."""

from config.settings import settings
from utils.logger import get_logger

log = get_logger(__name__)


def get_tts():
    """Return the configured TTS provider instance."""
    provider = settings.tts.provider.lower()
    log.info("Initialising TTS provider: %s", provider)

    if provider == "gtts":
        from tts.gtts import GoogleTTS
        return GoogleTTS()
    elif provider == "pyttsx3":
        from tts.pyttsx3_tts import Pyttsx3TTS
        return Pyttsx3TTS()
    elif provider == "elevenlabs":
        from tts.elevenlabs_tts import ElevenLabsTTS
        return ElevenLabsTTS()
    elif provider == "edge":
        from tts.edge_tts_provider import EdgeTTS
        return EdgeTTS()
    else:
        raise ValueError(
            f"Unknown TTS provider: '{provider}'. Choose gtts, pyttsx3, elevenlabs, or edge."
        )
