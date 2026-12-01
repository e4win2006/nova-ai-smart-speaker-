"""smart_home/tools/plugs.py — Smart plug control via Home Assistant."""

import requests
from typing import Any, Dict, Optional
from smart_home.base import BaseTool
from config.settings import settings
from utils.logger import get_logger

log = get_logger(__name__)


class Tool(BaseTool):
    name = "plugs"
    description = "Control smart plugs — turn on/off any plugged-in device"
    examples = ["Turn on the coffee maker", "Turn off the desk lamp plug"]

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
        entity_id = params.get("entity_id", "switch.plug")
        name = params.get("name", "the plug")

        if not self._ha_enabled:
            return f"Demo: {name} plug '{cmd}' acknowledged."

        try:
            if cmd in ("turn_on", "on"):
                self._ha_post("switch/turn_on", {"entity_id": entity_id})
                return f"{name.capitalize()} turned on."
            elif cmd in ("turn_off", "off"):
                self._ha_post("switch/turn_off", {"entity_id": entity_id})
                return f"{name.capitalize()} turned off."
            elif cmd == "toggle":
                self._ha_post("switch/toggle", {"entity_id": entity_id})
                return f"{name.capitalize()} toggled."
            else:
                return f"Unknown plug command: {command}"
        except requests.RequestException as exc:
            log.error("Plug HA request failed: %s", exc)
            return "Sorry, I couldn't control the plug."

    def _ha_post(self, service: str, body: dict):
        url = f"{self._ha_url}/api/services/{service}"
        requests.post(url, json=body, headers=self._ha_headers, timeout=self._timeout).raise_for_status()
