"""Servicio de exportacion: selecciona el exportador segun el formato.

Ademas de renderizar bajo demanda para las descargas, escribe los exports
derivados junto al documento de la biblioteca (`professor.md`, `full.md`...).
Son regenerables: la fuente de verdad sigue siendo `transcription.json`.
"""

from __future__ import annotations

from pathlib import Path

from app.core.exceptions import ExportFormatError
from app.core.logging import get_logger
from app.models.transcription import Transcription, TranscriptView
from app.services.export.base import ExportFormat, TranscriptionExporter
from app.services.export.exporters import (
    JsonExporter,
    MarkdownExporter,
    SrtExporter,
    TxtExporter,
    VttExporter,
)
from app.services.storage.atomic import write_text_atomic

logger = get_logger(__name__)

#: Formatos que se materializan en disco al guardar una clase.
_STORED_FORMATS: tuple[ExportFormat, ...] = (
    ExportFormat.MD,
    ExportFormat.TXT,
    ExportFormat.SRT,
    ExportFormat.VTT,
)


class ExportService:
    """Registro de exportadores disponibles."""

    def __init__(self, exporters: list[TranscriptionExporter] | None = None) -> None:
        default: list[TranscriptionExporter] = [
            TxtExporter(),
            MarkdownExporter(),
            JsonExporter(),
            SrtExporter(),
            VttExporter(),
        ]
        self._exporters = {exporter.format: exporter for exporter in (exporters or default)}

    @property
    def available_formats(self) -> list[str]:
        return [fmt.value for fmt in self._exporters]

    def get(self, export_format: ExportFormat | str) -> TranscriptionExporter:
        try:
            key = ExportFormat(str(export_format).lower().lstrip("."))
        except ValueError as exc:
            raise ExportFormatError(
                f"Formato de exportacion no soportado: '{export_format}'.",
                detail=f"Formatos disponibles: {', '.join(self.available_formats)}.",
            ) from exc

        exporter = self._exporters.get(key)
        if exporter is None:  # pragma: no cover - registro incompleto
            raise ExportFormatError(f"No hay exportador registrado para '{key.value}'.")
        return exporter

    @staticmethod
    def parse_view(view: str | None) -> TranscriptView:
        if not view:
            return TranscriptView.PRIMARY
        try:
            return TranscriptView(view.lower())
        except ValueError as exc:
            raise ExportFormatError(
                f"Vista no soportada: '{view}'.",
                detail="Vistas disponibles: primary, professor, full.",
            ) from exc

    def render(
        self,
        transcription: Transcription,
        export_format: ExportFormat | str,
        view: TranscriptView | str | None = TranscriptView.PRIMARY,
    ) -> tuple[str, str, str]:
        """Devuelve `(contenido, media_type, nombre_de_archivo)`."""
        resolved_view = view if isinstance(view, TranscriptView) else self.parse_view(view)
        exporter = self.get(export_format)
        return (
            exporter.render(transcription, resolved_view),
            exporter.media_type,
            exporter.filename_for(transcription, resolved_view),
        )

    def write_exports(self, transcription: Transcription, directory: Path) -> list[Path]:
        """Escribe `full.*` siempre y `professor.*` cuando existe esa vista."""
        directory.mkdir(parents=True, exist_ok=True)
        views: list[tuple[str, TranscriptView]] = [("full", TranscriptView.FULL)]
        if transcription.has_professor_view:
            views.append(("professor", TranscriptView.PROFESSOR))

        written: list[Path] = []
        for stem, view in views:
            for fmt in _STORED_FORMATS:
                target = directory / f"{stem}.{fmt.value}"
                write_text_atomic(target, self._exporters[fmt].render(transcription, view))
                written.append(target)
        logger.info(
            "Exports escritos en %s: %s", directory.name, ", ".join(p.name for p in written)
        )
        return written
