"""
voice/recorder.py
=================
Captures speech from the microphone after the wake word fires.

Uses WebRTC Voice Activity Detection (webrtcvad) to detect when the user
has stopped speaking so we don't record silence unnecessarily. Falls back
to a simple energy-based VAD if webrtcvad is not available.

Key behaviours:
- Starts recording immediately on call to `record()`.
- Stops after `silence_timeout_sec` of consecutive silence.
- Hard stops after `max_record_sec` regardless.
- Returns a bytes object of raw 16-bit PCM audio at 16 kHz.
"""

import io
import math
import array
import queue
import collections
import time
import wave
from typing import Optional

from config.settings import settings
from utils.logger import get_logger

log = get_logger(__name__)

# ── Optional Audio Backends ────────────────────────────────────────────────
try:
    import sounddevice as sd  # type: ignore
    _SOUNDDEVICE_AVAILABLE = True
except ImportError:
    sd = None  # type: ignore
    _SOUNDDEVICE_AVAILABLE = False

try:
    import pyaudio  # type: ignore
    _PYAUDIO_AVAILABLE = True
except ImportError:
    pyaudio = None  # type: ignore
    _PYAUDIO_AVAILABLE = False

if _SOUNDDEVICE_AVAILABLE:
    log.info("Audio recording backend: sounddevice (Windows Realtek / WASAPI compatible)")
elif _PYAUDIO_AVAILABLE:
    log.info("Audio recording backend: PyAudio (Linux / ALSA compatible)")
else:
    log.warning("Neither sounddevice nor PyAudio installed — live recording disabled")

# ── Optional VAD ────────────────────────────────────────────────────────────
try:
    import webrtcvad  # type: ignore
    _WEBRTCVAD_AVAILABLE = True
except ImportError:
    webrtcvad = None  # type: ignore
    _WEBRTCVAD_AVAILABLE = False
    log.warning("webrtcvad not installed — using energy-based VAD fallback")


