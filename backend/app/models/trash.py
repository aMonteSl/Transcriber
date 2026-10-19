"""Entradas de la papelera.

Lo que se borra desde la aplicacion no se destruye: se mueve a `data/trash/`
junto con una ficha (`manifest.json`) que dice que era, de donde salio y
cuando se borro. Con eso se puede restaurar o purgar sin adivinar nada.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum

from pydantic import BaseModel, Field


class TrashKind(StrEnum):
    """Que clase de cosa contiene la entrada."""

    TRANSCRIPTION = "transcription"
    SUBJECT = "subject"


class TrashEntry(BaseModel):
    """Ficha de una entrada de la papelera (`data/trash/<entry_id>/manifest.json`)."""

    version: int = 1
    entry_id: str
    kind: TrashKind
    #: Identificador original (de la transcripcion o de la asignatura).
    id: str
    #: Titulo de la clase o nombre de la asignatura, para reconocerla en la lista.
    title: str
    subject: str | None = None
    deleted_at: datetime
    #: Comun a todas las entradas de un borrado en cascada (asignatura + clases).
    batch_id: str | None = None
    #: Subcarpetas con contenido dentro de la entrada: `audio`, `transcripts`, `subject`.
    items: list[str] = Field(default_factory=list)
    size_bytes: int = Field(default=0, ge=0)

    def expires_at(self, retention_days: int) -> datetime | None:
        """Cuando se purgara sola; None si la retencion es 0 (solo a mano)."""
        if retention_days <= 0:
            return None
        return self.deleted_at + timedelta(days=retention_days)
