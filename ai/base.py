"""
ai/base.py
==========
Abstract base class for AI backend providers.
"""

from abc import ABC, abstractmethod
from typing import Optional
from ai.context import ConversationContext


class BaseAI(ABC):
    """Base interface for all AI chat providers."""

    @abstractmethod
    def chat(self, user_message: str, context: ConversationContext) -> Optional[str]:
        """
        Send a message to the AI with conversation history.

        Args:
            user_message: The user's transcribed speech.
            context: Conversation context manager holding history.

        Returns:
            AI response text, or None on failure.
        """
        ...

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}>"
