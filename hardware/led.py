"""
hardware/led.py
===============
RGB LED ring controller for Nova's status light.

Supports:
  - NeoPixel / WS2812B ring via rpi_ws281x (GPIO 18, PWM)
  - Single GPIO LED (any pin, on/off only)
  - Simulated mode for development on non-Pi machines

NeoPixel wiring:
  VIN  → Pi 5V (pin 2 or 4)
  GND  → Pi GND (pin 6)
  DATA → GPIO 18 (pin 12) — must use GPIO 18 for PWM

Install: pip install rpi_ws281x adafruit-circuitpython-neopixel
         sudo pip install rpi_ws281x  (needs root for PWM)

NOTE: NeoPixel control requires running Nova as root OR configuring
      udev rules. See docs/setup_guide.md for details.
"""

import threading
import time
from typing import Tuple, Optional

from config.settings import settings
from utils.logger import get_logger

log = get_logger(__name__)

# Colour constants (R, G, B)
COLOR_OFF      = (0, 0, 0)
COLOR_STANDBY  = (0, 0, 30)        # dim blue pulse
COLOR_LISTEN   = (0, 200, 100)     # bright cyan/green
COLOR_PROCESS  = (200, 100, 0)     # amber
COLOR_SPEAK    = (0, 150, 255)     # bright blue
COLOR_ERROR    = (200, 0, 0)       # red
COLOR_MUTED    = (100, 0, 100)     # purple

# Try importing hardware libraries — gracefully degrade on non-Pi
_NEOPIXEL_AVAILABLE = False
board = None  # type: ignore
neopixel = None  # type: ignore
if settings.hardware.gpio_enabled:
    try:
        import board  # type: ignore
        import neopixel  # type: ignore
        _NEOPIXEL_AVAILABLE = True
    except (ImportError, NotImplementedError):
        log.warning("NeoPixel library not available — LED support disabled (dev mode)")


class LEDController:
    """
    Controls the RGB LED ring to show Nova's pipeline state.
    Thread-safe, supports breathing/pulsing animations.
    """

    def __init__(self):
        cfg = settings.hardware.led
        self._enabled = cfg.enabled and _NEOPIXEL_AVAILABLE
        self._count = cfg.count
        self._brightness = cfg.brightness / 255.0  # neopixel uses 0.0–1.0
        self._pixels = None
        self._animation_thread: Optional[threading.Thread] = None
        self._stop_animation = threading.Event()
        self._lock = threading.Lock()

        if self._enabled:
            try:
                import board  # type: ignore
                import neopixel  # type: ignore
                # GPIO 18 = board.D18
                pixel_pin = getattr(board, f"D{cfg.pin}", getattr(board, "D18", 18))
                self._pixels = neopixel.NeoPixel(  # type: ignore
                    pixel_pin,
                    cfg.count,
                    brightness=self._brightness,
                    auto_write=False,
                    pixel_order=neopixel.GRB,  # Most WS2812B rings use GRB
                )
                log.info("NeoPixel LED ring initialized (%d LEDs on GPIO %d)", cfg.count, cfg.pin)
            except Exception as exc:
                log.warning("Could not initialize NeoPixel: %s — running without LED", exc)
                self._enabled = False
        else:
            log.debug("LED controller running in simulated mode")

    # ── Public API ─────────────────────────────────────────────────────────

    def set_color(self, color: Tuple[int, int, int]):
        """Set all LEDs to a solid color immediately."""
        self._stop_anim()
        self._fill(color)

    def standby(self):
        """Slow dim blue pulse — idle state."""
        self._animate_breathe(COLOR_STANDBY, speed=0.02)

    def listening(self):
        """Bright cyan/green — actively recording speech."""
        self._stop_anim()
        self._fill(COLOR_LISTEN)

    def processing(self):
        """Amber spinning chase — waiting for AI response."""
        self._animate_chase(COLOR_PROCESS, speed=0.05)

    def speaking(self):
        """Bright blue solid — playing TTS response."""
        self._stop_anim()
        self._fill(COLOR_SPEAK)

    def error(self):
        """Red flash three times, then turn off."""
        self._stop_anim()
        for _ in range(3):
            self._fill(COLOR_ERROR)
            time.sleep(0.2)
            self._fill(COLOR_OFF)
            time.sleep(0.2)

    def muted(self):
        """Solid purple — mic is muted."""
        self._stop_anim()
        self._fill(COLOR_MUTED)

    def off(self):
        """Turn all LEDs off."""
        self._stop_anim()
        self._fill(COLOR_OFF)

    def cleanup(self):
        """Release hardware resources."""
        self._stop_anim()
        self._fill(COLOR_OFF)
        if self._pixels:
            try:
                self._pixels.deinit()
            except Exception:
                pass

    # ── Internal ───────────────────────────────────────────────────────────

    def _fill(self, color: Tuple[int, int, int]):
        """Fill all LEDs with one color."""
        if not self._enabled or self._pixels is None:
            log.debug("LED → %s", color)
            return
        with self._lock:
            self._pixels.fill(color)
            self._pixels.show()

    def _stop_anim(self):
        """Stop any running animation thread."""
        self._stop_animation.set()
        if self._animation_thread and self._animation_thread.is_alive():
            self._animation_thread.join(timeout=1)
        self._stop_animation.clear()

    def _animate_breathe(self, color: Tuple[int, int, int], speed: float = 0.02):
        """Start a breathing (fade in/out) animation in a background thread."""
        self._stop_anim()

        def _loop():
            r, g, b = color
            while not self._stop_animation.is_set():
                for step in range(0, 100, 2):
                    if self._stop_animation.is_set():
                        return
                    f = step / 100.0
                    self._fill((int(r * f), int(g * f), int(b * f)))
                    time.sleep(speed)
                for step in range(100, 0, -2):
                    if self._stop_animation.is_set():
                        return
                    f = step / 100.0
                    self._fill((int(r * f), int(g * f), int(b * f)))
                    time.sleep(speed)

        self._animation_thread = threading.Thread(target=_loop, daemon=True, name="LEDBreathe")
        self._animation_thread.start()

    def _animate_chase(self, color: Tuple[int, int, int], speed: float = 0.05):
        """Start a spinning chase animation."""
        self._stop_anim()
        if not self._enabled or self._pixels is None:
            return

        def _loop():
            pos = 0
            while not self._stop_animation.is_set():
                with self._lock:
                    if self._pixels is not None:
                        self._pixels.fill(COLOR_OFF)
                        for i in range(3):  # 3 dots chasing
                            idx = (pos + i * (self._count // 3)) % self._count
                            self._pixels[idx] = color
                        self._pixels.show()
                pos = (pos + 1) % self._count
                time.sleep(speed)

        self._animation_thread = threading.Thread(target=_loop, daemon=True, name="LEDChase")
        self._animation_thread.start()
