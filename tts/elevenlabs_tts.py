"""
tts/elevenlabs_tts.py
=====================
High-quality neural TTS using ElevenLabs.
Get an API key at https://elevenlabs.io (free tier: 10,000 chars/month).

Install: pip install elevenlabs
"""

from typing import Optional

from tts.base import BaseTTS
from config.settings import settings
from utils.logger import get_logger
from utils.retry import with_retry

log = get_logger(__name__)

try:
    from elevenlabs.client import ElevenLabs  # type: ignore
    from elevenlabs import VoiceSettings  # type: ignore
    _ELEVENLABS_AVAILABLE = True
except ImportError:
    ElevenLabs = None  # type: ignore
    VoiceSettings = None  # type: ignore
    _ELEVENLABS_AVAILABLE = False
    log.warning("elevenlabs not installed. Run: pip install elevenlabs")


class ElevenLabsTTS(BaseTTS):
    """ElevenLabs neural TTS — highest quality voice output."""

    def __init__(self):
        if not _ELEVENLABS_AVAILABLE:
            raise RuntimeError("elevenlabs is not installed.")
        cfg = settings.tts.elevenlabs
        if not cfg.api_key:
            raise RuntimeError("ELEVENLABS_API_KEY is not set in .env")
        if not cfg.voice_id:
            raise RuntimeError("ELEVENLABS_VOICE_ID is not set in .env")

        assert ElevenLabs is not None and VoiceSettings is not None, "elevenlabs is not installed"
        self._client = ElevenLabs(api_key=cfg.api_key)
        self._voice_id = cfg.voice_id
        self._model_id = cfg.model_id
        self._voice_settings = VoiceSettings(
            stability=cfg.stability,
            similarity_boost=cfg.similarity_boost,
        )
        log.info("ElevenLabs TTS initialized (voice_id=%s)", self._voice_id)

    @property
    def audio_format(self) -> str:
        return "mp3"

    @with_retry(max_attempts=3, delay_sec=2.0, exceptions=(Exception,))
    def synthesize(self, text: str) -> bytes:
        """Convert text to MP3 bytes using ElevenLabs."""
        if not text:
            return b""
        log.debug("ElevenLabs synthesizing: '%s'", text[:60])
        audio_generator = self._client.generate(
            text=text,
            voice=self._voice_id,
            model=self._model_id,
            voice_settings=self._voice_settings,
        )
        return b"".join(audio_generator)
