"""Contrato de exportacion de transcripciones."""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import StrEnum
from pathlib import Path

from app.models.transcription import Transcription, TranscriptView
from app.utils.files import sanitize_filename


class ExportFormat(StrEnum):
    """Formatos de exportacion soportados."""

    TXT = "txt"
    MD = "md"
    JSON = "json"
    SRT = "srt"
    VTT = "vtt"


class TranscriptionExporter(ABC):
    """Convierte una vista de la `Transcription` en texto listo para descargar."""

    format: ExportFormat
    media_type: str = "text/plain; charset=utf-8"

    @abstractmethod
    def render(
        self, transcription: Transcription, view: TranscriptView = TranscriptView.PRIMARY
    ) -> str:
        """Devuelve el contenido del archivo exportado para la vista indicada."""

    def filename_for(
        self, transcription: Transcription, view: TranscriptView = TranscriptView.PRIMARY
    ) -> str:
        """Nombre de descarga: `<titulo>_profesor.md`, `<titulo>_completa.md`..."""
        resolved = transcription.primary_view if view is TranscriptView.PRIMARY else view
        stem = Path(sanitize_filename(transcription.title or transcription.filename)).stem
        stem = stem or transcription.id
        suffix = "profesor" if resolved is TranscriptView.PROFESSOR else "completa"
        return f"{stem}_{suffix}.{self.format.value}"

    @staticmethod
    def resolve_view(transcription: Transcription, view: TranscriptView) -> TranscriptView:
        return transcription.primary_view if view is TranscriptView.PRIMARY else view
