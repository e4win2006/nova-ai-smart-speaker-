"""
stt/groq_stt.py
===============
Speech-to-text using Groq's hosted Whisper API.
Uses the same GROQ_API_KEY as the AI provider — no extra credentials.
Whisper-large-v3-turbo: ~200ms latency, very accurate.

Models available on Groq:
  whisper-large-v3-turbo  — fastest, great accuracy (recommended)
  whisper-large-v3        — highest accuracy, slightly slower

Install: pip install groq
"""

import io
from typing import Optional

from stt.base import BaseSTT
from config.settings import settings
from utils.logger import get_logger
from utils.retry import with_retry

log = get_logger(__name__)

try:
    from groq import Groq  # type: ignore
    _GROQ_AVAILABLE = True
except ImportError:
    Groq = None  # type: ignore
    _GROQ_AVAILABLE = False
    log.warning("groq package not installed. Run: pip install groq")


class GroqSTT(BaseSTT):
    """
    Groq-hosted Whisper STT — ultra-fast cloud transcription.
    Same API key as Groq AI provider (GROQ_API_KEY).
    Great fallback when local Whisper is too slow on older hardware.
    """

    def __init__(self):
        if not _GROQ_AVAILABLE:
            raise RuntimeError("groq package is not installed. Run: pip install groq")

        api_key = settings.ai.groq_api_key
        if not api_key:
            raise RuntimeError("GROQ_API_KEY is not set in .env")

        assert Groq is not None, "groq package not installed"
        self._client = Groq(api_key=api_key)
        self._model = settings.ai.groq.whisper_model
        self._language = settings.stt.whisper.language or None
        # Accent & domain keyword priming prompt for Whisper
        self._accent_prompt = (
            "Hey Nova. Assistant voice commands: play song, pause, resume, stop, next track, skip, volume up, "
            "volume down, lights on, lights off, turn on fan, what time is it. "
            "Multi-accent & multi-lingual terms (English, Indian English, Malayalam, Hindi): "
            "Illuminati, Darshana, Malare, Jimikki Kammal, Kalyani, Armadham, Jaada, Aavesham, Hridayam, Premam, "
            "Charlie, Minnal Murali, Ed Sheeran, Queen, Bohemian Rhapsody."
        )
        log.info("Groq STT initialized (model=%s, accent_primed=True)", self._model)

    @with_retry(max_attempts=3, delay_sec=2.0, exceptions=(Exception,))
    def transcribe(self, audio_bytes: bytes) -> Optional[str]:
        """Send WAV audio to Groq Whisper and return transcription."""
        if not audio_bytes:
            return None

        try:
            # Groq expects a file-like tuple: (filename, bytes, mime_type)
            audio_file = ("audio.wav", io.BytesIO(audio_bytes), "audio/wav")
            kwargs = {}
            if self._language:
                kwargs["language"] = self._language
            transcription = self._client.audio.transcriptions.create(  # type: ignore
                file=audio_file,
                model=self._model,
                prompt=self._accent_prompt,
                temperature=0.0,
                response_format="text",
                **kwargs,
            )
            # Groq returns a plain string when response_format="text"
            result = transcription.strip() if isinstance(transcription, str) else str(transcription).strip()
            if result:
                log.info("Groq STT: '%s'", result)
                return result
            return None

        except Exception as exc:
            log.error("Groq STT error: %s", type(exc).__name__)
            raise
