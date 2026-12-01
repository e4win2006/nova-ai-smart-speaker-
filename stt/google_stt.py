"""
stt/google_stt.py
=================
Speech-to-text using Google Cloud Speech-to-Text API.
Requires a Google Cloud project with the Speech API enabled and a
service account JSON key file.

Setup:
  1. Create a Google Cloud project.
  2. Enable the Cloud Speech-to-Text API.
  3. Create a service account and download the JSON key.
  4. Set GOOGLE_APPLICATION_CREDENTIALS=/path/to/key.json in .env

Install: pip install google-cloud-speech
"""

import io
from typing import Optional

from stt.base import BaseSTT
from config.settings import settings
from utils.logger import get_logger
from utils.retry import with_retry

log = get_logger(__name__)

try:
    from google.cloud import speech  # type: ignore
    _GOOGLE_STT_AVAILABLE = True
except (ImportError, Exception):
    speech = None  # type: ignore
    _GOOGLE_STT_AVAILABLE = False
    log.warning("google-cloud-speech not installed. Run: pip install google-cloud-speech")


class GoogleSTT(BaseSTT):
    """Google Cloud Speech-to-Text provider."""

    def __init__(self):
        if not _GOOGLE_STT_AVAILABLE:
            raise RuntimeError("google-cloud-speech is not installed.")

        import os
        creds_path = settings.stt.google_credentials_path
        if creds_path:
            os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = creds_path

        assert speech is not None, "google-cloud-speech not installed"
        self._client = speech.SpeechClient()
        self._language_code = settings.stt.google_language_code
        log.info("Google STT initialized (language=%s)", self._language_code)

    @with_retry(max_attempts=3, delay_sec=2.0, exceptions=(Exception,))
    def transcribe(self, audio_bytes: bytes) -> Optional[str]:
        """Send WAV audio to Google Cloud and return transcription."""
        if not audio_bytes:
            return None

        assert speech is not None, "google-cloud-speech not installed"
        config = speech.RecognitionConfig(
            encoding=speech.RecognitionConfig.AudioEncoding.LINEAR16,
            sample_rate_hertz=settings.audio.sample_rate,
            language_code=self._language_code,
            enable_automatic_punctuation=True,
            model="latest_short",  # optimized for short voice commands
        )
        audio = speech.RecognitionAudio(content=audio_bytes)

        try:
            response = self._client.recognize(config=config, audio=audio)
            results = response.results
            if not results:
                return None

            transcript = results[0].alternatives[0].transcript.strip()
            confidence = results[0].alternatives[0].confidence
            log.info("Google STT: '%s' (confidence=%.2f)", transcript, confidence)
            return transcript or None

        except Exception as exc:
            log.error("Google STT error: %s", exc)
            raise
