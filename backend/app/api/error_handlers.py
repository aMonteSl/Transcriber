"""Traduccion de excepciones de dominio a respuestas HTTP.

Es el unico punto donde el dominio se convierte en codigos de estado; los
servicios lanzan excepciones y no conocen HTTP.
"""

from __future__ import annotations

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from app.core.exceptions import (
    AudioEditBusyError,
    AudioProcessingError,
    AudioStreamBusyError,
    ChatBusyError,
    ChatError,
    ChatModelMissingError,
    ChatUnavailableError,
    ClassTranscriberError,
    CorruptDocumentError,
    DiarizationError,
    DocumentSanitizeError,
    DocumentTooLargeError,
    ExportFormatError,
    FFmpegNotAvailableError,
    FileTooLargeError,
    InvalidAudioRangeError,
    InvalidJobIdError,
    JobNotFoundError,
    OperationConflictError,
    StorageBusyError,
    StorageError,
    SubjectAlreadyExistsError,
    SubjectInUseError,
    SubjectNotFoundError,
    SubjectProfileError,
    TranscriptionEngineNotAvailableError,
    TranscriptionError,
    TranscriptionMissingError,
    TranscriptionNotFoundError,
    TranscriptionNotReadyError,
    TrashEntryNotFoundError,
    TrashRestoreConflictError,
    UnknownLanguageError,
    UnknownModelError,
    UnsafePathError,
    UnsupportedDocumentError,
    UnsupportedMediaTypeError,
    VersionNotFoundError,
)
from app.core.logging import get_logger
from app.schemas.common import ErrorResponse

logger = get_logger(__name__)

#: Mapeo excepcion de dominio -> codigo HTTP. El orden no importa: se busca por
#: la clase mas especifica recorriendo el MRO.
_STATUS_BY_EXCEPTION: dict[type[ClassTranscriberError], int] = {
    JobNotFoundError: status.HTTP_404_NOT_FOUND,
    TranscriptionNotFoundError: status.HTTP_404_NOT_FOUND,
    TranscriptionMissingError: status.HTTP_404_NOT_FOUND,
    VersionNotFoundError: status.HTTP_404_NOT_FOUND,
    OperationConflictError: status.HTTP_409_CONFLICT,
    InvalidAudioRangeError: 422,  # Unprocessable Content
    AudioEditBusyError: status.HTTP_409_CONFLICT,
    AudioStreamBusyError: status.HTTP_503_SERVICE_UNAVAILABLE,
    DiarizationError: status.HTTP_503_SERVICE_UNAVAILABLE,
    InvalidJobIdError: status.HTTP_400_BAD_REQUEST,
    UnsafePathError: status.HTTP_500_INTERNAL_SERVER_ERROR,
    StorageBusyError: status.HTTP_409_CONFLICT,
    StorageError: status.HTTP_500_INTERNAL_SERVER_ERROR,
    SubjectNotFoundError: status.HTTP_404_NOT_FOUND,
    SubjectProfileError: status.HTTP_500_INTERNAL_SERVER_ERROR,
    SubjectAlreadyExistsError: status.HTTP_409_CONFLICT,
    SubjectInUseError: status.HTTP_409_CONFLICT,
    TrashEntryNotFoundError: status.HTTP_404_NOT_FOUND,
    TrashRestoreConflictError: status.HTTP_409_CONFLICT,
    UnsupportedMediaTypeError: status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
    FileTooLargeError: 413,  # Content Too Large
    ExportFormatError: status.HTTP_400_BAD_REQUEST,
    AudioProcessingError: 422,  # Unprocessable Content
    FFmpegNotAvailableError: status.HTTP_503_SERVICE_UNAVAILABLE,
    TranscriptionEngineNotAvailableError: status.HTTP_503_SERVICE_UNAVAILABLE,
    TranscriptionNotReadyError: status.HTTP_409_CONFLICT,
    UnknownModelError: 422,  # Unprocessable Content
    UnknownLanguageError: 422,  # Unprocessable Content
    TranscriptionError: status.HTTP_500_INTERNAL_SERVER_ERROR,
    UnsupportedDocumentError: status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
    DocumentTooLargeError: 413,  # Content Too Large
    CorruptDocumentError: 422,  # Unprocessable Content
    DocumentSanitizeError: status.HTTP_500_INTERNAL_SERVER_ERROR,
    ChatUnavailableError: status.HTTP_503_SERVICE_UNAVAILABLE,
    ChatModelMissingError: status.HTTP_503_SERVICE_UNAVAILABLE,
    ChatBusyError: status.HTTP_409_CONFLICT,
    ChatError: status.HTTP_502_BAD_GATEWAY,
}


def status_for(exc: ClassTranscriberError) -> int:
    """Codigo HTTP correspondiente a la excepcion (500 si no esta mapeada)."""
    for klass in type(exc).__mro__:
        if klass in _STATUS_BY_EXCEPTION:
            return _STATUS_BY_EXCEPTION[klass]  # type: ignore[index]
    return status.HTTP_500_INTERNAL_SERVER_ERROR


def register_exception_handlers(app: FastAPI) -> None:
    """Registra el handler de las excepciones de dominio."""

    @app.exception_handler(ClassTranscriberError)
    async def _handle_domain_error(request: Request, exc: ClassTranscriberError) -> JSONResponse:
        http_status = status_for(exc)
        log = logger.exception if http_status >= 500 else logger.warning
        log("%s en %s: %s", type(exc).__name__, request.url.path, exc.message)

        return JSONResponse(
            status_code=http_status,
            content=ErrorResponse(
                error=exc.code,
                message=exc.message,
                detail=exc.detail,
            ).model_dump(),
        )
