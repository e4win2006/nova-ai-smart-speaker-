"""
main.py — Nova AI Smart Speaker
================================
Entry point and pipeline orchestrator.

Pipeline state machine:
  STANDBY → (wake word) → LISTENING → (speech recorded) →
  PROCESSING → (AI response) → SPEAKING → STANDBY

Handles:
  - Wake word detection
  - Speech recording with VAD
  - STT transcription
  - AI conversation with context
  - TTS synthesis and playback
  - LED status feedback
  - Mute button / PTT
  - Automatic recovery from errors
  - Watchdog timer
"""

import os
import sys
import time
import signal
import threading
import queue
from typing import Optional

# ── Add project root to path so imports work when run as a script ──────────
sys.path.insert(0, os.path.dirname(__file__))

from config.settings import settings
from utils.logger import get_logger

log = get_logger("nova.main")

# ── Pipeline imports ────────────────────────────────────────────────────────
from hardware.led import LEDController
from hardware.buttons import ButtonController
from hardware.status import StatusManager, PipelineState

from wakeword.detector import WakeWordDetector
from voice.recorder import Recorder
from voice.player import Player

from stt import get_stt
from ai import get_ai
from ai.context import ConversationContext
from tts import get_tts

from smart_home.registry import ToolRegistry
from media import get_media_controller
import re


# ════════════════════════════════════════════════════════════════════════════
# Pipeline event queue — allows button handlers to signal the main loop
# ════════════════════════════════════════════════════════════════════════════
class PipelineEvent:
    WAKE_WORD  = "wake_word"
    PTT_PRESS  = "ptt_press"
    PTT_RELEASE = "ptt_release"
    MUTE       = "mute"
    QUIT       = "quit"


# ════════════════════════════════════════════════════════════════════════════
# Nova Main Class
# ════════════════════════════════════════════════════════════════════════════

