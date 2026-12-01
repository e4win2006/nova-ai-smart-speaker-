"""
utils/retry.py
==============
Exponential back-off decorator and helper for resilient API calls.
"""

import time
import functools
from typing import Callable, Tuple, Type

from utils.logger import get_logger

log = get_logger(__name__)


def with_retry(
    max_attempts: int = 3,
    delay_sec: float = 2.0,
    backoff_factor: float = 2.0,
    exceptions: Tuple[Type[Exception], ...] = (Exception,),
):
    """
    Decorator: retry a function on failure with exponential back-off.

    Usage:
        @with_retry(max_attempts=3, delay_sec=1.5, exceptions=(TimeoutError,))
        def call_api():
            ...
    """
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            attempt = 0
            wait = delay_sec
            while attempt < max_attempts:
                try:
                    return func(*args, **kwargs)
                except exceptions as exc:
                    attempt += 1
                    if attempt >= max_attempts:
                        log.error(
                            "All %d attempts failed for %s: %s",
                            max_attempts, func.__name__, type(exc).__name__,
                        )
                        raise
                    log.warning(
                        "%s failed (attempt %d/%d): %s - retrying in %.1fs",
                        func.__name__, attempt, max_attempts, type(exc).__name__, wait,
                    )
                    time.sleep(wait)
                    wait *= backoff_factor
        return wrapper
    return decorator


def safe_call(func: Callable, *args, default=None, **kwargs):
    """
    Call a function and return `default` on any exception, logging the error.
    Useful for non-critical operations that must not crash the pipeline.
    """
    try:
        return func(*args, **kwargs)
    except Exception as exc:
        log.warning("safe_call: %s raised %s - returning default", func.__name__, type(exc).__name__)
        return default
