"""
ai/groq_ai.py
=============
AI provider using Groq's ultra-fast inference API.
Groq uses LPU (Language Processing Unit) hardware to deliver extremely
low latency — ideal for real-time voice assistants.

Free tier: 14,400 requests/day at time of writing.
Models available: llama-3.3-70b-versatile, mixtral-8x7b, gemma2-9b-it

Install: pip install groq
"""

from typing import Any, Optional

from ai.base import BaseAI
from ai.context import ConversationContext
from config.settings import settings
from utils.logger import get_logger
from utils.retry import with_retry

log = get_logger(__name__)

try:
    from groq import Groq  # type: ignore
    _GROQ_AVAILABLE = True
except ImportError:
    Groq = None  # type: ignore
    _GROQ_AVAILABLE = False
    log.warning("groq package not installed. Run: pip install groq")


class GroqAI(BaseAI):
    """
    Groq LPU-accelerated AI provider.
    Uses the OpenAI-compatible Groq API.
    """

    def __init__(self):
        if not _GROQ_AVAILABLE:
            raise RuntimeError("groq package is not installed. Run: pip install groq")

        api_key = settings.ai.groq_api_key
        if not api_key:
            raise RuntimeError("GROQ_API_KEY is not set in .env")

        assert Groq is not None, "groq package not installed"
        self._client = Groq(api_key=api_key)
        self._cfg = settings.ai.groq
        log.info("Groq AI initialized (model=%s)", self._cfg.model)

    @with_retry(
        max_attempts=settings.reliability.api_max_retries,
        delay_sec=settings.reliability.api_retry_delay_sec,
        exceptions=(Exception,),
    )
    def chat(self, user_message: str, context: ConversationContext) -> Optional[str]:
        """Send a message to Groq and return the AI response."""
        context.add_user(user_message)
        messages: Any = context.get_messages()

        try:
            response = self._client.chat.completions.create(
                model=self._cfg.model,
                messages=messages,
                max_tokens=self._cfg.max_tokens,
                temperature=self._cfg.temperature,
                timeout=settings.reliability.api_timeout_sec,
            )
            raw_content = response.choices[0].message.content
            reply = raw_content.strip() if raw_content else ""
            if reply:
                context.add_assistant(reply)
                log.info("Groq response (%d chars, model=%s)", len(reply), self._cfg.model)
                return reply
            else:
                log.warning("Groq returned empty response")
                return None

        except Exception as exc:
            # If request is too large (413), trim context to last 3 turns and retry once
            exc_str = str(exc).lower()
            if "413" in exc_str or "request_too_large" in exc_str or "too large" in exc_str:
                log.warning("Groq 413: context too large — trimming context and retrying.")
                context.rollback_last_user()
                for keep_turns in (2, 0):
                    if keep_turns == 0:
                        context.clear()
                    else:
                        context.trim_to(keep_turns)
                    context.add_user(user_message)
                    try:
                        retry_messages: Any = context.get_messages()
                        response = self._client.chat.completions.create(
                            model=self._cfg.model,
                            messages=retry_messages,
                            max_tokens=self._cfg.max_tokens,
                            temperature=self._cfg.temperature,
                            timeout=settings.reliability.api_timeout_sec,
                        )
                        raw_content = response.choices[0].message.content
                        reply = raw_content.strip() if raw_content else ""
                        if reply:
                            context.add_assistant(reply)
                            log.info("Groq 413 recovery succeeded (%d chars, keep_turns=%d)", len(reply), keep_turns)
                            return reply
                    except Exception as retry_exc:
                        context.rollback_last_user()
                        log.warning("Groq retry with %d turns failed: %s", keep_turns, retry_exc)
                        if keep_turns == 0:
                            raise retry_exc
            # Roll back the user message so history stays consistent
            context.rollback_last_user()
            log.error("Groq API error: %s", type(exc).__name__)
            raise

