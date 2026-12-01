"""
smart_home/tools/custom.py
==========================
User-defined custom commands. Add your own command functions here.

HOW TO ADD A CUSTOM COMMAND:
  1. Add a new entry to CUSTOM_COMMANDS below.
  2. The key is the command name (used by AI intent detection).
  3. The value is a function that takes params dict and returns a string.

EXAMPLE:
  def my_command(params):
      return "My custom command executed!"

  CUSTOM_COMMANDS = {
      "my_command": my_command,
  }

SECURITY: Never call os.system() or subprocess with user-controlled input.
Use smart_home.executor.run_allowed_command() for any system calls.
"""

from typing import Any, Callable, Dict, Optional
from smart_home.base import BaseTool
from utils.logger import get_logger

log = get_logger(__name__)


# ── Define your custom commands here ──────────────────────────────────────

def _tell_a_joke(params: Dict) -> str:
    """Example custom command."""
    jokes = [
        "Why don't scientists trust atoms? Because they make up everything!",
        "I told my computer I needed a break. Now it won't stop sending me KitKat ads.",
        "Why did the robot go on vacation? It needed to recharge its batteries.",
    ]
    import random
    return random.choice(jokes)


def _what_time_is_it(params: Dict) -> str:
    """Tell the current time."""
    import datetime
    now = datetime.datetime.now()
    return f"It's {now.strftime('%I:%M %p')}."


def _what_is_the_date(params: Dict) -> str:
    """Tell today's date."""
    import datetime
    today = datetime.date.today()
    return f"Today is {today.strftime('%A, %B %d, %Y')}."


# Register your custom commands here:
CUSTOM_COMMANDS: Dict[str, Callable[[Dict], str]] = {
    "tell_joke":   _tell_a_joke,
    "what_time":   _what_time_is_it,
    "what_date":   _what_is_the_date,
    # Add more custom commands here:
    # "my_command": my_function,
}

# ── Tool class ─────────────────────────────────────────────────────────────

class Tool(BaseTool):
    name = "custom"
    description = "User-defined custom commands and automations"
    examples = [
        "Tell me a joke",
        "What time is it?",
        "What's the date?",
    ]

    def execute(self, command: str, params: Optional[Dict[str, Any]] = None) -> str:
        params = params or {}
        func = CUSTOM_COMMANDS.get(command)
        if func is None:
            available = ", ".join(CUSTOM_COMMANDS.keys())
            log.warning("Unknown custom command: '%s'. Available: %s", command, available)
            return f"I don't know the custom command '{command}'."
        try:
            return func(params)
        except Exception as exc:
            log.error("Custom command '%s' failed: %s", command, exc)
            return f"Sorry, the custom command failed."
