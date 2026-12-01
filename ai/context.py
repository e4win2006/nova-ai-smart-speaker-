"""
ai/context.py
=============
In-memory conversation context manager.
Stores the rolling conversation history (user + assistant turns) and
provides it in the format expected by chat APIs.

History is kept in RAM only — nothing is written to disk unless
privacy.save_conversations = true in config.
"""

import json
import pathlib
import datetime
from typing import List, Dict
from config.settings import settings
from utils.logger import get_logger

log = get_logger(__name__)


class ConversationContext:
    """
    Manages the conversation history for a Nova session.
    Automatically trims to `max_turns` to keep API calls affordable.
    """

    def __init__(self):
        self._max_turns = settings.ai.context_max_turns
        self._history: List[Dict[str, str]] = []  # [{"role": "user"|"assistant", "content": "..."}]
        self._system_prompt = settings.ai.system_prompt.strip()

    # ── Public API ─────────────────────────────────────────────────────────

    def add_user(self, text: str):
        """Record a user message (do NOT trim yet — wait for the assistant reply)."""
        self._history.append({"role": "user", "content": text})

    def add_assistant(self, text: str):
        """Record an assistant reply, then trim to keep context bounded."""
        self._history.append({"role": "assistant", "content": text})
        self._trim()  # trim AFTER both halves of the turn are stored
        if settings.privacy.save_conversations:
            self._save_to_disk(text)

    def get_messages(self) -> List[Dict[str, str]]:
        """
        Return the full message list formatted for OpenAI-style chat APIs:
        [{"role": "system", "content": "..."}, {"role": "user", ...}, ...]
        """
        messages = []
        if self._system_prompt:
            messages.append({"role": "system", "content": self._system_prompt})
        messages.extend(self._history)
        return messages

    def get_gemini_history(self) -> List[Dict]:
        """
        Return history in Gemini's format:
        [{"role": "user"|"model", "parts": [{"text": "..."}]}, ...]
        Gemini uses "model" instead of "assistant".
        """
        result = []
        for msg in self._history:
            role = "model" if msg["role"] == "assistant" else "user"
            result.append({"role": role, "parts": [{"text": msg["content"]}]})
        return result

    def clear(self):
        """Clear conversation history (e.g. on user request or session end)."""
        self._history.clear()
        log.info("Conversation context cleared")

    def rollback_last_user(self):
        """
        Remove the last user message if the AI call failed before responding.
        Keeps history consistent — prevents orphaned user messages.
        """
        if self._history and self._history[-1]["role"] == "user":
            self._history.pop()
            log.debug("Rolled back last user message from context")

    def trim_to(self, max_turns: int):
        """
        Trim conversation history to the last `max_turns` complete exchanges.
        Used as an emergency measure when the context is too large for the API.
        """
        keep = max_turns * 2  # each turn = 1 user + 1 assistant message
        if len(self._history) > keep:
            self._history = self._history[-keep:]
            log.info("Context trimmed to last %d turns (%d messages)", max_turns, keep)

    @property
    def system_prompt(self) -> str:
        return self._system_prompt

    @system_prompt.setter
    def system_prompt(self, value: str):
        """Update the system prompt (e.g. after tools are loaded)."""
        self._system_prompt = value.strip()

    @property
    def turn_count(self) -> int:
        return len(self._history)

    # ── Internal ───────────────────────────────────────────────────────────

    def _trim(self):
        """Keep only the last max_turns * 2 messages (each turn = 2 messages)."""
        max_messages = self._max_turns * 2
        if len(self._history) > max_messages:
            self._history = self._history[-max_messages:]

    def _save_to_disk(self, assistant_text: str):
        """Append last exchange to conversation log (only if enabled)."""
        try:
            log_dir = pathlib.Path(settings.privacy.conversation_log_path).expanduser()
            log_dir.mkdir(parents=True, exist_ok=True)
            today = datetime.date.today().isoformat()
            log_file = log_dir / f"conversation_{today}.jsonl"
            with open(log_file, "a") as f:
                # Write only the last two messages (latest exchange)
                if len(self._history) >= 2:
                    f.write(json.dumps(self._history[-2]) + "\n")
                f.write(json.dumps(self._history[-1]) + "\n")
        except Exception as exc:
            log.warning("Could not save conversation to disk: %s", exc)
