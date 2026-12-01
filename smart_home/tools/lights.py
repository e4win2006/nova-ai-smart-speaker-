"""
smart_home/tools/lights.py
==========================
Smart light control tool. Supports Home Assistant for maximum compatibility
with Philips Hue, LIFX, Govee, TP-Link Kasa, and any HA-integrated lights.

To use:
  1. Set HOME_ASSISTANT_URL and HOME_ASSISTANT_TOKEN in .env
  2. Set smart_home.home_assistant.enabled: true in config.yaml
  3. Use entity IDs from your HA instance (e.g. "light.living_room")
"""

import requests
from typing import Any, Dict, Optional

from smart_home.base import BaseTool
from config.settings import settings
from utils.logger import get_logger

log = get_logger(__name__)


class Tool(BaseTool):
    name = "lights"
    description = "Control smart lights — turn on/off, dim, change color"
    examples = [
        "Turn on the living room lights",
        "Dim the bedroom to 30 percent",
        "Set the kitchen lights to blue",
    ]

    def __init__(self):
        ha_cfg = settings.smart_home.home_assistant
        self._ha_enabled = ha_cfg.enabled and bool(ha_cfg.url) and bool(ha_cfg.token)
        if self._ha_enabled:
            self._ha_url = ha_cfg.url.rstrip("/")
            self._ha_headers = {
                "Authorization": f"Bearer {ha_cfg.token}",
                "Content-Type": "application/json",
            }
            self._timeout = ha_cfg.timeout_sec
            log.info("Lights tool: Home Assistant integration enabled")
        else:
            log.info("Lights tool: HA not configured — using demo mode")

    def execute(self, command: str, params: Optional[Dict[str, Any]] = None) -> str:
        params = params or {}
        cmd = command.lower()

        if not self._ha_enabled:
            return self._demo_response(cmd, params)

        entity_id = params.get("entity_id", "light.all_lights")

        try:
            if cmd in ("turn_on", "on"):
                body = {"entity_id": entity_id}
                brightness = params.get("brightness")
                if brightness is not None:
                    body["brightness_pct"] = int(brightness)
                color_name = params.get("color")
                if color_name:
                    body["color_name"] = color_name
                self._ha_call("light/turn_on", body)
                return f"Lights turned on."

            elif cmd in ("turn_off", "off"):
                self._ha_call("light/turn_off", {"entity_id": entity_id})
                return "Lights turned off."

            elif cmd == "dim":
                brightness = params.get("brightness", 30)
                self._ha_call("light/turn_on", {"entity_id": entity_id, "brightness_pct": int(brightness)})
                return f"Lights dimmed to {brightness} percent."

            elif cmd == "toggle":
                self._ha_call("light/toggle", {"entity_id": entity_id})
                return "Lights toggled."

            else:
                return f"Unknown lights command: {command}"

        except requests.RequestException as exc:
            log.error("Lights HA request failed: %s", exc)
            return "Sorry, I couldn't reach the smart home hub."

    def _ha_call(self, service: str, body: dict):
        """Call a Home Assistant service."""
        url = f"{self._ha_url}/api/services/{service}"
        resp = requests.post(url, json=body, headers=self._ha_headers, timeout=self._timeout)
        resp.raise_for_status()

    def _demo_response(self, command: str, params: dict) -> str:
        """Simulate light control when HA is not configured."""
        room = params.get("room", "the lights")
        if "on" in command:
            return f"Demo: {room} turned on."
        elif "off" in command:
            return f"Demo: {room} turned off."
        elif "dim" in command:
            return f"Demo: {room} dimmed."
        elif "brightness" in command:
            b = params.get("brightness", 50)
            return f"Demo: {room} brightness set to {b}%."
        elif "color" in command:
            c = params.get("color", "white")
            return f"Demo: {room} color set to {c}."
        return f"Demo: light command '{command}' acknowledged."
