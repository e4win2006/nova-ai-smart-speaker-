"""
stt/deepgram_stt.py
===================
Speech-to-text using the Deepgram API — very fast cloud STT.
Get an API key at https://deepgram.com (free tier available).

Install: pip install deepgram-sdk
"""

from typing import Optional

from stt.base import BaseSTT
from config.settings import settings
from utils.logger import get_logger
from utils.retry import with_retry

log = get_logger(__name__)

try:
    from deepgram import DeepgramClient, PrerecordedOptions  # type: ignore
    _DEEPGRAM_AVAILABLE = True
except ImportError:
    DeepgramClient = None  # type: ignore
    PrerecordedOptions = None  # type: ignore
    _DEEPGRAM_AVAILABLE = False
    log.warning("deepgram-sdk not installed. Run: pip install deepgram-sdk")


class DeepgramSTT(BaseSTT):
    """Deepgram cloud Speech-to-Text provider."""

    def __init__(self):
        if not _DEEPGRAM_AVAILABLE:
            raise RuntimeError("deepgram-sdk is not installed.")
        api_key = settings.stt.deepgram_api_key
        if not api_key:
            raise RuntimeError("DEEPGRAM_API_KEY is not set in .env")
        assert DeepgramClient is not None, "deepgram-sdk not installed"
        self._client = DeepgramClient(api_key)
        self._language = settings.stt.deepgram_language
        self._model = settings.stt.deepgram_model
        log.info("Deepgram STT initialized (model=%s, lang=%s)", self._model, self._language)

    @with_retry(max_attempts=3, delay_sec=2.0, exceptions=(Exception,))
    def transcribe(self, audio_bytes: bytes) -> Optional[str]:
        """Send audio to Deepgram and return transcription."""
        if not audio_bytes:
            return None

        assert PrerecordedOptions is not None, "deepgram-sdk not installed"
        options = PrerecordedOptions(
            model=self._model,
            language=self._language,
            smart_format=True,
            punctuate=True,
        )

        try:
            payload = {"buffer": audio_bytes}
            response = self._client.listen.prerecorded.v("1").transcribe_file(payload, options)
            results = response.results
            if not results or not results.channels:
                return None

            transcript = results.channels[0].alternatives[0].transcript.strip()
            confidence = results.channels[0].alternatives[0].confidence
            log.info("Deepgram STT: '%s' (confidence=%.2f)", transcript, confidence)
            return transcript or None

        except Exception as exc:
            log.error("Deepgram STT error: %s", exc)
            raise
