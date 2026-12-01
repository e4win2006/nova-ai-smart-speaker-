"""
ai/gemini_ai.py
===============
AI provider using Google Gemini.
Supports ultra-fast direct HTTP REST API with connection pooling,
and graceful fallback to google-generativeai SDK.
"""

from typing import Any, Dict, List, Optional
import requests

from ai.base import BaseAI
from ai.context import ConversationContext
from config.settings import settings
from utils.logger import get_logger
from utils.retry import with_retry

log = get_logger(__name__)

try:
    import google.generativeai as genai  # type: ignore
    _GEMINI_SDK_AVAILABLE = True
except ImportError:
    genai = None  # type: ignore
    _GEMINI_SDK_AVAILABLE = False


class GeminiAI(BaseAI):
    """Google Gemini AI provider."""

    def __init__(self):
        api_key = settings.ai.gemini_api_key
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is not set in .env")

        self._api_key = api_key
        self._cfg = settings.ai.gemini
        self._model_name = getattr(self._cfg, "model", "gemini-3.6-flash") or "gemini-3.6-flash"
        self._session = requests.Session()
        self._api_url = f"https://generativelanguage.googleapis.com/v1beta/models/{self._model_name}:generateContent?key={self._api_key}"

        # Initialize SDK as optional fallback
        self._sdk_model = None
        if _GEMINI_SDK_AVAILABLE and genai:
            try:
                genai.configure(api_key=api_key)
                self._sdk_model = genai.GenerativeModel(
                    model_name=self._model_name,
                    system_instruction=settings.ai.system_prompt.strip() or None,
                    generation_config=genai.GenerationConfig(
                        max_output_tokens=self._cfg.max_tokens,
                        temperature=self._cfg.temperature,
                    ),
                )
            except Exception as e:
                log.warning("Gemini SDK init note: %s", e)

        log.info("Gemini AI initialized (model=%s, fast_rest=True)", self._model_name)

    @with_retry(
        max_attempts=settings.reliability.api_max_retries,
        delay_sec=settings.reliability.api_retry_delay_sec,
        exceptions=(Exception,),
    )
    def chat(self, user_message: str, context: ConversationContext) -> Optional[str]:
        """Send a message to Gemini using conversation history."""
        # 1. Try ultra-fast direct REST API
        try:
            history: List[Dict] = context.get_gemini_history()
            contents = list(history)
            contents.append({"role": "user", "parts": [{"text": user_message}]})

            payload: Dict[str, Any] = {
                "contents": contents,
                "generationConfig": {
                    "maxOutputTokens": self._cfg.max_tokens,
                    "temperature": self._cfg.temperature,
                }
            }

            sys_prompt = settings.ai.system_prompt.strip()
            if sys_prompt:
                payload["systemInstruction"] = {"parts": [{"text": sys_prompt}]}

            resp = self._session.post(
                self._api_url,
                json=payload,
                timeout=settings.reliability.api_timeout_sec,
            )

            if resp.status_code == 200:
                data = resp.json()
                candidates = data.get("candidates", [])
                if candidates:
                    parts = candidates[0].get("content", {}).get("parts", [])
                    if parts and "text" in parts[0]:
                        reply = parts[0]["text"].strip()
                        if reply:
                            context.add_user(user_message)
                            context.add_assistant(reply)
                            log.info("Gemini REST response (%d chars)", len(reply))
                            return reply

            log.warning("Gemini REST returned status %d: %s", resp.status_code, resp.text[:120])
        except Exception as rest_exc:
            log.warning("Gemini REST attempt failed (%s), falling back to SDK...", rest_exc)

        # 2. Fallback to SDK if available
        if self._sdk_model:
            try:
                history = context.get_gemini_history()
                chat_session = self._sdk_model.start_chat(history=history)
                context.add_user(user_message)
                response = chat_session.send_message(user_message)
                raw_text = response.text
                reply = raw_text.strip() if raw_text else ""
                if reply:
                    context.add_assistant(reply)
                    log.info("Gemini SDK response (%d chars)", len(reply))
                    return reply
                context.rollback_last_user()
                return None
            except Exception as sdk_exc:
                context.rollback_last_user()
                log.error("Gemini SDK fallback also failed: %s", sdk_exc)
                raise sdk_exc

        return None
