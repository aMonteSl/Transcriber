"""Chat sobre la transcripcion de una clase (modelo de lenguaje local)."""

from app.services.chat.base import ChatProvider, PromptMessage, ProviderStatus
from app.services.chat.ollama import OllamaChatProvider
from app.services.chat.service import ChatService, PreparedQuestion
from app.services.chat.store import ChatStore

__all__ = [
    "ChatProvider",
    "ChatService",
    "ChatStore",
    "OllamaChatProvider",
    "PreparedQuestion",
    "PromptMessage",
    "ProviderStatus",
]
