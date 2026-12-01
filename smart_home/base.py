"""smart_home/base.py — Abstract base class for all smart home tools."""

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional


class BaseTool(ABC):
    """
    Base class for all Nova smart home tools/skills.

    Each tool represents a category of commands Nova can execute,
    such as controlling lights, reading sensors, etc.

    Tools are discovered and loaded by the ToolRegistry.
    """

    # Unique name for this tool (used in routing)
    name: str = ""

    # Short description shown in help/debug output
    description: str = ""

    # List of example trigger phrases for this tool
    # Used for documentation only — actual routing is done by the AI
    examples: list = []

    @abstractmethod
    def execute(self, command: str, params: Optional[Dict[str, Any]] = None) -> str:
        """
        Execute a tool command and return a human-readable result string.

        Args:
            command: The specific action to perform (e.g. "turn_on", "dim").
            params: Optional dict of parameters (e.g. {"room": "living room", "brightness": 50}).

        Returns:
            A short string describing the result, suitable for reading aloud.
            On error, return an error message (don't raise).
        """
        ...

    def __repr__(self) -> str:
        return f"<Tool:{self.name}>"
