"""smart_home/tools/fan.py — Fan speed control via Home Assistant."""

import requests
from typing import Any, Dict, Optional
from smart_home.base import BaseTool
from config.settings import settings
from utils.logger import get_logger

log = get_logger(__name__)


class Tool(BaseTool):
    name = "fan"
    description = "Control smart fans — turn on/off, set speed"
    examples = ["Turn on the bedroom fan", "Set the fan to medium speed", "Turn off the fan"]

    def __init__(self):
        ha_cfg = settings.smart_home.home_assistant
        self._ha_enabled = ha_cfg.enabled and bool(ha_cfg.url) and bool(ha_cfg.token)
        if self._ha_enabled:
            self._ha_url = ha_cfg.url.rstrip("/")
            self._ha_headers = {"Authorization": f"Bearer {ha_cfg.token}", "Content-Type": "application/json"}
            self._timeout = ha_cfg.timeout_sec

    def execute(self, command: str, params: Optional[Dict[str, Any]] = None) -> str:
        params = params or {}
        cmd = command.lower()
        entity_id = params.get("entity_id", "fan.bedroom_fan")

        if not self._ha_enabled:
            speed = params.get("speed")
            speed_str = f" at {speed} speed" if speed else ""
            device = params.get("device", "fan")
            if cmd in ("turn_on", "on"):
                return f"Demo: {device} turned on{speed_str}."
            elif cmd in ("turn_off", "off"):
                return f"Demo: {device} turned off."
            elif cmd == "toggle":
                return f"Demo: {device} toggled."
            elif "speed" in cmd:
                return f"Demo: {device} speed set to {speed}."
            return f"Demo: fan command '{cmd}' acknowledged."

        try:
            if cmd in ("turn_on", "on"):
                speed = params.get("speed")  # low | medium | high
                body = {"entity_id": entity_id}
                if speed:
                    body["percentage"] = {"low": 33, "medium": 66, "high": 100}.get(speed.lower(), 66)
                self._ha_post("fan/turn_on", body)
                return f"Fan turned on{' at ' + speed + ' speed' if speed else ''}."
            elif cmd in ("turn_off", "off"):
                self._ha_post("fan/turn_off", {"entity_id": entity_id})
                return "Fan turned off."
            elif cmd == "toggle":
                self._ha_post("fan/toggle", {"entity_id": entity_id})
                return "Fan toggled."
            else:
                return f"Unknown fan command: {command}"
        except requests.RequestException as exc:
            log.error("Fan HA request failed: %s", exc)
            return "Sorry, I couldn't control the fan."

    def _ha_post(self, service: str, body: dict):
        url = f"{self._ha_url}/api/services/{service}"
        requests.post(url, json=body, headers=self._ha_headers, timeout=self._timeout).raise_for_status()
