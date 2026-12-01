"""
smart_home/tools/music.py
=========================
Music & internet radio tool for Nova AI Smart Speaker.
Allows conversational models (Gemini, Groq, OpenAI) to control MPD and internet radio streams.
"""

from typing import Any, Dict, Optional
from smart_home.base import BaseTool
from media import get_media_controller
from utils.logger import get_logger

log = get_logger(__name__)


class Tool(BaseTool):
    name = "music"
    description = (
        "Control music playback, YouTube Music audio streaming, local MP3 library, volume, and internet radio stations. "
        "Commands: play, youtube, pause, resume, stop, next, previous, radio, volume, status."
    )
    examples = [
        "Play music",
        "Open YouTube and play lofi",
        "Play some lofi radio",
        "Play Bohemian Rhapsody",
        "Next song",
        "Set volume to 40%",
        "Stop music",
    ]

    def __init__(self):
        self._media = get_media_controller()

    def execute(self, command: str, params: Optional[Dict[str, Any]] = None) -> str:
        params = params or {}
        cmd = command.lower().strip()
        query = params.get("query") or params.get("genre") or params.get("station") or ""

        log.info("Executing music tool: cmd=%s query=%s params=%s", cmd, query, params)

        if cmd in ("play", "start"):
            if query:
                # Check if it looks like a radio query
                if any(w in query.lower() for w in ["radio", "lofi", "jazz", "bbc", "npr", "chill", "classical", "pop"]):
                    return self._media.play_radio(query)
                # Search and stream from YouTube
                msg, _ = self._media.play_youtube(query)
                return msg
            return self._media.play()

        elif cmd in ("youtube", "yt", "play_youtube"):
            msg, _ = self._media.play_youtube(query)
            return msg

        elif cmd == "pause":
            return self._media.pause()

        elif cmd in ("resume", "unpause"):
            return self._media.resume()

        elif cmd == "stop":
            return self._media.stop()

        elif cmd in ("next", "skip"):
            return self._media.next_track()

        elif cmd in ("prev", "previous"):
            return self._media.previous_track()

        elif cmd == "radio":
            return self._media.play_radio(query)

        elif cmd in ("volume", "set_volume", "volume_set"):
            level = params.get("level") or params.get("volume")
            action = params.get("action")
            if level is not None:
                try:
                    return self._media.set_volume(int(level))
                except (ValueError, TypeError):
                    pass
            if action == "up" or "up" in str(level):
                return self._media.volume_up()
            elif action == "down" or "down" in str(level):
                return self._media.volume_down()
            return f"Current volume is {self._media.get_volume()}%."

        elif cmd in ("volume_up", "vol_up"):
            return self._media.volume_up()

        elif cmd in ("volume_down", "vol_down"):
            return self._media.volume_down()

        elif cmd in ("status", "now_playing", "current", "get_status"):
            st = self._media.get_status()
            if st.get("state") == "play":
                return f"Currently playing: {st.get('title', 'Unknown track')} at {st.get('volume')}% volume."
            return f"Music is currently {st.get('state')}."

        else:
            return f"Unknown music command: {command}."
