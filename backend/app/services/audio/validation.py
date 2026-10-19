"""Validaciones del archivo multimedia recibido por la API."""

from __future__ import annotations

from app.core.config import Settings
from app.core.exceptions import FileTooLargeError, UnsupportedMediaTypeError
from app.utils.files import get_extension, human_size


class MediaValidator:
    """Comprueba extension y tamano antes de tocar el disco o FFmpeg."""

    def __init__(self, settings: Settings) -> None:
        self._allowed = tuple(settings.allowed_extensions)
        self._max_bytes = settings.max_upload_size_bytes
        self._max_mb = settings.max_upload_size_mb

    @property
    def allowed_extensions(self) -> tuple[str, ...]:
        return self._allowed

    def validate_filename(self, filename: str | None) -> str:
        """Valida la extension y devuelve la extension normalizada."""
        if not filename or not filename.strip():
            raise UnsupportedMediaTypeError("El archivo no tiene nombre.")

        extension = get_extension(filename)
        if not extension:
            raise UnsupportedMediaTypeError(
                "El archivo no tiene extension.",
                detail=f"Formatos admitidos: {', '.join(self._allowed)}.",
            )
        if extension not in self._allowed:
            raise UnsupportedMediaTypeError(
                f"Formato no soportado: {extension}.",
                detail=f"Formatos admitidos: {', '.join(self._allowed)}.",
            )
        return extension

    def validate_size(self, size_bytes: int) -> None:
        """Comprueba que el archivo no supere `MAX_UPLOAD_SIZE_MB`."""
        if size_bytes <= 0:
            raise UnsupportedMediaTypeError("El archivo esta vacio.")
        if size_bytes > self._max_bytes:
            raise FileTooLargeError(
                f"El archivo supera el maximo de {self._max_mb} MB.",
                detail=f"Tamano recibido: {human_size(size_bytes)}.",
            )
