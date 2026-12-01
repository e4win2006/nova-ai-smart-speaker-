"""
smart_home/registry.py
======================
Tool registry — discovers, loads, and dispatches smart home tool commands.

The AI detects intent from the user's message and calls the registry
with a tool name and command. The registry routes to the correct tool.

Tools are loaded based on the `smart_home.enabled_tools` list in config.yaml.
"""

import importlib
from typing import Dict, Optional, Any

from smart_home.base import BaseTool
from config.settings import settings
from utils.logger import get_logger

log = get_logger(__name__)

_TOOL_MODULES = {
    "lights":  "smart_home.tools.lights",
    "fan":     "smart_home.tools.fan",
    "plugs":   "smart_home.tools.plugs",
    "tv":      "smart_home.tools.tv",
    "sensors": "smart_home.tools.sensors",
    "custom":  "smart_home.tools.custom",
    "music":   "smart_home.tools.music",
    "news":    "smart_home.tools.news",
}


class ToolRegistry:
    """Loads and routes commands to registered smart home tools."""

    def __init__(self):
        self._tools: Dict[str, BaseTool] = {}
        self._load_enabled_tools()

    def _load_enabled_tools(self):
        """Import and instantiate each enabled tool module."""
        enabled = settings.smart_home.enabled_tools
        for tool_name in enabled:
            module_path = _TOOL_MODULES.get(tool_name)
            if not module_path:
                log.warning("Unknown tool '%s' in enabled_tools - skipping", tool_name)
                continue
            try:
                module = importlib.import_module(module_path)
                # Each tool module exposes a class named Tool
                tool_cls = getattr(module, "Tool")
                tool_instance: BaseTool = tool_cls()
                self._tools[tool_instance.name] = tool_instance
                log.info("Loaded smart home tool: %s", tool_instance.name)
            except Exception as exc:
                log.warning("Could not load tool '%s': %s", tool_name, exc)

    def execute(
        self,
        tool_name: str,
        command: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Dispatch a command to the named tool.

        Returns a human-readable result string.
        """
        tool = self._tools.get(tool_name)
        if not tool:
            available = ", ".join(self._tools.keys()) or "none"
            log.warning("Tool '%s' not found. Available: %s", tool_name, available)
            return f"Sorry, the '{tool_name}' tool is not available."

        log.info("Executing tool: %s -> command=%s params=%s", tool_name, command, params)
        try:
            return tool.execute(command, params or {})
        except Exception as exc:
            log.error("Tool '%s' raised an exception: %s", tool_name, exc)
            return f"Something went wrong while controlling {tool_name}."

    def get_tool(self, tool_name: str) -> Optional[BaseTool]:
        """Return the tool instance for a given tool name, or None if not loaded."""
        return self._tools.get(tool_name)

    def list_tools(self) -> Dict[str, str]:
        """Return a dict of {tool_name: description} for all loaded tools."""
        return {name: tool.description for name, tool in self._tools.items()}

    def get_tool_descriptions_for_prompt(self) -> str:
        """
        Return a formatted string listing all tools for inclusion in
        the AI system prompt.
        """
        if not self._tools:
            return ""
        lines = ["Available smart home tools you can control:"]
        for name, tool in self._tools.items():
            lines.append(f"  - {name}: {tool.description}")
            if tool.examples:
                lines.append(f"    Examples: {', '.join(tool.examples[:2])}")
        return "\n".join(lines)
