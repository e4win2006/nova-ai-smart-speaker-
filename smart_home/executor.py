"""
smart_home/executor.py
======================
Safe command executor for smart home actions.

IMPORTANT SECURITY NOTE:
Nova NEVER executes arbitrary shell commands from voice input.
All commands are explicitly whitelisted. This module is the enforcement
point — nothing runs unless it is in the ALLOWED_COMMANDS whitelist.
"""

import subprocess
from typing import List, Optional

from utils.logger import get_logger

log = get_logger(__name__)

# ── Whitelist of allowed system commands ───────────────────────────────────
# Only safe, non-destructive commands are permitted.
# Add new entries only after careful review.
ALLOWED_COMMANDS = {
    # Wake/sleep displays
    "display_on":   ["vcgencmd", "display_power", "1"],
    "display_off":  ["vcgencmd", "display_power", "0"],
    # Volume control via ALSA
    "volume_up":    ["amixer", "-q", "sset", "Master", "5%+"],
    "volume_down":  ["amixer", "-q", "sset", "Master", "5%-"],
    "volume_mute":  ["amixer", "-q", "sset", "Master", "mute"],
    "volume_unmute":["amixer", "-q", "sset", "Master", "unmute"],
    # IR blaster (lirc)
    "tv_power":     ["irsend", "SEND_ONCE", "TV", "KEY_POWER"],
    "tv_vol_up":    ["irsend", "SEND_ONCE", "TV", "KEY_VOLUMEUP"],
    "tv_vol_down":  ["irsend", "SEND_ONCE", "TV", "KEY_VOLUMEDOWN"],
    "tv_mute":      ["irsend", "SEND_ONCE", "TV", "KEY_MUTE"],
}


def run_allowed_command(command_key: str, timeout: float = 5.0) -> Optional[str]:
    """
    Execute a whitelisted system command by key name.

    Args:
        command_key: A key from ALLOWED_COMMANDS (e.g. "volume_up").
        timeout:     Max seconds to wait for the command.

    Returns:
        stdout string on success, None on failure.

    Raises:
        ValueError if the command_key is not in the whitelist.
    """
    if command_key not in ALLOWED_COMMANDS:
        raise ValueError(
            f"Command '{command_key}' is not in the allowed command whitelist. "
            f"Refusing to execute."
        )

    cmd = ALLOWED_COMMANDS[command_key]
    log.info("Executing whitelisted command: %s", " ".join(cmd))

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if result.returncode == 0:
            return result.stdout.strip() or "Done."
        else:
            log.warning("Command '%s' exited with code %d: %s",
                        command_key, result.returncode, result.stderr.strip())
            return None
    except FileNotFoundError:
        log.warning("Command not found: %s (is it installed?)", cmd[0])
        return None
    except subprocess.TimeoutExpired:
        log.warning("Command '%s' timed out after %ds", command_key, timeout)
        return None
    except Exception as exc:
        log.error("Unexpected error running command '%s': %s", command_key, exc)
        return None
