"""Modelos de dominio del chat sobre una transcripcion.

La conversacion de una clase se guarda junto a su transcripcion
(`data/transcripts/<id>/chat.json`): viaja con ella a la papelera y vuelve con
ella al restaurarla.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field


def _new_id() -> str:
    return uuid.uuid4().hex


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ChatRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class ChatMessage(BaseModel):
    """Un turno de la conversacion."""

    id: str = Field(default_factory=_new_id)
    role: ChatRole
    content: str
    created_at: datetime = Field(default_factory=_utcnow)
    #: Modelo que genero la respuesta (solo en mensajes del asistente).
    model: str | None = None
    #: La respuesta se corto (el usuario la detuvo o fallo a medias).
    interrupted: bool = False


class DigestSection(BaseModel):
    """Notas de un tramo de una clase que no cabe entera en el contexto."""

    start: float = Field(ge=0.0)
    end: float = Field(ge=0.0)
    notes: str


class ChatDigest(BaseModel):
    """Resumen por tramos de una clase larga, generado una vez y reutilizado.

    `signature` identifica la transcripcion, el modelo y el troceado con los
    que se genero: si cambia cualquiera de ellos, el resumen se rehace.
    """

    signature: str
    model: str
    total_sections: int = Field(ge=1)
    sections: list[DigestSection] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utcnow)

    @property
    def complete(self) -> bool:
        return len(self.sections) >= self.total_sections


class ChatConversation(BaseModel):
    """Documento `chat.json` de una clase."""

    schema_version: int = 1
    messages: list[ChatMessage] = Field(default_factory=list)
    digest: ChatDigest | None = None


class ChatIssue(StrEnum):
    """Por que el chat no esta disponible (contrato con el frontend)."""

    DISABLED = "disabled"
    UNREACHABLE = "unreachable"
    MODEL_MISSING = "model_missing"


class ChatStatus(BaseModel):
    """Estado del modelo de lenguaje local."""

    enabled: bool
    available: bool
    provider: str
    base_url: str
    model: str
    model_installed: bool = False
    installed_models: list[str] = Field(default_factory=list)
    issue: ChatIssue | None = None
    detail: str | None = None
    context_tokens: int = 0
