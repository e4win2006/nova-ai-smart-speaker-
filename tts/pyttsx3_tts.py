"""
tts/pyttsx3_tts.py
==================
Offline TTS using pyttsx3 (uses espeak-ng on Linux/Raspberry Pi).
No internet required. Lower audio quality than cloud TTS but instant.

Install: pip install pyttsx3
On Raspberry Pi also run: sudo apt install espeak-ng
"""

import io
import wave
import tempfile
import os
from typing import Optional

from tts.base import BaseTTS
from config.settings import settings
from utils.logger import get_logger

log = get_logger(__name__)

try:
    import pyttsx3  # type: ignore
    _PYTTSX3_AVAILABLE = True
except ImportError:
    pyttsx3 = None  # type: ignore
    _PYTTSX3_AVAILABLE = False
    log.warning("pyttsx3 not installed. Run: pip install pyttsx3")


class Pyttsx3TTS(BaseTTS):
    """
    Local TTS using pyttsx3 + espeak-ng.
    Note: pyttsx3 cannot easily return raw bytes — it saves to a WAV file.
    We write to a temp file then read it back.
    """

    def __init__(self):
        if not _PYTTSX3_AVAILABLE:
            raise RuntimeError("pyttsx3 is not installed.")
        cfg = settings.tts.pyttsx3
        assert pyttsx3 is not None, "pyttsx3 is not installed"
        self._engine = pyttsx3.init()
        self._engine.setProperty("rate", cfg.rate)
        self._engine.setProperty("volume", cfg.volume)
        if cfg.voice_id:
            self._engine.setProperty("voice", cfg.voice_id)
        log.info("pyttsx3 TTS initialized (rate=%d)", cfg.rate)

    @property
    def audio_format(self) -> str:
        return "wav"

    def synthesize(self, text: str) -> bytes:
        """Convert text to WAV bytes using pyttsx3."""
        if not text:
            return b""
        log.debug("pyttsx3 synthesizing: '%s'", text[:60])
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp_path = tmp.name
        try:
            self._engine.save_to_file(text, tmp_path)
            self._engine.runAndWait()
            with open(tmp_path, "rb") as f:
                return f.read()
        finally:
            try:
                os.unlink(tmp_path)
            except Exception:
                pass
