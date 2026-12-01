"""
ai/local_ai.py
==============
AI provider for local inference servers that expose an OpenAI-compatible
REST API. Compatible with:
  - LM Studio  (http://localhost:1234 by default)
  - Ollama      (http://localhost:11434/v1)
  - Jan         (http://localhost:1337/v1)
  - Any custom OpenAI-compatible endpoint

Configuration in .env:
  LOCAL_AI_BASE_URL=http://169.254.7.226:1234
  LOCAL_AI_MODEL=local-model     # or the exact model name shown in LM Studio

Install: pip install openai   (uses openai client pointed at local server)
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
    _OPENAI_CLIENT_AVAILABLE = True
except ImportError:
    OpenAI = None  # type: ignore
    _OPENAI_CLIENT_AVAILABLE = False
    log.warning("openai package not installed. Run: pip install openai")


class LocalAI(BaseAI):
    """
    OpenAI-compatible local AI server provider.
    Works with LM Studio, Ollama (with --host and /v1 endpoint), Jan, etc.
    """

    def __init__(self):
        if not _OPENAI_CLIENT_AVAILABLE:
            raise RuntimeError("openai package is not installed. Run: pip install openai")

        self._cfg = settings.ai.local
        base_url = self._cfg.base_url.rstrip("/")

        # LM Studio exposes /v1 by default; Ollama needs /v1 appended
        if not base_url.endswith("/v1"):
            base_url = base_url + "/v1"

        log.info("Local AI initialized (base_url=%s, model=%s)", base_url, self._cfg.model)

        assert OpenAI is not None, "openai package not installed"
        # api_key is required by the openai client but local servers usually
        # accept any non-empty string.
        self._client = OpenAI(
            base_url=base_url,
            api_key="local-no-key-required",
        )

    @with_retry(
        max_attempts=settings.reliability.api_max_retries,
        delay_sec=settings.reliability.api_retry_delay_sec,
        exceptions=(Exception,),
    )
    def chat(self, user_message: str, context: ConversationContext) -> Optional[str]:
        """Send a message to the local AI server and return the response."""
        context.add_user(user_message)
        messages: Any = context.get_messages()

        try:
            response = self._client.chat.completions.create(
                model=self._cfg.model,
                messages=messages,
                max_tokens=max(self._cfg.max_tokens, 512),
                temperature=self._cfg.temperature,
                timeout=max(60, settings.reliability.api_timeout_sec),
            )
            raw_content = response.choices[0].message.content
            reply = raw_content.strip() if raw_content else ""
            if "<think>" in reply:
                import re
                reply = re.sub(r"<think>.*?</think>", "", reply, flags=re.S).strip()
            if reply:
                context.add_assistant(reply)
                log.info("Local AI response (%d chars)", len(reply))
                return reply
            else:
                log.warning("Local AI returned empty response")
                return None

        except Exception as exc:
            context.rollback_last_user()
            log.error("Local AI error: %s — is the server running at %s?",
                      type(exc).__name__, self._cfg.base_url)
            raise
