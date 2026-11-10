"""Esquemas de la API del chat sobre una transcripcion."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from app.models.chat import ChatMessage, ChatStatus


class ChatStatusResponse(ChatStatus):
    """Estado del modelo de lenguaje local (Ollama)."""


class ChatConversationResponse(BaseModel):
    """Conversacion guardada de una clase."""

    messages: list[ChatMessage]


class ChatRequest(BaseModel):
    """Pregunta sobre la clase."""

    message: str = Field(min_length=1, max_length=4000)

    @field_validator("message")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("La pregunta esta vacia.")
        return cleaned
