"""
tts/gtts.py
===========
Text-to-speech using Google Translate TTS (gTTS).
Free, no API key needed — requires internet access.

Install: pip install gtts
"""

import io
from typing import Optional

from tts.base import BaseTTS
from config.settings import settings
from utils.logger import get_logger
from utils.retry import with_retry

log = get_logger(__name__)

try:
    from gtts import gTTS  # type: ignore
    _GTTS_AVAILABLE = True
except ImportError:
    gTTS = None  # type: ignore
    _GTTS_AVAILABLE = False
    log.warning("gTTS not installed. Run: pip install gtts")


class GoogleTTS(BaseTTS):
    """Google Translate TTS — free, no API key, needs internet."""

    def __init__(self):
        if not _GTTS_AVAILABLE:
            raise RuntimeError("gTTS is not installed. Run: pip install gtts")
        cfg = settings.tts.gtts
        self._lang = cfg.language
        self._slow = cfg.slow
        self._tld = cfg.tld
        log.info("gTTS initialized (lang=%s, tld=%s)", self._lang, self._tld)

    @property
    def audio_format(self) -> str:
        return "mp3"

    @with_retry(max_attempts=3, delay_sec=2.0, exceptions=(Exception,))
    def synthesize(self, text: str) -> bytes:
        """Convert text to MP3 bytes using Google Translate TTS."""
        if not text:
            return b""
        log.debug("gTTS synthesizing: '%s'", text[:60])
        assert gTTS is not None, "gTTS is not installed"
        tts = gTTS(text=text, lang=self._lang, slow=self._slow, tld=self._tld)
        buf = io.BytesIO()
        tts.write_to_fp(buf)
        return buf.getvalue()
