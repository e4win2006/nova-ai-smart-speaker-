"""
tts/edge_tts_provider.py
========================
Text-to-speech using Microsoft Edge TTS (edge-tts).

Completely FREE — no API key needed.
Uses Microsoft's Azure Neural voices via Edge browser's speech engine.

Best Alexa-like female voices:
  - en-US-AriaNeural       (default — warm, clear, Alexa-like)
  - en-US-JennyNeural      (friendly, professional)
  - en-US-MichelleNeural   (natural, conversational)
  - en-GB-LibbyNeural      (British female)
  - en-AU-NatashaNeural    (Australian female)

Install: pip install edge-tts
"""

import io
import asyncio
import tempfile
import os
from typing import Optional

from tts.base import BaseTTS
from config.settings import settings
from utils.logger import get_logger

log = get_logger(__name__)

try:
    import edge_tts  # type: ignore
    _EDGE_TTS_AVAILABLE = True
except ImportError:
    edge_tts = None  # type: ignore
    _EDGE_TTS_AVAILABLE = False
    log.warning("edge-tts not installed. Run: pip install edge-tts")


# Voice characteristics tuned to match Alexa's tone
_ALEXA_VOICE = "en-US-AriaNeural"
_ALEXA_RATE  = "-4%"    # Slightly slower = warmer, more deliberate (Alexa speaks ~130 WPM)
_ALEXA_PITCH = "-2Hz"   # Very slight pitch-down = richer, less robotic
_ALEXA_VOLUME = "+8%"   # Slightly louder for speaker clarity


class EdgeTTS(BaseTTS):
    """
    Microsoft Edge Neural TTS — Alexa-like female voice.
    Free, high-quality neural synthesis, no API key needed.
    """

    def __init__(self):
        if not _EDGE_TTS_AVAILABLE:
            raise RuntimeError(
                "edge-tts is not installed. Run: pip install edge-tts"
            )
        # Allow overrides from environment/config, fall back to Alexa defaults
        self._voice  = getattr(getattr(settings.tts, "edge", None), "voice",  _ALEXA_VOICE)
        self._rate   = getattr(getattr(settings.tts, "edge", None), "rate",   _ALEXA_RATE)
        self._pitch  = getattr(getattr(settings.tts, "edge", None), "pitch",  _ALEXA_PITCH)
        self._volume = getattr(getattr(settings.tts, "edge", None), "volume", _ALEXA_VOLUME)
        log.info(
            "Edge TTS initialized (voice=%s, rate=%s, pitch=%s)",
            self._voice, self._rate, self._pitch,
        )

    @property
    def audio_format(self) -> str:
        return "mp3"

    def synthesize(self, text: str) -> bytes:
        """Convert text to MP3 bytes using Microsoft Edge Neural TTS."""
        if not text:
            return b""
        clean = text.strip()
        log.debug("Edge TTS synthesizing: '%s'", clean[:80])
        try:
            return asyncio.run(self._async_synthesize(clean))
        except RuntimeError:
            # Already inside an event loop (e.g. Jupyter) — use new loop
            loop = asyncio.new_event_loop()
            try:
                return loop.run_until_complete(self._async_synthesize(clean))
            finally:
                loop.close()

    async def _async_synthesize(self, text: str) -> bytes:
        """Async synthesis to a temp MP3 file, then read back as bytes."""
        assert edge_tts is not None, "edge_tts is not installed"
        communicate = edge_tts.Communicate(
            text=text,
            voice=self._voice,
            rate=self._rate,
            pitch=self._pitch,
            volume=self._volume,
        )
        buf = io.BytesIO()
        async for chunk in communicate.stream():
            if isinstance(chunk, dict) and chunk.get("type") == "audio" and "data" in chunk:
                buf.write(chunk["data"])
        audio_bytes = buf.getvalue()
        if not audio_bytes:
            log.warning("Edge TTS returned empty audio for text: '%s'", text[:60])
        return audio_bytes
