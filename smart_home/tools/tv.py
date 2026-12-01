"""
smart_home/tools/tv.py
======================
Fire TV Cube & Smart TV Set-Top Box controller.
Supports:
- TV Power & Volume/Mute controls
- Streaming App Launcher (Netflix, Prime Video, YouTube, Disney+, Spotify, Twitch, Apple TV, Plex)
- HDMI / Source switching (HDMI 1, HDMI 2, Cable, Game Console)
- Live Channel Tuner & Guide (Channel numbers, names, Channel Up/Down)
- Fire TV D-Pad Remote Navigation (Up, Down, Left, Right, Select, Back, Home, Menu)
- Universal Content Search across streaming platforms
Dispatches to Home Assistant (Android TV, Fire TV, webOS) or built-in Set-Top Box engine.
"""

import requests
from typing import Any, Dict, Optional, List
from smart_home.base import BaseTool
from smart_home.executor import run_allowed_command
from config.settings import settings
from utils.logger import get_logger
from media.tv_content import get_channels, find_channel, search_tv_content, get_popular_content

log = get_logger(__name__)


class Tool(BaseTool):
    name = "tv"
    description = "Fire TV Cube Set-Top Box & TV controller — apps, channels, HDMI inputs, navigation, volume, and universal search."
    examples = [
        "Turn on the TV",
        "Open Netflix on the TV",
        "Launch Prime Video",
        "Switch to HDMI 2",
        "Change channel to 5",
        "Tune to ESPN on TV",
        "Go home on TV",
        "Search Interstellar on TV",
    ]

    def __init__(self):
        ha_cfg = settings.smart_home.home_assistant
        self._ha_enabled = ha_cfg.enabled and bool(ha_cfg.url) and bool(ha_cfg.token)
        if self._ha_enabled:
            self._ha_url = ha_cfg.url.rstrip("/")
            self._ha_headers = {"Authorization": f"Bearer {ha_cfg.token}", "Content-Type": "application/json"}
            self._timeout = ha_cfg.timeout_sec

        # Live simulated Set-Top Box state
        self._state = {
            "power": "on",
            "current_app": "Home",
            "current_input": "HDMI 1",
            "channel": 1,
            "channel_name": "BBC World News",
            "channel_logo": "📰",
            "channel_genre": "Live Global News",
            "volume": 35,
            "is_muted": False,
            "media_title": "Fire TV Home",
            "video_id": None,
            "screen_mode": "home",  # "home", "app", "channel", "video", "search"
            "search_query": None,
            "search_results": [],
        }

    def get_status(self) -> Dict[str, Any]:
        """Return the current live Set-Top Box & TV state."""
        return dict(self._state)

    def execute(self, command: str, params: Optional[Dict[str, Any]] = None) -> str:
        params = params or {}
        cmd = command.lower().strip()
        entity_id = params.get("entity_id", "media_player.tv")

        # ── 1. Power Commands ───────────────────────────────────────────────
        if cmd in ("turn_on", "on", "power_on"):
            self._state["power"] = "on"
            if self._ha_enabled:
                self._ha_post("media_player/turn_on", {"entity_id": entity_id})
            return "Turning on the TV."

        elif cmd in ("turn_off", "off", "power_off"):
            self._state["power"] = "off"
            if self._ha_enabled:
                self._ha_post("media_player/turn_off", {"entity_id": entity_id})
            return "Turning off the TV."

        elif cmd in ("toggle_power", "power"):
            self._state["power"] = "off" if self._state["power"] == "on" else "on"
            return "Turning off the TV." if self._state["power"] == "off" else "Turning on the TV."

        # Ensure TV is on for interactive commands
        if self._state["power"] == "off" and cmd not in ("get_status", "status"):
            self._state["power"] = "on"

        # ── 2. Volume & Audio ────────────────────────────────────────────────
        if cmd == "volume_up":
            self._state["volume"] = min(100, self._state["volume"] + 5)
            self._state["is_muted"] = False
            if self._ha_enabled:
                self._ha_post("media_player/volume_up", {"entity_id": entity_id})
            return f"TV volume set to {self._state['volume']}%."

        elif cmd == "volume_down":
            self._state["volume"] = max(0, self._state["volume"] - 5)
            self._state["is_muted"] = False
            if self._ha_enabled:
                self._ha_post("media_player/volume_down", {"entity_id": entity_id})
            return f"TV volume set to {self._state['volume']}%."

        elif cmd == "set_volume":
            vol = int(params.get("value", params.get("volume", 30)))
            self._state["volume"] = max(0, min(100, vol))
            self._state["is_muted"] = False
            if self._ha_enabled:
                self._ha_post("media_player/volume_set", {"entity_id": entity_id, "volume_level": vol / 100.0})
            return f"TV volume set to {self._state['volume']}%."

        elif cmd in ("mute", "unmute", "toggle_mute"):
            is_muted = not self._state["is_muted"] if cmd == "toggle_mute" else (cmd == "mute")
            self._state["is_muted"] = is_muted
            if self._ha_enabled:
                self._ha_post("media_player/volume_mute", {"entity_id": entity_id, "is_volume_muted": is_muted})
            return "TV muted." if is_muted else "TV unmuted."

        # ── 3. App Launching (Set-Top Box) ──────────────────────────────────
        elif cmd in ("launch_app", "open_app", "app"):
            app_raw = params.get("app", params.get("app_name", params.get("name", "")))
            return self._launch_app(app_raw, entity_id)

        elif cmd.startswith("open_") or cmd.startswith("launch_"):
            app_raw = cmd.replace("open_", "").replace("launch_", "")
            return self._launch_app(app_raw, entity_id)

        # ── 4. HDMI / Input Switching ───────────────────────────────────────
        elif cmd in ("switch_input", "set_input", "switch_source", "select_source", "input"):
            source_raw = params.get("input", params.get("source", params.get("value", "HDMI 1")))
            return self._switch_input(source_raw, entity_id)

        # ── 5. Channel Tuning & Guide ───────────────────────────────────────
        elif cmd in ("set_channel", "tune_channel", "channel", "tune"):
            ch_query = params.get("channel", params.get("query", params.get("value", "1")))
            return self._tune_channel(ch_query)

        elif cmd in ("channel_up", "next_channel"):
            return self._change_channel_delta(1)

        elif cmd in ("channel_down", "prev_channel", "previous_channel"):
            return self._change_channel_delta(-1)

        # ── 6. D-Pad & Remote Navigation ────────────────────────────────────
        elif cmd in ("navigate", "nav", "remote"):
            direction = params.get("direction", params.get("action", "select")).lower()
            return self._navigate_remote(direction)

        elif cmd in ("home", "tv_home", "go_home"):
            return self._navigate_remote("home")

        elif cmd in ("back", "tv_back"):
            return self._navigate_remote("back")

        elif cmd in ("select", "ok", "tv_select", "tv_ok"):
            return self._navigate_remote("select")

        elif cmd in ("menu", "tv_menu"):
            return self._navigate_remote("menu")

        # ── 7. Universal Content Search ─────────────────────────────────────
        elif cmd in ("search_content", "search_tv", "search", "find_movies", "find_content"):
            query = params.get("query", "")
            return self._search_tv(query)

        # ── 8. Play Content on TV & Media Playback ───────────────────────────
        elif cmd in ("play_content", "watch_content", "play_selected", "play"):
            title = params.get("title", params.get("query", ""))
            if not title and self._state.get("search_results"):
                title = self._state["search_results"][0]["title"]
                platform = self._state["search_results"][0]["platform"]
            else:
                title = title or "Interstellar"
                platform = params.get("platform", "Prime Video")
            self._state["current_app"] = platform
            self._state["media_title"] = title
            self._state["screen_mode"] = "video"
            return f"Playing '{title}' on {platform}."

        elif cmd in ("pause", "pause_tv"):
            self._state["is_paused"] = True
            return "Pausing TV."

        elif cmd in ("resume", "resume_tv", "play_media"):
            self._state["is_paused"] = False
            return "Resuming TV."

        else:
            return f"Unknown TV set-top box command: {cmd}"

    # ── Internal Controllers ─────────────────────────────────────────────────

    def _launch_app(self, app_name: str, entity_id: str) -> str:
        app_clean = app_name.lower().strip()
        app_map = {
            "netflix": "Netflix",
            "prime": "Prime Video",
            "prime video": "Prime Video",
            "amazon prime": "Prime Video",
            "amazon video": "Prime Video",
            "youtube": "YouTube",
            "disney": "Disney+",
            "disney plus": "Disney+",
            "disney+": "Disney+",
            "hotstar": "Disney+ Hotstar",
            "spotify": "Spotify",
            "twitch": "Twitch",
            "apple tv": "Apple TV",
            "apple": "Apple TV",
            "plex": "Plex",
            "cable": "Cable TV",
            "cable tv": "Cable TV",
        }
        resolved = app_map.get(app_clean, app_name.title())

        self._state["current_app"] = resolved
        self._state["screen_mode"] = "app"
        self._state["media_title"] = f"{resolved} App"

        if self._ha_enabled:
            try:
                self._ha_post("media_player/select_source", {"entity_id": entity_id, "source": resolved})
            except Exception as exc:
                log.warning("HA select_source failed: %s", exc)

        return f"Opening {resolved}."

    def _switch_input(self, source_raw: str, entity_id: str) -> str:
        s_clean = str(source_raw).lower().strip()
        input_map = {
            "1": "HDMI 1",
            "hdmi1": "HDMI 1",
            "hdmi 1": "HDMI 1",
            "2": "HDMI 2",
            "hdmi2": "HDMI 2",
            "hdmi 2": "HDMI 2",
            "3": "HDMI 3",
            "hdmi3": "HDMI 3",
            "hdmi 3": "HDMI 3",
            "cable": "Cable TV",
            "cable tv": "Cable TV",
            "satellite": "Satellite TV",
            "game": "Game Console",
            "game console": "Game Console",
            "playstation": "PlayStation 5",
            "xbox": "Xbox Series X",
            "tv": "TV Tuner",
        }
        resolved = input_map.get(s_clean, source_raw.upper())
        self._state["current_input"] = resolved
        self._state["current_app"] = f"Input: {resolved}"
        self._state["screen_mode"] = "input"

        if self._ha_enabled:
            try:
                self._ha_post("media_player/select_source", {"entity_id": entity_id, "source": resolved})
            except Exception:
                pass

        return f"Switching to {resolved}."

    def _tune_channel(self, query: str) -> str:
        ch = find_channel(query)
        if ch:
            self._state["channel"] = ch["number"]
            self._state["channel_name"] = ch["name"]
            self._state["channel_logo"] = ch.get("logo", "📺")
            self._state["channel_genre"] = ch.get("stream_genre", ch.get("category", "Live TV"))
            self._state["current_app"] = "Live TV"
            self._state["screen_mode"] = "channel"
            self._state["media_title"] = f"Channel {ch['number']}: {ch['name']}"
            return f"Tuning to {ch['name']}."
        else:
            return f"Could not find channel '{query}'. Available channels: 1 (BBC), 2 (CNN), 3 (ESPN), 4 (Nat Geo), 5 (HBO), 6 (Discovery)."

    def _change_channel_delta(self, delta: int) -> str:
        channels = get_channels()
        if not channels:
            return "No channels configured."
        cur_num = self._state["channel"]
        all_nums = [c["number"] for c in channels]
        try:
            cur_idx = all_nums.index(cur_num)
        except ValueError:
            cur_idx = 0
        new_idx = (cur_idx + delta) % len(all_nums)
        return self._tune_channel(str(all_nums[new_idx]))

    def _navigate_remote(self, direction: str) -> str:
        d = direction.lower()
        if d == "home":
            self._state["current_app"] = "Home"
            self._state["screen_mode"] = "home"
            self._state["media_title"] = "Fire TV Home"
            return "Going home."
        elif d == "back":
            if self._state["screen_mode"] != "home":
                self._state["screen_mode"] = "home"
                self._state["current_app"] = "Home"
                return "Returned to previous screen."
            return "Navigated back."
        elif d == "menu":
            return "Opened Fire TV Quick Menu."
        elif d == "select":
            return "Selected on TV screen."
        elif d in ("up", "down", "left", "right"):
            return f"Navigated TV {d.title()}."
        else:
            return f"Remote button pressed: {direction}."

    def _search_tv(self, query: str) -> str:
        self._state["screen_mode"] = "search"
        self._state["search_query"] = query
        results = search_tv_content(query)
        self._state["search_results"] = results[:4]

        if not results:
            return f"No TV results found for '{query}'."

        first = results[0]
        return f"Found '{first['title']}' on {first['platform']}."

    def _ha_post(self, service: str, body: dict):
        if not self._ha_enabled:
            return
        try:
            url = f"{self._ha_url}/api/services/{service}"
            requests.post(url, json=body, headers=self._ha_headers, timeout=self._timeout).raise_for_status()
        except Exception as exc:
            log.warning("HA post failed: %s", exc)
