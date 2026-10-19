"""Esquemas de la papelera."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.models.trash import TrashEntry


class TrashEntryResponse(BaseModel):
    """Una clase o una asignatura enviada a la papelera."""

    entry_id: str
    kind: str = Field(description="transcription | subject")
    id: str = Field(description="Identificador original de la clase o asignatura.")
    title: str
    subject: str | None = None
    deleted_at: datetime
    expires_at: datetime | None = Field(
        default=None, description="Cuando se purgara sola; null si la retencion es 0."
    )
    batch_id: str | None = Field(
        default=None, description="Comun a las entradas de un borrado en cascada."
    )
    items: list[str]
    size_bytes: int

    @classmethod
    def from_domain(cls, entry: TrashEntry, *, retention_days: int) -> TrashEntryResponse:
        return cls(
            entry_id=entry.entry_id,
            kind=entry.kind.value,
            id=entry.id,
            title=entry.title,
            subject=entry.subject,
            deleted_at=entry.deleted_at,
            expires_at=entry.expires_at(retention_days),
            batch_id=entry.batch_id,
            items=list(entry.items),
            size_bytes=entry.size_bytes,
        )


class TrashListResponse(BaseModel):
    """Respuesta de `GET /api/v1/trash`."""

    entries: list[TrashEntryResponse]
    retention_days: int = Field(description="Dias hasta la purga automatica (0 = nunca).")