class Nova:
    """
    Main orchestrator. Manages the entire voice pipeline lifecycle.
    """

    def __init__(self):
        log.info("=" * 60)
        log.info("  Nova AI Smart Speaker v%s starting up...", settings.version)
        log.info("  AI provider  : %s", settings.ai.provider)
        log.info("  STT provider : %s", settings.stt.provider)
        log.info("  TTS provider : %s", settings.tts.provider)
        log.info("=" * 60)

        # Event queue for inter-thread communication
        self._event_queue: queue.Queue = queue.Queue()
        self._running = False
        self._muted = False

        # ── Hardware ───────────────────────────────────────────────────────
        self._led = LEDController()
        self._status = StatusManager(self._led)
        self._buttons = ButtonController(
            on_mute_toggle=self._on_mute_toggle,
            on_ptt_press=self._on_ptt_press,
            on_ptt_release=self._on_ptt_release,
            on_volume_up=self._on_volume_up,
            on_volume_down=self._on_volume_down,
        )

        # ── Audio I/O ──────────────────────────────────────────────────────
        self._recorder = Recorder()
        self._player = Player()

        # ── Pipeline components ────────────────────────────────────────────
        log.info("Loading STT engine...")
        self._stt = get_stt()

        log.info("Loading AI backend...")
        self._ai = get_ai()

        log.info("Loading TTS engine...")
        self._tts = get_tts()

        # ── Conversation context (in-memory, per-session) ──────────────────
        self._context = ConversationContext()

        # ── Smart home tools ───────────────────────────────────────────────
        self._tools = None
        if settings.smart_home.enabled:
            log.info("Loading smart home tools...")
            self._tools = ToolRegistry()
            # Inject tool list into the conversation context's system prompt
            # WITHOUT mutating the shared cached settings object.
            tool_info = self._tools.get_tool_descriptions_for_prompt()
            if tool_info:
                extended_prompt = settings.ai.system_prompt.strip() + "\n\n" + tool_info
                self._context.system_prompt = extended_prompt

        # ── Media player (MPD & Internet Radio) ────────────────────────────
        self._media = get_media_controller()

        # ── Wake word detector ─────────────────────────────────────────────
        self._wake_detector = WakeWordDetector(
            on_detected=self._on_wake_word,
        )

        # ── Watchdog ───────────────────────────────────────────────────────
        self._watchdog_timer = None
        self._watchdog_timeout = settings.reliability.watchdog_timeout_sec

        log.info("Nova initialized successfully. Ready to start.")

    # ════════════════════════════════════════════════════════════════════════
    # Main loop
    # ════════════════════════════════════════════════════════════════════════

    def run(self):
        """Start Nova and enter the main event loop."""
        self._running = True

        # Set initial LED state
        self._status.set(PipelineState.STANDBY)

        # Start wake word detection
        self._wake_detector.start()

        # Announce startup
        self._speak_async(f"Hello! {settings.nova_name} is ready.")

        log.info("Listening for wake word: '%s'", settings.wake_phrase)

        try:
            while self._running:
                try:
                    # Wait for pipeline events from buttons or wake word
                    event = self._event_queue.get(timeout=1.0)
                    self._handle_event(event)
                except queue.Empty:
                    # No event — just loop back and keep listening
                    pass
                except KeyboardInterrupt:
                    break

        finally:
            self.shutdown()

    def shutdown(self):
        """Gracefully shut down all components."""
        log.info("Nova shutting down...")
        self._running = False
        self._wake_detector.stop()
        self._recorder.close()
        self._buttons.cleanup()
        self._led.off()
        self._led.cleanup()
        log.info("Nova shutdown complete. Goodbye!")

    # ════════════════════════════════════════════════════════════════════════
    # Event handling
    # ════════════════════════════════════════════════════════════════════════

    def _handle_event(self, event: str):
        """Dispatch a pipeline event to the appropriate handler."""
        if event == PipelineEvent.WAKE_WORD:
            self._run_pipeline()
        elif event == PipelineEvent.PTT_PRESS:
            self._run_pipeline(ptt_mode=True)
        elif event == PipelineEvent.MUTE:
            self._toggle_mute()
        elif event == PipelineEvent.QUIT:
            self._running = False

    # ════════════════════════════════════════════════════════════════════════
    # Core Voice Pipeline
    # ════════════════════════════════════════════════════════════════════════

    def _run_pipeline(self, ptt_mode: bool = False):
        """
        Execute the full voice pipeline: record → STT → AI → TTS → play.
        Runs on the main thread (blocking). Wake word detector continues
        in its own thread so we don't miss the next wake word.
        """
        if self._muted:
            log.info("Pipeline triggered but mic is muted — ignoring")
            return

        # Mute wake detector during pipeline to avoid self-triggering
        self._wake_detector.mute()
        self._start_watchdog()
        # Pause background music (MPD / radio) when speech is detected (Amazon Alexa standard)
        self._media.pause()

        try:
            # ── 1. Record speech ───────────────────────────────────────────
            self._status.set(PipelineState.LISTENING)
            log.info("Listening for speech...")

            audio_bytes = self._recorder.record()
            if not audio_bytes:
                log.info("No speech captured — returning to standby")
                return   # finally block handles watchdog, ducking + LED reset

            # ── 2. Speech-to-Text ──────────────────────────────────────────
            self._status.set(PipelineState.PROCESSING)
            log.info("Transcribing speech...")

            text = self._stt.transcribe(audio_bytes)
            if not text or len(text.strip()) < 2:
                log.info("Transcription empty or too short — returning to standby")
                return   # finally block handles watchdog, ducking + LED reset

            log.info("User said: '%s'", text)

            # ── 3. Fast-path media commands or AI query ────────────────────
            fast_media_response = self._handle_fast_path_media(text)
            if fast_media_response:
                log.info("Handled via fast-path media: '%s'", fast_media_response)
                response = fast_media_response
            else:
                log.info("Querying AI...")
                try:
                    response = self._ai.chat(text, self._context)
                except Exception as ai_exc:
                    log.warning("Primary AI failed (%s) — attempting LocalAI fallback", ai_exc)
                    try:
                        from ai.local_ai import LocalAI
                        fallback_ai = LocalAI()
                        response = fallback_ai.chat(text, self._context)
                    except Exception as fallback_exc:
                        log.error("LocalAI fallback also failed: %s", fallback_exc)
                        response = "Sorry, I am having trouble connecting to the AI service right now. Please try again."

            if not response:
                log.warning("AI returned empty response")
                response = "Sorry, I didn't get a response. Please try again."

            log.info("Nova says: '%s'", response[:100])

            # ── 4. Text-to-Speech + Playback ──────────────────────────────
            self._status.set(PipelineState.SPEAKING)
            log.info("[VOICE] TTS started")
            self._speak(response)
            log.info("[VOICE] TTS completed")

        except Exception as exc:
            log.error("Pipeline error: %s: %s", type(exc).__name__, exc)
            self._status.set(PipelineState.ERROR)
            time.sleep(1)

        finally:
            self._stop_watchdog()
            self.rearm_voice_pipeline("turn_complete")

    def rearm_voice_pipeline(self, reason: str = "normal"):
        """
        Centralized voice pipeline reset and re-arm.
        Safely restores microphone capture, wake-word detector, VAD,
        and transitions the state machine cleanly to STANDBY.
        Guarantees RESETTING always ends in STANDBY.
        """
        log.info("[VOICE] cleanup started (reason=%s)", reason)
        try:
            # RESETTING transitional state
            self._status.set(PipelineState.RESETTING)
        except Exception:
            pass

        try:
            # Reset openWakeWord model and clear rolling buffers
            if hasattr(self, "_wake_detector") and self._wake_detector:
                self._wake_detector.reset()
                if not self._muted:
                    self._wake_detector.unmute()
                    log.info("[VOICE] wake detector active")
            log.info("[VOICE] microphone rearmed")
        except Exception as e:
            log.warning("Microphone/WakeWord rearm warning: %s", e)
        finally:
            self._status.set(PipelineState.STANDBY)
            log.info("[VOICE] READY")

    # ════════════════════════════════════════════════════════════════════════
    # Fast-Path Media Commands
    # ════════════════════════════════════════════════════════════════════════

    def _handle_fast_path_media(self, text: str) -> Optional[str]:
        """
        Check if user's speech matches an instant playback/volume command.
        Uses accent-tolerant phonetic parser. Bypasses LLM for zero-latency execution.
        """
        from voice.intent import parse_voice_command
        cmd = parse_voice_command(text)
        if not cmd:
            return None

        intent = cmd.get("intent")
        if intent == "stop":
            return self._media.stop()
        elif intent == "pause":
            return self._media.pause()
        elif intent == "resume":
            return self._media.resume()
        elif intent == "next":
            if self._media.is_autoplay_enabled():
                msg, _ = self._media.play_next_autoplay()
                if msg and "No upcoming" not in msg:
                    return msg
            return self._media.next_track()
        elif intent == "prev":
            return self._media.previous_track()
        elif intent == "autoplay_on":
            return self._media.enable_autoplay(True)
        elif intent == "autoplay_off":
            return self._media.enable_autoplay(False)
        elif intent == "volume_set":
            return self._media.set_volume(cmd.get("value", 50))
        elif intent == "volume_up":
            return self._media.volume_up()
        elif intent == "volume_down":
            return self._media.volume_down()
        elif intent in ("play", "play_video"):
            song_query = cmd.get("query", "")
            if intent == "play" and any(w in song_query for w in ["radio", "lofi", "jazz", "bbc", "npr", "chill", "classical", "pop"]):
                return self._media.play_radio(song_query)
            else:
                msg, _ = self._media.play_youtube(song_query)
                return msg
        elif intent == "greeting":
            return cmd.get("reply", "Hey there! I am listening, what can I do for you?")
        elif intent == "play_generic":
            st = self._media.get_status()
            if st.get("state") == "pause":
                return self._media.resume()
            msg, _ = self._media.play_youtube("trending songs")
            return msg
        elif intent and intent.startswith("tool_"):
            tool_name = intent.replace("tool_", "")
            command = cmd.get("command", "")
            params = cmd.get("params", {})
            if self._tools:
                return self._tools.execute(tool_name, command, params)
            return f"Controlled {tool_name}."

        return None

    # ════════════════════════════════════════════════════════════════════════
    # Speech output
    # ════════════════════════════════════════════════════════════════════════

    def _speak(self, text: str):
        """Synthesize text and play it through the speaker (blocking)."""
        try:
            audio_bytes = self._tts.synthesize(text)
            if audio_bytes:
                self._player.play_bytes(audio_bytes, fmt=self._tts.audio_format)
        except Exception as exc:
            log.error("TTS/playback error: %s", exc)

    def _speak_async(self, text: str):
        """Speak in a background thread (non-blocking)."""
        threading.Thread(target=self._speak, args=(text,), daemon=True).start()

    # ════════════════════════════════════════════════════════════════════════
    # Button callbacks (called from GPIO threads — put events in queue)
    # ════════════════════════════════════════════════════════════════════════

    def _on_wake_word(self):
        """Called from wake word detector thread."""
        self._event_queue.put(PipelineEvent.WAKE_WORD)

    def _on_mute_toggle(self):
        self._event_queue.put(PipelineEvent.MUTE)

    def _on_ptt_press(self):
        self._event_queue.put(PipelineEvent.PTT_PRESS)

    def _on_ptt_release(self):
        # PTT release: currently handled by VAD silence detection
        pass

    def _on_volume_up(self):
        vol = min(1.0, self._player._volume + 0.1)
        self._player.set_volume(vol)
        log.info("Volume: %.0f%%", vol * 100)

    def _on_volume_down(self):
        vol = max(0.0, self._player._volume - 0.1)
        self._player.set_volume(vol)
        log.info("Volume: %.0f%%", vol * 100)

    # ════════════════════════════════════════════════════════════════════════
    # Mute
    # ════════════════════════════════════════════════════════════════════════

    def _toggle_mute(self):
        """Toggle the software microphone mute state."""
        self._muted = not self._muted
        if self._muted:
            self._recorder.mute()
            self._wake_detector.mute()
            self._status.set(PipelineState.MUTED)
            log.info("Microphone MUTED")
        else:
            self._recorder.unmute()
            self._wake_detector.unmute()
            self._status.set(PipelineState.STANDBY)
            log.info("Microphone UNMUTED")

    # ════════════════════════════════════════════════════════════════════════
    # Watchdog
    # ════════════════════════════════════════════════════════════════════════

    def _start_watchdog(self):
        """Start a watchdog timer that forces reset if pipeline gets stuck."""
        self._watchdog_timer = threading.Timer(
            self._watchdog_timeout,
            self._watchdog_fired,
        )
        self._watchdog_timer.daemon = True
        self._watchdog_timer.start()

    def _stop_watchdog(self):
        if self._watchdog_timer:
            self._watchdog_timer.cancel()
            self._watchdog_timer = None

    def _watchdog_fired(self):
        log.error("WATCHDOG: Pipeline stuck for >%ds — forcing reset!", self._watchdog_timeout)
        self._status.set(PipelineState.ERROR)
        # Force back to standby state
        self._status.set(PipelineState.STANDBY)
        self._wake_detector.unmute()
        self._recorder.unmute()


# ════════════════════════════════════════════════════════════════════════════
# Entry point
# ════════════════════════════════════════════════════════════════════════════

def main():
    nova = Nova()

    # Handle Ctrl+C and SIGTERM gracefully
    def _signal_handler(sig, frame):
        log.info("Signal %s received — shutting down...", sig)
        nova._event_queue.put(PipelineEvent.QUIT)

    signal.signal(signal.SIGINT, _signal_handler)
    # SIGTERM not available on Windows
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _signal_handler)

    nova.run()


if __name__ == "__main__":
    main()
