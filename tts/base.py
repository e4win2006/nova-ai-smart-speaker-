"""tts/base.py — Abstract TTS base class."""

from abc import ABC, abstractmethod


class BaseTTS(ABC):
    """Base interface for Text-to-Speech providers."""

    @abstractmethod
    def synthesize(self, text: str) -> bytes:
        """
        Convert text to audio bytes.

        Args:
            text: The text to speak aloud.

        Returns:
            Audio data as bytes (MP3 or WAV).
        """
        ...

    @property
    def audio_format(self) -> str:
        """Return the audio format: 'mp3' or 'wav'."""
        return "mp3"
