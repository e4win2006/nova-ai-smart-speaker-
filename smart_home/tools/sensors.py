"""smart_home/tools/sensors.py — Read sensor values from Home Assistant."""

import requests
from typing import Any, Dict, Optional
from smart_home.base import BaseTool
from config.settings import settings
from utils.logger import get_logger

log = get_logger(__name__)


class Tool(BaseTool):
    name = "sensors"
    description = "Read sensor values — temperature, humidity, motion, door state"
    examples = ["What's the temperature?", "Is the front door open?", "What's the humidity?"]

    def __init__(self):
        ha_cfg = settings.smart_home.home_assistant
        self._ha_enabled = ha_cfg.enabled and bool(ha_cfg.url) and bool(ha_cfg.token)
        if self._ha_enabled:
            self._ha_url = ha_cfg.url.rstrip("/")
            self._ha_headers = {"Authorization": f"Bearer {ha_cfg.token}", "Content-Type": "application/json"}
            self._timeout = ha_cfg.timeout_sec

    def execute(self, command: str, params: Optional[Dict[str, Any]] = None) -> str:
        params = params or {}
        entity_id = params.get("entity_id", "sensor.temperature")
        sensor_name = params.get("name", "sensor")

        if not self._ha_enabled:
            return f"Demo: {sensor_name} reads 22 degrees Celsius."

        try:
            url = f"{self._ha_url}/api/states/{entity_id}"
            resp = requests.get(url, headers=self._ha_headers, timeout=self._timeout)
            resp.raise_for_status()
            data = resp.json()
            state = data.get("state", "unknown")
            unit = data.get("attributes", {}).get("unit_of_measurement", "")
            friendly_name = data.get("attributes", {}).get("friendly_name", sensor_name)
            return f"{friendly_name} is {state} {unit}."
        except requests.RequestException as exc:
            log.error("Sensor HA request failed: %s", exc)
            return "Sorry, I couldn't read the sensor."
