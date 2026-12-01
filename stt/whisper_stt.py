"""
stt/whisper_stt.py
==================
Speech-to-text using faster-whisper (CTranslate2 port of OpenAI Whisper).
Runs 100% locally — no internet required. Excellent accuracy.

Model sizes and approximate speed on Raspberry Pi 5 (4 GB):
  tiny   — very fast, lower accuracy  (~1s for 5s clip)
  base   — good balance               (~3s for 5s clip)  ← recommended
  small  — better accuracy            (~8s for 5s clip)
  medium — high accuracy              (~20s for 5s clip)

Install: pip install faster-whisper
"""

import io
import wave
from typing import Optional

from stt.base import BaseSTT
from config.settings import settings
from utils.logger import get_logger
from utils.retry import with_retry

log = get_logger(__name__)

try:
    from faster_whisper import WhisperModel  # type: ignore
    _WHISPER_AVAILABLE = True
except ImportError:
    WhisperModel = None  # type: ignore
    _WHISPER_AVAILABLE = False
    log.warning("faster-whisper not installed. Run: pip install faster-whisper")


class WhisperSTT(BaseSTT):
    """
    Local Whisper transcription using faster-whisper.
    The model is loaded once and reused for all subsequent transcriptions.
    """

    def __init__(self):
        if not _WHISPER_AVAILABLE:
            raise RuntimeError("faster-whisper is not installed.")

        cfg = settings.stt.whisper
        log.info(
            "Loading Whisper model: size=%s device=%s compute_type=%s",
            cfg.model_size, cfg.device, cfg.compute_type,
        )
        assert WhisperModel is not None, "faster-whisper not installed"
        self._model = WhisperModel(
            cfg.model_size,
            device=cfg.device,
            compute_type=cfg.compute_type,
        )
        self._language = cfg.language or None  # None = auto-detect
        log.info("Whisper model loaded")

    @with_retry(max_attempts=2, delay_sec=1.0, exceptions=(Exception,))
    def transcribe(self, audio_bytes: bytes) -> Optional[str]:
        """Transcribe WAV bytes to text using local Whisper."""
        if not audio_bytes:
            return None

        try:
            # faster-whisper accepts a file path or a numpy array.
            # We pass an io.BytesIO for zero-copy in-memory processing.
            audio_file = io.BytesIO(audio_bytes)

            segments, info = self._model.transcribe(
                audio_file,
                language=self._language,
                beam_size=5,
                vad_filter=True,          # Built-in VAD to skip silence
                vad_parameters={"min_silence_duration_ms": 500},
            )

            # Collect all segment texts
            text_parts = [seg.text.strip() for seg in segments]
            result = " ".join(text_parts).strip()

            if result:
                log.info("Whisper transcribed: '%s' (lang=%s, prob=%.2f)",
                         result, info.language, info.language_probability)
                return result
            else:
                log.debug("Whisper returned empty transcription")
                return None

        except Exception as exc:
            log.error("Whisper transcription error: %s", exc)
            raise  # Let retry decorator handle it


# ── Standalone test ────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys, pathlib

    if len(sys.argv) < 2:
        print("Usage: python -m stt.whisper_stt <audio.wav>")
        sys.exit(1)

    wav_path = pathlib.Path(sys.argv[1])
    stt = WhisperSTT()
    with open(wav_path, "rb") as f:
        result = stt.transcribe(f.read())
    print(f"Transcription: {result!r}")
