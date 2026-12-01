"""
stt/base.py
===========
Abstract base class for all Speech-to-Text backends.
Every STT provider must implement the `transcribe()` method.
"""

from abc import ABC, abstractmethod
from typing import Optional


class BaseSTT(ABC):
    """Base interface for speech-to-text providers."""

    @abstractmethod
    def transcribe(self, audio_bytes: bytes) -> Optional[str]:
        """
        Convert WAV audio bytes to a text string.

        Args:
            audio_bytes: Raw WAV-format audio (16 kHz, mono, 16-bit PCM).

        Returns:
            Transcribed text string, or None if transcription failed
            or no speech was detected.
        """
        ...

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}>"
