"""
voice/player.py
===============
Plays audio files/bytes through the speaker. Supports:
- Ducking: lower mic input level during playback to avoid self-triggering.
- Volume control via software gain.
- WAV and MP3 playback (MP3 via pydub/ffmpeg).
"""

import io
import os
import subprocess
import tempfile
import threading

from config.settings import settings
from utils.logger import get_logger

log = get_logger(__name__)

# Try pydub for MP3 support
try:
    from pydub import AudioSegment  # type: ignore
    from pydub.playback import play as pydub_play  # type: ignore
    _PYDUB_AVAILABLE = True
except (ImportError, Exception):
    AudioSegment = None  # type: ignore
    pydub_play = None  # type: ignore
    _PYDUB_AVAILABLE = False

# Try pygame for reliable cross-platform audio
try:
    import pygame  # type: ignore
    pygame.mixer.init(frequency=22050, size=-16, channels=2, buffer=512)
    _PYGAME_AVAILABLE = True
except Exception:
    pygame = None  # type: ignore
    _PYGAME_AVAILABLE = False


class Player:
    """
    Plays WAV or MP3 audio bytes/files through the system speaker.
    Thread-safe: only one track plays at a time.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._playing = False
        self._volume = settings.audio.playback_volume

    # ── Public API ─────────────────────────────────────────────────────────

    def play_bytes(self, audio_bytes: bytes, fmt: str = "mp3"):
        """
        Play raw audio bytes. `fmt` is "mp3" or "wav".
        Blocks until playback finishes.
        """
        with self._lock:
            self._playing = True
            try:
                if fmt == "mp3" and _PYDUB_AVAILABLE:
                    self._play_with_pydub(audio_bytes, fmt)
                elif fmt == "wav":
                    self._play_wav_bytes(audio_bytes)
                else:
                    # Fallback: write to temp file and use aplay/mpg123
                    self._play_via_subprocess(audio_bytes, fmt)
            except Exception as exc:
                log.error("Playback error: %s", exc)
            finally:
                self._playing = False

    def play_file(self, path: str):
        """Play an audio file from disk."""
        fmt = os.path.splitext(path)[1].lstrip(".").lower()
        with open(path, "rb") as f:
            self.play_bytes(f.read(), fmt=fmt)

    def set_volume(self, volume: float):
        """Set software volume 0.0–1.0."""
        self._volume = max(0.0, min(1.0, volume))
        log.debug("Playback volume set to %.2f", self._volume)

    @property
    def is_playing(self) -> bool:
        return self._playing

    # ── Internal ───────────────────────────────────────────────────────────

    def _play_with_pydub(self, audio_bytes: bytes, fmt: str):
        """Use pydub to play audio with volume adjustment."""
        if not _PYDUB_AVAILABLE or AudioSegment is None or pydub_play is None:
            return
        segment = AudioSegment.from_file(io.BytesIO(audio_bytes), format=fmt)
        # Apply volume: pydub volume is in dBFS
        if self._volume < 1.0:
            import math
            db_change = 20 * math.log10(max(self._volume, 0.001))
            segment = segment + db_change
        log.debug("Playing %s audio via pydub (%d ms)", fmt, len(segment))
        pydub_play(segment)

    def _play_wav_bytes(self, wav_bytes: bytes):
        """Play WAV bytes using pygame, winsound (Windows), or subprocess."""
        if _PYGAME_AVAILABLE and pygame is not None:
            try:
                pygame.mixer.music.load(io.BytesIO(wav_bytes))
                pygame.mixer.music.set_volume(self._volume)
                pygame.mixer.music.play()
                while pygame.mixer.music.get_busy():
                    pygame.time.Clock().tick(10)
                return
            except Exception as exc:
                log.debug("pygame playback failed: %s — trying fallback", exc)

        # Native Windows fallback
        if os.name == "nt":
            try:
                import winsound
                winsound.PlaySound(wav_bytes, winsound.SND_MEMORY)
                return
            except Exception as w_exc:
                log.debug("winsound playback failed: %s", w_exc)

        self._play_via_subprocess(wav_bytes, "wav")

    def _play_via_subprocess(self, audio_bytes: bytes, fmt: str):
        """Last resort: write to temp file and play with aplay/mpg123."""
        suffix = f".{fmt}"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(audio_bytes)
            tmp_path = tmp.name
        try:
            if fmt == "wav":
                cmd = ["aplay", tmp_path]
            else:
                cmd = ["mpg123", "-q", tmp_path]
            log.debug("Playing via subprocess: %s", cmd[0])
            result = subprocess.run(cmd, capture_output=True, timeout=60)
            if result.returncode != 0:
                log.warning("%s returned code %d", cmd[0], result.returncode)
        except FileNotFoundError:
            log.error(
                "No audio player found. Install 'mpg123' (for MP3) or 'aplay' (for WAV)."
            )
        except subprocess.TimeoutExpired:
            log.warning("Audio playback subprocess timed out")
        finally:
            try:
                os.unlink(tmp_path)
            except Exception:
                pass


# ── Standalone test ────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Usage: python -m voice.player <audio_file.mp3|wav>")
        sys.exit(1)

    path = sys.argv[1]
    print(f"Playing: {path}")
    player = Player()
    player.play_file(path)
    print("Done.")