class Recorder:
    """
    Records speech from the default microphone until silence is detected.
    Supports sounddevice (Windows Realtek / laptops) and PyAudio (Raspberry Pi).
    Returns leveled, neural-enhanced WAV bytes for STT.
    """

    # webrtcvad requires exactly 10, 20, or 30 ms frames at 16 kHz
    _VAD_FRAME_MS = 30
    _VAD_FRAME_SAMPLES = int(16000 * _VAD_FRAME_MS / 1000)   # 480 samples
    _VAD_FRAME_BYTES = _VAD_FRAME_SAMPLES * 2                 # int16 = 2 bytes

    def __init__(self):
        self._pa = pyaudio.PyAudio() if (_PYAUDIO_AVAILABLE and pyaudio is not None) else None
        self._muted = False

        if _WEBRTCVAD_AVAILABLE and webrtcvad is not None:
            self._vad = webrtcvad.Vad(2)
        else:
            self._vad = None

    # ── Public API ─────────────────────────────────────────────────────────

    def record(self) -> Optional[bytes]:
        """
        Open the microphone, record until silence, and return WAV bytes.
        Supports sounddevice (Windows Realtek / laptops) and PyAudio (Raspberry Pi).
        """
        if self._muted:
            log.info("Recorder is muted — ignoring record() call")
            return None

        if _SOUNDDEVICE_AVAILABLE:
            return self._record_sounddevice()
        elif _PYAUDIO_AVAILABLE and self._pa is not None:
            return self._record_pyaudio()
        else:
            log.warning("No microphone backend available (sounddevice or PyAudio required)")
            return None

    def _record_sounddevice(self) -> Optional[bytes]:
        """Record from built-in or default microphone using sounddevice (WASAPI/DirectSound)."""
        if not _SOUNDDEVICE_AVAILABLE or sd is None:
            log.warning("sounddevice is not available")
            return None

        sample_rate = settings.audio.sample_rate
        silence_timeout = settings.audio.silence_timeout_sec
        max_duration = settings.audio.max_record_sec
        block_samples = self._VAD_FRAME_SAMPLES

        q = queue.Queue()

        def callback(indata, frames, time_info, status):
            q.put(bytes(indata))

        try:
            device_idx = settings.audio.input_device_index
            dev = None if device_idx == -1 else device_idx

            with sd.RawInputStream(
                samplerate=sample_rate,
                channels=1,
                dtype="int16",
                blocksize=block_samples,
                device=dev,
                callback=callback,
            ):
                log.info("Recording started (sounddevice laptop mic) — speak now")
                frames = []
                silence_frames = 0
                silent_frame_limit = int(silence_timeout * 1000 / self._VAD_FRAME_MS)
                max_frames = int(max_duration * 1000 / self._VAD_FRAME_MS)
                ring_buf = collections.deque(maxlen=10)
                got_speech = False
                total_frames = 0

                while total_frames < max_frames:
                    try:
                        raw = q.get(timeout=0.1)
                    except queue.Empty:
                        continue

                    total_frames += 1
                    is_speech = self._is_speech(raw, sample_rate)

                    if is_speech:
                        got_speech = True
                        frames.extend(ring_buf)
                        ring_buf.clear()
                        frames.append(raw)
                        silence_frames = 0
                    else:
                        if got_speech:
                            frames.append(raw)
                            silence_frames += 1
                            if silence_frames >= silent_frame_limit:
                                log.debug("Silence timeout reached — stopping recording")
                                break
                        else:
                            ring_buf.append(raw)

                if not got_speech:
                    log.info("No speech detected during recording window")
                    return None

                log.info("Recording complete — captured %d frames", len(frames))
                return self._frames_to_wav(frames, sample_rate)

        except Exception as exc:
            log.error("Sounddevice recording error: %s", exc)
            return None

    def _record_pyaudio(self) -> Optional[bytes]:
        """Record using PyAudio (used on Linux / Raspberry Pi ALSA)."""
        if not _PYAUDIO_AVAILABLE or pyaudio is None or self._pa is None:
            log.warning("PyAudio is not available")
            return None

        device_index = settings.audio.input_device_index
        sample_rate = settings.audio.sample_rate
        silence_timeout = settings.audio.silence_timeout_sec
        max_duration = settings.audio.max_record_sec

        stream = None
        try:
            stream = self._pa.open(
                rate=sample_rate,
                channels=1,
                format=pyaudio.paInt16,
                input=True,
                input_device_index=None if device_index == -1 else device_index,
                frames_per_buffer=self._VAD_FRAME_SAMPLES,
            )

            log.info("Recording started (PyAudio mic) — speak now")
            frames = []
            silence_frames = 0
            silent_frame_limit = int(silence_timeout * 1000 / self._VAD_FRAME_MS)
            max_frames = int(max_duration * 1000 / self._VAD_FRAME_MS)
            ring_buf = collections.deque(maxlen=10)
            got_speech = False
            total_frames = 0

            while total_frames < max_frames:
                try:
                    raw = stream.read(self._VAD_FRAME_SAMPLES, exception_on_overflow=False)
                except OSError as exc:
                    log.warning("Mic read error: %s", exc)
                    break

                total_frames += 1
                is_speech = self._is_speech(raw, sample_rate)

                if is_speech:
                    got_speech = True
                    frames.extend(ring_buf)
                    ring_buf.clear()
                    frames.append(raw)
                    silence_frames = 0
                else:
                    if got_speech:
                        frames.append(raw)
                        silence_frames += 1
                        if silence_frames >= silent_frame_limit:
                            log.debug("Silence timeout reached — stopping recording")
                            break
                    else:
                        ring_buf.append(raw)

            if not got_speech:
                log.info("No speech detected during recording window")
                return None

            log.info("Recording complete — captured %d frames", len(frames))
            return self._frames_to_wav(frames, sample_rate)

        except Exception as exc:
            log.error("Recorder error: %s", exc)
            return None
        finally:
            if stream:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass

    def mute(self):
        self._muted = True
        log.info("Recorder muted")

    def unmute(self):
        self._muted = False
        log.info("Recorder unmuted")

    @property
    def is_muted(self) -> bool:
        return self._muted

    def close(self):
        """Release the PortAudio instance."""
        if self._pa:
            try:
                self._pa.terminate()
            except Exception:
                pass

    # ── Internal ───────────────────────────────────────────────────────────

    def _is_speech(self, frame: bytes, sample_rate: int) -> bool:
        """Return True if the audio frame contains speech."""
        if self._vad and len(frame) == self._VAD_FRAME_BYTES:
            try:
                return self._vad.is_speech(frame, sample_rate)
            except Exception:
                pass
        # Energy-based fallback using pure-Python array
        try:
            samples = array.array("h", frame)
            if not samples:
                return False
            energy = math.sqrt(sum(s * s for s in samples) / len(samples))
            return energy > 300  # empirical threshold for typical USB mics
        except Exception:
            return False

    @staticmethod
    def _normalize_pcm(pcm_bytes: bytes, target_db: float = -3.0) -> bytes:
        """
        Pure-Python zero-dependency speech normalizer.
        Levels quiet voices, whispering, or distant mic input up to target peak,
        and prevents clipping for loud speech.
        """
        import array
        if not pcm_bytes:
            return pcm_bytes
        try:
            samples = array.array("h", pcm_bytes)
            if not samples:
                return pcm_bytes
            max_amp = max(abs(s) for s in samples)
            if max_amp < 50:  # Silence or near-silence
                return pcm_bytes

            target_peak = int(32767.0 * (10 ** (target_db / 20.0)))
            gain = target_peak / float(max_amp)
            # Limit gain boost to 6.0x (15 dB) to prevent amplifying room hiss
            gain = max(0.5, min(gain, 6.0))
            if abs(gain - 1.0) < 0.05:
                return pcm_bytes

            normalized = array.array("h", (min(32767, max(-32768, int(s * gain))) for s in samples))
            return normalized.tobytes()
        except Exception as exc:
            log.debug("PCM normalization error: %s", exc)
            return pcm_bytes

    @staticmethod
    def _frames_to_wav(frames: list, sample_rate: int) -> bytes:
        """Convert raw PCM frames to leveled, neural-enhanced WAV bytes in memory."""
        raw_pcm = b"".join(frames)

        # 1. Neural Tone & Clarity Enhancement
        try:
            from voice.neural_adapter import neural_voice_adapter
            enhanced_pcm = neural_voice_adapter.adapt_audio_for_stt(raw_pcm, sample_rate)
        except Exception as exc:
            log.debug("Neural adaptation fallback: %s", exc)
            enhanced_pcm = raw_pcm

        # 2. Dynamic Peak AGC Leveling
        leveled_pcm = Recorder._normalize_pcm(enhanced_pcm)

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)  # int16 = 2 bytes
            wf.setframerate(sample_rate)
            wf.writeframes(leveled_pcm)
        return buf.getvalue()


# ── Standalone test ────────────────────────────────────────────────────────
if __name__ == "__main__":
    import pathlib

    print("Testing recorder. Speak after this message, then be silent for 2 seconds.")
    rec = Recorder()
    wav_bytes = rec.record()
    if wav_bytes:
        out = pathlib.Path("test_recording.wav")
        out.write_bytes(wav_bytes)
        print(f"Saved recording to {out} ({len(wav_bytes)} bytes)")
    else:
        print("No speech captured.")
    rec.close()
