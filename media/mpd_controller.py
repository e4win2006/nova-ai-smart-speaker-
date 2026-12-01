"""
media/mpd_controller.py
=======================
MPD (Music Player Daemon) controller for Nova AI Smart Speaker.
Controls local music files (MP3/FLAC) and internet radio streams.
Includes automatic audio ducking for seamless voice interactions.
"""

import os
import time
from typing import Any, Dict, List, Optional, Tuple
from config.settings import settings
from utils.logger import get_logger
from media.radio import resolve_station, get_all_stations

log = get_logger(__name__)

try:
    from mpd import MPDClient, MPDError, ConnectionError as MPDConnectionError
    _MPD_LIBRARY_AVAILABLE = True
except ImportError:
    MPDClient = None  # type: ignore
    MPDError = Exception  # type: ignore
    MPDConnectionError = Exception  # type: ignore
    _MPD_LIBRARY_AVAILABLE = False
    log.warning("python-mpd2 not installed. MPD will run in simulated mode.")


class MediaController:
    """
    High-level controller for MPD music and radio playback.
    Supports auto-reconnection, volume control, and audio ducking.
    """

    def __init__(self):
        self._cfg = settings.media
        self._host = self._cfg.mpd_host
        self._port = self._cfg.mpd_port
        self._client: Any = None
        self._is_connected = False
        self._is_ducked = False
        self._pre_duck_volume = self._cfg.default_volume
        self._current_source: Optional[str] = None
        self._autoplay_enabled: bool = getattr(self._cfg, "autoplay", True)
        self._mock_state = {
            "state": "stop",
            "volume": self._cfg.default_volume,
            "title": "None",
            "station": None,
        }

        self._last_connect_attempt = 0.0
        self._connect_cooldown_sec = 15.0

        if _MPD_LIBRARY_AVAILABLE and self._cfg.enabled:
            self._connect()

    # ── Connection Management ──────────────────────────────────────────────

    def _connect(self) -> bool:
        """Attempt connection to MPD server."""
        if not _MPD_LIBRARY_AVAILABLE:
            return False

        self._last_connect_attempt = time.time()
        try:
            assert MPDClient is not None, "mpd library not installed"
            self._client = MPDClient()
            self._client.timeout = 1
            self._client.idletimeout = None
            self._client.connect(self._host, self._port)
            self._is_connected = True
            log.info("Connected to MPD server at %s:%d", self._host, self._port)
            try:
                self._client.setvol(self._cfg.default_volume)
                self._client.repeat(0)  # Disable loop mode
                self._client.single(0)
            except Exception:
                pass
            return True
        except Exception as exc:
            self._is_connected = False
            self._client = None
            log.debug("Could not connect to MPD (%s:%d): %s - using simulated mode",
                      self._host, self._port, exc)
            return False

    def _ensure_connected(self) -> bool:
        """Verify client connection and reconnect if dropped."""
        if not _MPD_LIBRARY_AVAILABLE or not self._cfg.enabled:
            return False

        if self._client and self._is_connected:
            try:
                self._client.ping()
                return True
            except Exception:
                log.debug("MPD connection dropped, reconnecting...")
                self._is_connected = False
                try:
                    self._client.disconnect()
                except Exception:
                    pass

        # Throttle reconnection attempts when MPD is offline
        if not self._is_connected:
            now = time.time()
            if (now - self._last_connect_attempt) < self._connect_cooldown_sec:
                return False

        return self._connect()

    # ── Playback Controls ──────────────────────────────────────────────────

    def play(self) -> str:
        """Resume or start playback."""
        if self._ensure_connected():
            try:
                self._client.play()
                status = self.get_status()
                return f"Playing music ({status.get('title', 'Unknown track')})."
            except Exception as exc:
                log.error("MPD play error: %s", exc)
                return "Failed to start playback."
        else:
            self._mock_state["state"] = "play"
            return f"Playing {self._mock_state['title']} (simulated)."

    def pause(self) -> str:
        """Pause current playback."""
        if self._ensure_connected():
            try:
                self._client.pause(1)
                return "Music paused."
            except Exception as exc:
                log.error("MPD pause error: %s", exc)
                return "Failed to pause music."
        else:
            self._mock_state["state"] = "pause"
            return "Music paused (simulated)."

    def resume(self) -> str:
        """Resume playback."""
        if self._ensure_connected():
            try:
                self._client.pause(0)
                return "Resuming music."
            except Exception as exc:
                return self.play()
        else:
            self._mock_state["state"] = "play"
            return "Resuming music (simulated)."

    def stop(self) -> str:
        """Stop music playback."""
        if self._ensure_connected():
            try:
                self._client.stop()
                self._current_source = None
                return "Music stopped."
            except Exception as exc:
                log.error("MPD stop error: %s", exc)
                return "Failed to stop music."
        else:
            self._mock_state["state"] = "stop"
            self._mock_state["station"] = None
            return "Music stopped (simulated)."

    def next_track(self) -> str:
        """Skip to next track."""
        if self._ensure_connected():
            try:
                self._client.next()
                return "Playing next track."
            except Exception as exc:
                return "No next track available."
        else:
            return "Skipped to next track (simulated)."

    def previous_track(self) -> str:
        """Skip to previous track."""
        if self._ensure_connected():
            try:
                self._client.previous()
                return "Playing previous track."
            except Exception as exc:
                return "No previous track available."
        else:
            return "Skipped to previous track (simulated)."

    # ── Volume & Audio Ducking ─────────────────────────────────────────────

    def set_volume(self, volume: int) -> str:
        """Set volume percentage (0–100)."""
        vol = max(0, min(100, int(volume)))
        self._pre_duck_volume = vol
        if self._ensure_connected():
            try:
                self._client.setvol(vol)
                return f"Volume set to {vol}%."
            except Exception as exc:
                log.error("MPD setvol error: %s", exc)
                return f"Could not set volume."
        else:
            self._mock_state["volume"] = vol
            return f"Volume set to {vol}% (simulated)."

    def volume_up(self, step: int = 10) -> str:
        """Increase volume."""
        curr = self.get_volume()
        return self.set_volume(curr + step)

    def volume_down(self, step: int = 10) -> str:
        """Decrease volume."""
        curr = self.get_volume()
        return self.set_volume(curr - step)

    def get_volume(self) -> int:
        """Get current volume percentage."""
        if self._ensure_connected():
            try:
                st = self._client.status()
                return int(st.get("volume", self._pre_duck_volume))
            except Exception:
                pass
        return self._mock_state["volume"]

    def duck(self):
        """
        Duck audio: lower volume or pause so Nova can listen or speak.
        Called automatically by main pipeline during LISTENING/SPEAKING.
        """
        if self._is_ducked:
            return

        is_playing = self.is_playing()
        if not is_playing:
            return

        self._is_ducked = True
        self._pre_duck_volume = self.get_volume()

        if self._cfg.duck_mode == "pause":
            log.debug("Ducking media: pausing")
            if self._ensure_connected():
                try:
                    self._client.pause(1)
                except Exception:
                    pass
        else:
            duck_vol = self._cfg.duck_volume
            log.debug("Ducking media: lowering volume from %d%% to %d%%",
                      self._pre_duck_volume, duck_vol)
            if self._ensure_connected():
                try:
                    self._client.setvol(duck_vol)
                except Exception:
                    pass
            else:
                self._mock_state["volume"] = duck_vol

    def unduck(self):
        """
        Restore audio to pre-ducked volume or resume playback.
        Called automatically by main pipeline when returning to STANDBY.
        """
        if not self._is_ducked:
            return

        self._is_ducked = False
        target_vol = max(10, self._pre_duck_volume)

        if self._cfg.duck_mode == "pause":
            log.debug("Unducking media: resuming playback")
            if self._ensure_connected():
                try:
                    self._client.pause(0)
                except Exception:
                    pass
        else:
            log.debug("Unducking media: restoring volume to %d%%", target_vol)
            if self._ensure_connected():
                try:
                    self._client.setvol(target_vol)
                except Exception:
                    pass
            else:
                self._mock_state["volume"] = target_vol

    # ── Radio & Local Library ──────────────────────────────────────────────

    def play_radio(self, query: str = "") -> str:
        """
        Play an internet radio station matching the query/genre.
        Example: "lofi", "jazz", "bbc", "classical".
        """
        resolved = resolve_station(query)
        if not resolved:
            avail = ", ".join(get_all_stations().keys())
            return f"I couldn't find that station. Available stations: {avail}."

        key, display_name, stream_url = resolved
        self._current_source = f"radio:{key}"

        if self._ensure_connected():
            try:
                # Stop existing playback immediately so stream does not linger
                try:
                    self._client.stop()
                except Exception:
                    pass
                self._client.clear()
                self._client.add(stream_url)
                # Play position 0 immediately (do NOT queue behind current stream)
                self._client.play(0)
                log.info("Streaming radio: %s (%s)", display_name, stream_url)
                return f"Now tuning into {display_name}."
            except Exception as exc:
                log.error("Failed to stream radio URL via MPD: %s", exc)
                return f"Sorry, could not connect to {display_name}."
        else:
            self._mock_state["state"] = "play"
            self._mock_state["station"] = display_name
            self._mock_state["title"] = display_name
            log.info("Simulated streaming radio: %s", display_name)
            return f"Now playing {display_name} (simulated)."

    def play_local(self, query: str = "") -> str:
        """
        Play local music files from MPD library.
        If query is given, searches track/artist/album.
        """
        if not self._ensure_connected():
            self._mock_state["state"] = "play"
            self._mock_state["title"] = query or "Local Library"
            return f"Playing '{query or 'local music'}' from library (simulated)."

        try:
            try:
                self._client.stop()
            except Exception:
                pass
            self._client.clear()

            if not query or query.lower() in ("music", "all", "songs", "playlist"):
                # Load all files or current playlist
                files = self._client.list("file")
                if not files:
                    return "No music files found in your local library. Add MP3 files to ~/music."
                for f in files[:50]:  # Queue up to 50 tracks
                    self._client.add(f)
                self._client.play(0)
                return "Playing music from your local library."
            else:
                # Search by any tag
                results = self._client.search("any", query)
                if not results:
                    return f"Couldn't find any songs matching '{query}' in your library."
                for item in results[:20]:
                    if "file" in item:
                        self._client.add(item["file"])
                self._client.play(0)
                first_title = results[0].get("title", query)
                return f"Playing '{first_title}' and related tracks from your library."
        except Exception as exc:
            log.error("MPD local play error: %s", exc)
            return "Failed to access local music library."

    def play_youtube(self, query: str) -> Tuple[str, Optional[str]]:
        """
        Search YouTube Music for a song/artist and play the direct audio stream.
        Returns (spoken_message, stream_url).
        """
        from media.youtube import search_youtube_audio
        data = search_youtube_audio(query)
        if not data or not data.get("url"):
            return (f"Sorry, I couldn't find '{query}' on YouTube.", None)

        title = data.get("title", query)
        stream_url = data["url"]
        video_id = data.get("video_id", "")
        self._current_source = f"youtube:{title}"
        self._current_video_id = video_id
        self._mock_state["video_id"] = video_id
        self._mock_state["thumbnail"] = data.get("thumbnail", "")

        if self._ensure_connected():
            try:
                # Stop existing playback immediately so stream does not linger
                try:
                    self._client.stop()
                except Exception:
                    pass
                self._client.clear()
                self._client.add(stream_url)
                # Play position 0 immediately (do NOT queue behind current stream)
                self._client.play(0)
                log.info("Playing YouTube stream via MPD: '%s'", title)
                return (f"Now playing {title} on YouTube.", stream_url)
            except Exception as exc:
                log.error("Failed to play YouTube audio stream in MPD: %s", exc)
                return (f"Failed to play YouTube stream.", stream_url)
        else:
            self._mock_state["state"] = "play"
            self._mock_state["title"] = title
            self._mock_state["station"] = "YouTube Music"
            return (f"Now playing {title} on YouTube.", stream_url)

    # ── Autoplay ────────────────────────────────────────────────────────────

    def enable_autoplay(self, enabled: bool) -> str:
        """Enable or disable continuous autoplay of related songs."""
        self._autoplay_enabled = bool(enabled)
        state_str = "enabled" if self._autoplay_enabled else "disabled"
        log.info("Autoplay %s", state_str)
        return f"Autoplay is now {state_str}."

    def is_autoplay_enabled(self) -> bool:
        """Check if autoplay is enabled."""
        return self._autoplay_enabled

    def play_next_autoplay(self) -> Tuple[str, Optional[str]]:
        """
        Pop the next related track from AutoplayManager and start playing it immediately.
        Returns (announcement, stream_url).
        """
        from media.youtube import get_autoplay_manager
        mgr = get_autoplay_manager()
        next_track = mgr.pop_next()
        if not next_track:
            log.info("No upcoming autoplay tracks available.")
            return ("No upcoming autoplay tracks available.", None)

        log.info("Autoplaying next track: '%s'", next_track)
        return self.play_youtube(next_track)

    # ── State Queries ──────────────────────────────────────────────────────

    def is_playing(self) -> bool:
        """Return True if media is currently actively playing."""
        if self._ensure_connected():
            try:
                st = self._client.status()
                return st.get("state") == "play"
            except Exception:
                pass
        return self._mock_state["state"] == "play"

    def get_status(self) -> Dict:
        """Return status dictionary with current state, track, and volume."""
        from media.youtube import get_autoplay_manager
        upcoming = get_autoplay_manager().peek_queue()[:3]
        current_vid = getattr(self, "_current_video_id", "") or self._mock_state.get("video_id", "")
        current_thumb = self._mock_state.get("thumbnail", "")

        if self._ensure_connected():
            try:
                st = self._client.status()
                song = self._client.currentsong()
                title = song.get("title") or song.get("name") or song.get("file", "None")
                return {
                    "state": st.get("state", "stop"),
                    "volume": int(st.get("volume", self._pre_duck_volume)),
                    "title": title,
                    "artist": song.get("artist", ""),
                    "source": self._current_source,
                    "is_ducked": self._is_ducked,
                    "connected": True,
                    "autoplay": self._autoplay_enabled,
                    "upcoming": upcoming,
                    "video_id": current_vid,
                    "thumbnail": current_thumb,
                }
            except Exception:
                pass

        return {
            "state": self._mock_state["state"],
            "volume": self._mock_state["volume"],
            "title": self._mock_state["title"],
            "station": self._mock_state["station"],
            "is_ducked": self._is_ducked,
            "connected": False,
            "autoplay": self._autoplay_enabled,
            "upcoming": upcoming,
            "video_id": current_vid,
            "thumbnail": current_thumb,
        }
