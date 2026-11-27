"""Contrato de los limpiadores por formato.

Cada formato sabe donde vive su texto y sus metadatos; todos comparten el mismo
nucleo de limpieza (`text.clean_text`). Un limpiador recibe los bytes del
documento y devuelve otros bytes mas lo que ha encontrado: nunca toca el disco.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from app.models.sanitize import CleanResult, SanitizeOptions

#: Tipo MIME por extension, para la cabecera de la descarga.
MEDIA_TYPES: dict[str, str] = {
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".json": "application/json",
    ".srt": "text/plain; charset=utf-8",
    ".vtt": "text/vtt",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".odp": "application/vnd.oasis.opendocument.presentation",
    ".ods": "application/vnd.oasis.opendocument.spreadsheet",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
}


def media_type_for(extension: str) -> str:
    """Tipo MIME de la extension; `application/octet-stream` si no se conoce."""
    return MEDIA_TYPES.get(extension.lower(), "application/octet-stream")


class DocumentCleaner(ABC):
    """Limpiador de una familia de formatos."""

    #: Extensiones que atiende, en minusculas y con punto.
    extensions: tuple[str, ...] = ()

    @abstractmethod
    def clean(self, data: bytes, options: SanitizeOptions) -> CleanResult:
        """Devuelve el documento limpio y lo que se ha encontrado en el.

        Debe ser capaz de trabajar con las opciones todas apagadas: en ese caso
        devuelve el documento igual y solo informa.
        """
