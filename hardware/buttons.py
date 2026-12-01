"""
hardware/buttons.py
===================
GPIO button handler for Nova's physical controls:
  - Mute button   (toggle mic on/off)
  - Push-to-Talk  (hold to talk, release to process)
  - Volume Up/Down

Uses gpiozero which works on Raspberry Pi 4 and 5.
Falls back gracefully on non-Pi machines.

Install: pip install gpiozero
"""

import threading
from typing import Callable, Optional

from config.settings import settings
from utils.logger import get_logger

log = get_logger(__name__)

_GPIO_AVAILABLE = False
Button = None  # type: ignore
if settings.hardware.gpio_enabled:
    try:
        from gpiozero import Button  # type: ignore
        _GPIO_AVAILABLE = True
    except (ImportError, Exception):
        log.warning("gpiozero not available — physical buttons disabled (dev mode)")


class ButtonController:
    """
    Registers callbacks for physical buttons.
    All callbacks are called from a background thread — keep them short
    or dispatch to a queue from within them.
    """

    def __init__(
        self,
        on_mute_toggle: Optional[Callable[[], None]] = None,
        on_ptt_press: Optional[Callable[[], None]] = None,
        on_ptt_release: Optional[Callable[[], None]] = None,
        on_volume_up: Optional[Callable[[], None]] = None,
        on_volume_down: Optional[Callable[[], None]] = None,
    ):
        self._on_mute = on_mute_toggle
        self._on_ptt_press = on_ptt_press
        self._on_ptt_release = on_ptt_release
        self._on_vol_up = on_volume_up
        self._on_vol_down = on_volume_down
        self._buttons = []

        if not _GPIO_AVAILABLE:
            log.info("ButtonController: GPIO not available — running in simulated mode")
            return

        cfg = settings.hardware.buttons

        # ── Mute button ────────────────────────────────────────────────────
        if cfg.mute.enabled:
            self._register_button(
                pin=cfg.mute.pin,
                pull_up=(cfg.mute.pull == "pull_up"),
                when_pressed=self._handle_mute,
                name="mute",
            )

        # ── Push-to-Talk button ───────────────────────────────────────────
        if cfg.push_to_talk.enabled:
            btn = self._register_button(
                pin=cfg.push_to_talk.pin,
                pull_up=(cfg.push_to_talk.pull == "pull_up"),
                when_pressed=self._handle_ptt_press,
                when_released=self._handle_ptt_release,
                name="push_to_talk",
            )

        # ── Volume buttons ────────────────────────────────────────────────
        if cfg.volume_up.enabled:
            self._register_button(
                pin=cfg.volume_up.pin,
                pull_up=(cfg.volume_up.pull == "pull_up"),
                when_pressed=self._handle_vol_up,
                name="volume_up",
            )
        if cfg.volume_down.enabled:
            self._register_button(
                pin=cfg.volume_down.pin,
                pull_up=(cfg.volume_down.pull == "pull_up"),
                when_pressed=self._handle_vol_down,
                name="volume_down",
            )

    # ── Handlers ───────────────────────────────────────────────────────────

    def _handle_mute(self):
        log.info("Mute button pressed")
        if self._on_mute:
            threading.Thread(target=self._on_mute, daemon=True).start()

    def _handle_ptt_press(self):
        log.info("PTT button pressed")
        if self._on_ptt_press:
            threading.Thread(target=self._on_ptt_press, daemon=True).start()

    def _handle_ptt_release(self):
        log.info("PTT button released")
        if self._on_ptt_release:
            threading.Thread(target=self._on_ptt_release, daemon=True).start()

    def _handle_vol_up(self):
        log.info("Volume Up pressed")
        if self._on_vol_up:
            threading.Thread(target=self._on_vol_up, daemon=True).start()

    def _handle_vol_down(self):
        log.info("Volume Down pressed")
        if self._on_vol_down:
            threading.Thread(target=self._on_vol_down, daemon=True).start()

    # ── Internal ───────────────────────────────────────────────────────────

    def _register_button(self, pin: int, pull_up: bool, name: str,
                          when_pressed=None, when_released=None):
        """Create and register a gpiozero Button."""
        try:
            assert Button is not None, "gpiozero is not installed"
            btn = Button(pin, pull_up=pull_up, bounce_time=0.05)
            if when_pressed:
                btn.when_pressed = when_pressed
            if when_released:
                btn.when_released = when_released
            self._buttons.append(btn)
            log.info("Button '%s' registered on GPIO %d", name, pin)
            return btn
        except Exception as exc:
            log.warning("Could not register button '%s' on GPIO %d: %s", name, pin, exc)
            return None

    def cleanup(self):
        """Release all GPIO button resources."""
        for btn in self._buttons:
            try:
                btn.close()
            except Exception:
                pass
        self._buttons.clear()
        log.debug("ButtonController cleaned up")
