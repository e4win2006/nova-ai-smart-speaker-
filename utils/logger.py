"""
utils/logger.py
===============
Structured logger for Nova. Scrubs API keys and sensitive data from
all log output so secrets never appear in log files.
"""

import logging
import os
import re
import sys
from logging.handlers import RotatingFileHandler

from config.settings import settings

# ── Patterns that should NEVER appear in logs ──────────────────────────────
_SCRUB_PATTERNS = [
    # Generic API key patterns
    re.compile(r"(sk-[A-Za-z0-9]{20,})", re.IGNORECASE),
    re.compile(r"(gsk_[A-Za-z0-9]{20,})", re.IGNORECASE),
    re.compile(r"(AIza[A-Za-z0-9\-_]{35})", re.IGNORECASE),
    re.compile(r"([A-Za-z0-9+/]{40,}={0,2})", re.IGNORECASE),  # base64-ish tokens
    # Bearer tokens in headers
    re.compile(r"(Bearer\s+)[^\s]+", re.IGNORECASE),
]
_REPLACEMENT = "[REDACTED]"


def _scrub(text: str) -> str:
    """Remove sensitive patterns from a string."""
    for pattern in _SCRUB_PATTERNS:
        text = pattern.sub(_REPLACEMENT, text)
    return text


class _ScrubFilter(logging.Filter):
    """Logging filter that redacts secrets from every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = _scrub(str(record.msg))
        if record.args:
            if isinstance(record.args, dict):
                # Only scrub string values; leave ints/floats alone
                record.args = {
                    k: (_scrub(v) if isinstance(v, str) else v)
                    for k, v in record.args.items()
                }
            elif isinstance(record.args, (list, tuple)):
                record.args = tuple(
                    (_scrub(a) if isinstance(a, str) else a)
                    for a in record.args
                )
        return True


def get_logger(name: str) -> logging.Logger:
    """
    Get a logger with the given name. Automatically attaches scrubbing
    filter and configured handlers on first call.
    """
    logger = logging.getLogger(name)

    # Don't add handlers if already set up by a parent logger
    if logger.handlers:
        return logger

    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    logger.setLevel(level)
    logger.addFilter(_ScrubFilter())

    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console handler — reconfigure stdout to utf-8 if supported on Windows
    reconf = getattr(sys.stdout, "reconfigure", None)
    if callable(reconf):
        try:
            reconf(encoding="utf-8", errors="replace")
        except Exception:
            pass

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    console_handler.addFilter(_ScrubFilter())
    logger.addHandler(console_handler)

    # File handler — rotating 5 MB × 3 files (UTF-8 encoded)
    log_dir = os.path.join(os.path.dirname(__file__), "..", "logs")
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, "nova.log")
    file_handler = RotatingFileHandler(
        log_path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(_ScrubFilter())
    logger.addHandler(file_handler)

    # Prevent propagation to root logger to avoid duplicate messages
    logger.propagate = False

    return logger
