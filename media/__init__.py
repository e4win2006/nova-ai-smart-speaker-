"""
media/__init__.py
=================
Media player subsystem factory for Nova AI Smart Speaker.
"""

from typing import Optional
from media.mpd_controller import MediaController

_instance: Optional[MediaController] = None


def get_media_controller() -> MediaController:
    """Return the singleton MediaController instance."""
    global _instance
    if _instance is None:
        _instance = MediaController()
    return _instance
