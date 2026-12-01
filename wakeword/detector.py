"""
wakeword/detector.py
====================
Wake-word detection using openWakeWord (runs fully offline on the Pi).

openWakeWord listens to a rolling audio buffer and fires a callback when
the configured wake phrase is detected above the confidence threshold.

NOTE: openWakeWord ships with a set of pre-trained models including
"hey_jarvis" and "alexa". To use a custom "Hey Nova" wake word you can:
  1. Record ~100–200 short clips saying "hey nova" and train a custom
     model using openWakeWord's training pipeline (see docs/setup_guide.md).
  2. OR temporarily use the "hey_jarvis" model while you gather data.

The detector runs in its own thread and sets an Event when triggered.
"""

import collections
import queue
import threading
import time
from typing import Callable, Optional

from config.settings import settings
from utils.logger import get_logger

log = get_logger(__name__)

# ── Optional Dependencies ──────────────────────────────────────────────────
try:
    import sounddevice as sd  # type: ignore
    _SOUNDDEVICE_AVAILABLE = True
except ImportError:
    sd = None  # type: ignore
    _SOUNDDEVICE_AVAILABLE = False

try:
    import numpy as np  # type: ignore
    _NUMPY_AVAILABLE = True
except ImportError:
    np = None  # type: ignore
    _NUMPY_AVAILABLE = False
    log.warning("numpy not installed — wake word detection disabled (dev mode)")

try:
    import pyaudio  # type: ignore
    _PYAUDIO_AVAILABLE = True
except ImportError:
    pyaudio = None  # type: ignore
    _PYAUDIO_AVAILABLE = False
    log.warning("pyaudio not installed — using sounddevice for mic capture")

try:
    if _NUMPY_AVAILABLE:
        from openwakeword.model import Model as OWWModel  # type: ignore
        _OWW_AVAILABLE = True
    else:
        OWWModel = None  # type: ignore
        _OWW_AVAILABLE = False
except ImportError:
    OWWModel = None  # type: ignore
    _OWW_AVAILABLE = False
    log.warning("openWakeWord not installed — wake word detection disabled. Run: pip install openwakeword")


