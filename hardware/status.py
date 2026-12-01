"""
hardware/status.py
==================
Maps Nova's pipeline states to LED colors and log messages.
This is the single place where "pipeline state → visual feedback" is defined.
"""

from enum import Enum, auto
from hardware.led import LEDController
from utils.logger import get_logger

log = get_logger(__name__)


class PipelineState(Enum):
    """All possible states of the Nova voice pipeline."""
    STANDBY    = auto()   # Waiting for wake word
    LISTENING  = auto()   # Recording user speech
    PROCESSING = auto()   # Sending to AI / waiting for response
    SPEAKING   = auto()   # Playing TTS response
    RESETTING  = auto()   # Resetting audio capture & rearming wake detector
    MUTED      = auto()   # Microphone physically/software muted
    ERROR      = auto()   # Something went wrong


class StatusManager:
    """
    Updates the LED ring whenever the pipeline changes state.
    Keeps the last known state for reference.
    """

    def __init__(self, led: LEDController):
        self._led = led
        self._state = PipelineState.STANDBY

    @property
    def state(self) -> PipelineState:
        return self._state

    def set(self, new_state: PipelineState):
        """Transition to a new pipeline state and update the LED."""
        if new_state == self._state:
            return
        log.debug("Pipeline state: %s → %s", self._state.name, new_state.name)
        self._state = new_state

        if new_state == PipelineState.STANDBY:
            self._led.standby()
        elif new_state == PipelineState.LISTENING:
            self._led.listening()
        elif new_state == PipelineState.PROCESSING:
            self._led.processing()
        elif new_state == PipelineState.SPEAKING:
            self._led.speaking()
        elif new_state == PipelineState.MUTED:
            self._led.muted()
        elif new_state == PipelineState.ERROR:
            self._led.error()
