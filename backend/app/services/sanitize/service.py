"""Servicio del limpiador: valida, elige el limpiador y devuelve el documento.

Es el unico punto de entrada del limpiador desde la API. Dos operaciones:

- `analyze`: dice que marcas tiene el documento sin modificarlo.
- `clean`: devuelve el documento limpio y el mismo informe.

Nada de esto toca el disco ni la biblioteca de clases: el documento entra como
bytes, se trabaja en memoria y se devuelve. Cuando la respuesta sale, no queda
copia de nada en el servidor.
"""

from __future__ import annotations

import io
import zipfile

from app.core.config import Settings
from app.core.exceptions import (
    CorruptDocumentError,
    DocumentTooLargeError,
    UnsupportedDocumentError,
)
from app.core.logging import get_logger
from app.models.sanitize import CleanedDocument, SanitizeOptions, SanitizeReport
from app.services.sanitize.base import DocumentCleaner, media_type_for
from app.services.sanitize.charsets import RULESET
from app.services.sanitize.images import ImageCleaner
from app.services.sanitize.odf import OpenDocumentCleaner
from app.services.sanitize.ooxml import OfficeCleaner
from app.services.sanitize.pdf import PdfCleaner
from app.services.sanitize.plain import PlainTextCleaner
from app.services.sanitize.svg import SvgCleaner
from app.utils.files import get_extension

logger = get_logger(__name__)

#: Sufijo del archivo devuelto. El original no se modifica nunca: el usuario
#: se queda con los dos y decide.
CLEAN_SUFFIX = "-limpio"

#: Firmas de los formatos binarios. Se comprueba el contenido y no solo la
#: extension: un .docx que en realidad es un .exe renombrado se rechaza antes
#: de abrirlo.
_MAGIC: dict[str, tuple[bytes, ...]] = {
    ".pdf": (b"%PDF-",),
    ".docx": (b"PK\x03\x04",),
    ".docm": (b"PK\x03\x04",),
    ".xlsx": (b"PK\x03\x04",),
    ".xlsm": (b"PK\x03\x04",),
    ".pptx": (b"PK\x03\x04",),
    ".pptm": (b"PK\x03\x04",),
    ".odt": (b"PK\x03\x04",),
    ".ods": (b"PK\x03\x04",),
    ".odp": (b"PK\x03\x04",),
    ".odg": (b"PK\x03\x04",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".webp": (b"RIFF",),
    ".gif": (b"GIF87a", b"GIF89a"),
}


class DocumentSanitizer:
    """Limpia documentos de marcas invisibles y metadatos."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._cleaners: tuple[DocumentCleaner, ...] = (
            PlainTextCleaner(),
            OfficeCleaner(),
            OpenDocumentCleaner(),
            PdfCleaner(),
            ImageCleaner(),
            SvgCleaner(),
        )
        self._by_extension: dict[str, DocumentCleaner] = {
            extension: cleaner for cleaner in self._cleaners for extension in cleaner.extensions
        }

    @property
    def supported_extensions(self) -> tuple[str, ...]:
        """Extensiones admitidas, ordenadas para mostrarlas en la interfaz."""
        return tuple(sorted(self._by_extension))

    @property
    def max_size_bytes(self) -> int:
        return self._settings.sanitize_max_size_mb * 1024 * 1024

    # -- Operaciones --------------------------------------------------------

    def analyze(
        self, data: bytes, filename: str | None, options: SanitizeOptions | None = None
    ) -> SanitizeReport:
        """Informe de lo que tiene el documento, sin devolverlo limpio."""
        return self._run(data, filename, options).report

    def clean(
        self, data: bytes, filename: str | None, options: SanitizeOptions | None = None
    ) -> CleanedDocument:
        """Documento limpio en memoria, con su informe."""
        return self._run(data, filename, options)

    def _run(
        self, data: bytes, filename: str | None, options: SanitizeOptions | None
    ) -> CleanedDocument:
        options = options or SanitizeOptions()
        extension = self._validate(data, filename)
        cleaner = self._by_extension[extension]

        try:
            result = cleaner.clean(data, options)
        except (CorruptDocumentError, DocumentTooLargeError, UnsupportedDocumentError):
            raise
        except Exception as error:
            # No se registra ni el nombre ni el contenido del documento: es del
            # usuario y no tiene por que quedar en los logs del servidor.
            logger.warning("No se pudo limpiar un documento %s: %s", extension, error)
            raise CorruptDocumentError(
                "No se ha podido procesar el documento.",
                detail=f"El limpiador de {extension} fallo al leerlo: {type(error).__name__}.",
            ) from error

        report = SanitizeReport(
            filename=self._clean_name(filename, extension),
            extension=extension,
            size_bytes=len(data),
            cleaned_size_bytes=len(result.content),
            ruleset=RULESET,
            findings=result.findings,
            notes=result.notes,
        )
        return CleanedDocument(
            content=result.content,
            filename=report.filename,
            media_type=media_type_for(extension),
            report=report,
        )

    # -- Guardias de entrada ------------------------------------------------

    def _validate(self, data: bytes, filename: str | None) -> str:
        """Comprueba extension, tamano y contenido. Devuelve la extension."""
        if not data:
            raise UnsupportedDocumentError("El documento esta vacio.")
        if len(data) > self.max_size_bytes:
            raise DocumentTooLargeError(
                f"El documento supera el maximo de {self._settings.sanitize_max_size_mb} MB.",
            )

        extension = get_extension(filename or "")
        if not extension:
            raise UnsupportedDocumentError(
                "El documento no tiene extension, asi que no se sabe como leerlo.",
                detail=f"Formatos admitidos: {', '.join(self.supported_extensions)}.",
            )
        if extension not in self._by_extension:
            raise UnsupportedDocumentError(
                f"Formato no soportado: {extension}.",
                detail=f"Formatos admitidos: {', '.join(self.supported_extensions)}.",
            )

        signatures = _MAGIC.get(extension)
        if signatures and not data.startswith(signatures):
            raise UnsupportedDocumentError(
                f"El contenido del archivo no es un {extension} valido.",
                detail="La extension y el contenido no coinciden.",
            )
        if signatures == (b"PK\x03\x04",):
            self._check_zip(data)
        return extension

    def _check_zip(self, data: bytes) -> None:
        """Protege de los ZIP preparados para agotar la memoria del servidor."""
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                infos = archive.infolist()
        except zipfile.BadZipFile as error:
            raise CorruptDocumentError("El archivo esta danado y no se puede abrir.") from error

        if len(infos) > self._settings.sanitize_max_zip_entries:
            raise DocumentTooLargeError(
                "El documento contiene demasiadas partes internas.",
                detail=f"{len(infos)} partes; el maximo es "
                f"{self._settings.sanitize_max_zip_entries}.",
            )
        expanded = sum(info.file_size for info in infos)
        if expanded > self._settings.sanitize_max_expanded_mb * 1024 * 1024:
            raise DocumentTooLargeError(
                "El documento ocupa demasiado al descomprimirlo.",
                detail=f"{expanded // (1024 * 1024)} MB descomprimido; el maximo es "
                f"{self._settings.sanitize_max_expanded_mb} MB.",
            )

    def _clean_name(self, filename: str | None, extension: str) -> str:
        """`informe.docx` -> `informe-limpio.docx`."""
        base = (filename or "documento").replace("\\", "/").rsplit("/", maxsplit=1)[-1]
        stem = base[: -len(extension)] if extension and base.endswith(extension) else base
        return f"{stem or 'documento'}{CLEAN_SUFFIX}{extension}"
