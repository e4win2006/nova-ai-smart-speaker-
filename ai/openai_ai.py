"""
ai/openai_ai.py
===============
AI provider using OpenAI's Chat Completions API (GPT-4o, GPT-4o-mini, etc.).
Install: pip install openai
"""

from typing import Any, Optional

from ai.base import BaseAI
from ai.context import ConversationContext
from config.settings import settings
from utils.logger import get_logger
from utils.retry import with_retry

log = get_logger(__name__)

try:
    from openai import OpenAI  # type: ignore
    _OPENAI_AVAILABLE = True
except ImportError:
    OpenAI = None  # type: ignore
    _OPENAI_AVAILABLE = False
    log.warning("openai package not installed. Run: pip install openai")


class OpenAIAI(BaseAI):
    """OpenAI ChatGPT provider."""

    def __init__(self):
        if not _OPENAI_AVAILABLE:
            raise RuntimeError("openai package is not installed.")
        api_key = settings.ai.openai_api_key
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is not set in .env")
        assert OpenAI is not None, "openai package not installed"
        self._client = OpenAI(api_key=api_key)
        self._cfg = settings.ai.openai
        log.info("OpenAI AI initialized (model=%s)", self._cfg.model)

    @with_retry(
        max_attempts=settings.reliability.api_max_retries,
        delay_sec=settings.reliability.api_retry_delay_sec,
        exceptions=(Exception,),
    )
    def chat(self, user_message: str, context: ConversationContext) -> Optional[str]:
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
                log.info("OpenAI response (%d chars)", len(reply))
                return reply
            return None
        except Exception as exc:
            context.rollback_last_user()
            log.error("OpenAI API error: %s", type(exc).__name__)
            raise
