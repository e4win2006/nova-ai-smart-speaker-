"""ai/__init__.py — Factory to get the configured AI provider."""

from config.settings import settings
from utils.logger import get_logger

log = get_logger(__name__)


def get_ai():
    """Return the configured AI provider instance."""
    provider = settings.ai.provider.lower()
    log.info("Initialising AI provider: %s", provider)

    if provider == "gemini":
        from ai.gemini_ai import GeminiAI
        return GeminiAI()
    elif provider == "openai":
        from ai.openai_ai import OpenAIAI
        return OpenAIAI()
    elif provider == "groq":
        from ai.groq_ai import GroqAI
        return GroqAI()
    elif provider == "local":
        from ai.local_ai import LocalAI
        return LocalAI()
    else:
        raise ValueError(
            f"Unknown AI provider: '{provider}'. Choose gemini, openai, groq, or local."
        )