class WakeWordDetector:
    """
    Streams audio from the microphone and calls `on_detected()` when the
    wake word is heard with confidence above `threshold`.
    """

    def __init__(
        self,
        on_detected: Callable[[], None],
        threshold: Optional[float] = None,
    ):
        self.on_detected = on_detected
        self.threshold = threshold or settings.wakeword.threshold
        self._running = False
        self._muted = False
        self._thread: Optional[threading.Thread] = None

        # Load the openWakeWord model
        if _OWW_AVAILABLE and OWWModel is not None:
            model_path = settings.wakeword.model_path or None
            if model_path:
                log.info("Loading custom wake word model: %s", model_path)
                self._model = OWWModel(wakeword_models=[model_path], inference_framework="tflite")
            else:
                # Use built-in "hey_jarvis" as placeholder until custom model trained
                log.info("Loading built-in 'hey_jarvis' model (stand-in for Hey Nova)")
                log.info("See docs/setup_guide.md to train a custom 'Hey Nova' model")
                self._model = OWWModel(wakeword_models=["hey_jarvis"], inference_framework="tflite")
        else:
            self._model = None

    # ── Public API ─────────────────────────────────────────────────────────

    def start(self):
        """Start listening in a background thread."""
        if not _OWW_AVAILABLE or self._model is None:
            log.error("Cannot start wake word detector — openWakeWord unavailable")
            return
        self._running = True
        self._thread = threading.Thread(target=self._listen_loop, daemon=True, name="WakeWordThread")
        self._thread.start()
        log.info("Wake word detector started (threshold=%.2f)", self.threshold)

    def stop(self):
        """Signal the listening thread to stop."""
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)
        log.info("Wake word detector stopped")

    def mute(self):
        """Suppress trigger callbacks while keeping the thread alive."""
        self._muted = True
        log.debug("Wake word detector muted")

    def unmute(self):
        self._muted = False
        log.debug("Wake word detector unmuted")

    def reset(self):
        """Reset internal model state and rolling scores so consecutive wake phrases are cleanly detected."""
        try:
            if self._model and hasattr(self._model, "reset"):
                self._model.reset()
            self._muted = False
            log.debug("Wake word detector state reset and rearmed")
        except Exception as exc:
            log.warning("Wake word reset warning: %s", exc)

    # ── Internal ───────────────────────────────────────────────────────────

    def _listen_loop(self):
        """
        Continuously read audio chunks and feed them to openWakeWord.
        Supports sounddevice (Windows Realtek / laptops) and PyAudio (Raspberry Pi).
        """
        if _SOUNDDEVICE_AVAILABLE:
            self._listen_sounddevice()
        elif _PYAUDIO_AVAILABLE:
            self._listen_pyaudio()
        else:
            log.warning("Wake word audio stream disabled: neither sounddevice nor PyAudio available")

    def _listen_sounddevice(self):
        if not _SOUNDDEVICE_AVAILABLE or sd is None:
            return
        recent_scores = collections.defaultdict(lambda: collections.deque(maxlen=3))
        q = queue.Queue()

        def callback(indata, frames, time_info, status):
            q.put(bytes(indata))

        device_index = settings.audio.input_device_index
        dev = None if device_index == -1 else device_index
        sample_rate = settings.audio.sample_rate
        block_samples = settings.wakeword.inference_frames

        try:
            with sd.RawInputStream(
                samplerate=sample_rate,
                channels=1,
                dtype="int16",
                blocksize=block_samples,
                device=dev,
                callback=callback,
            ):
                log.debug("Wake word audio stream opened (sounddevice laptop mic)")
                while self._running:
                    try:
                        raw = q.get(timeout=0.2)
                    except queue.Empty:
                        continue
                    self._process_chunk(raw, recent_scores)
        except Exception as exc:
            log.error("Wake word sounddevice stream crashed: %s", exc)

    def _listen_pyaudio(self):
        if not _PYAUDIO_AVAILABLE or pyaudio is None:
            return
        pa = pyaudio.PyAudio()
        stream = None
        try:
            device_index = settings.audio.input_device_index
            stream = pa.open(
                rate=settings.audio.sample_rate,
                channels=1,
                format=pyaudio.paInt16,
                input=True,
                input_device_index=None if device_index == -1 else device_index,
                frames_per_buffer=settings.wakeword.inference_frames,
            )
            log.debug("Wake word audio stream opened (PyAudio)")
            recent_scores = collections.defaultdict(lambda: collections.deque(maxlen=3))

            while self._running:
                try:
                    raw = stream.read(settings.wakeword.inference_frames, exception_on_overflow=False)
                except OSError as exc:
                    log.warning("Microphone read error in wake word loop: %s", exc)
                    time.sleep(0.1)
                    continue
                self._process_chunk(raw, recent_scores)
        except Exception as exc:
            log.error("Wake word PyAudio stream crashed: %s", exc)
        finally:
            if stream:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            pa.terminate()

    def _process_chunk(self, raw: bytes, recent_scores: dict):
        """Process an audio chunk through Neural Adapter and Wake Word model."""
        if not self._model or not _NUMPY_AVAILABLE or np is None:
            return

        from voice.neural_adapter import neural_voice_adapter
        tone_info = neural_voice_adapter.analyze_tone(raw)
        adaptive_thresh = max(0.28, self.threshold + tone_info.get("threshold_delta", 0.0))

        # Convert raw bytes → int16 numpy array with neural tone leveling
        audio_array = np.frombuffer(raw, dtype=np.int16)
        gain = tone_info.get("gain_boost", 1.0)
        if gain > 1.05 and len(audio_array) > 0:
            audio_array = np.clip(audio_array.astype(np.float32) * gain, -32767, 32767).astype(np.int16)

        # Run inference
        predictions = self._model.predict(audio_array)

        # Check all models with adaptive neural tone evaluation
        for model_name, score in predictions.items():
            scores_q = recent_scores[model_name]
            scores_q.append(score)
            rolling_avg = sum(scores_q) / len(scores_q)

            # Condition A: Standard trigger with neural adaptive threshold
            # Condition B: Sustained accented/soft tone trigger across 2+ frames
            is_detected = (
                score >= adaptive_thresh or
                (len(scores_q) >= 2 and rolling_avg >= (adaptive_thresh * 0.75))
            )

            if is_detected and not self._muted:
                log.info("Wake word detected! model=%s score=%.3f avg=%.3f tone=%s",
                         model_name, score, rolling_avg, tone_info.get("tone_label"))
                scores_q.clear()
                self._model.reset()
                self.on_detected()
                break


# ── Standalone test ────────────────────────────────────────────────────────
if __name__ == "__main__":
    print("Testing wake word detector. Say 'Hey Jarvis' (or your configured wake word).")
    print("Press Ctrl+C to stop.\n")

    def _detected():
        print(">>> WAKE WORD DETECTED! <<<")

    detector = WakeWordDetector(on_detected=_detected)
    detector.start()

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        detector.stop()
        print("Stopped.")
