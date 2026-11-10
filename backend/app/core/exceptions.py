"""Excepciones de dominio de Class Transcriber.

Cada excepcion lleva un `code` estable (SCREAMING_SNAKE_CASE) que se expone tal
cual al frontend: es el contrato de errores de la API. El mensaje puede cambiar
de redaccion; el codigo no. Los stack traces se quedan siempre en los logs.

La traduccion de excepcion a codigo HTTP ocurre en `app.api.error_handlers`.
"""

from __future__ import annotations


class ClassTranscriberError(Exception):
    """Excepcion base de la aplicacion."""

    #: Codigo estable expuesto al cliente.
    code: str = "INTERNAL_ERROR"

    def __init__(self, message: str, *, detail: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


# -- Configuracion / entorno -------------------------------------------------


class ConfigurationError(ClassTranscriberError):
    """La aplicacion no esta correctamente configurada."""

    code = "CONFIGURATION_ERROR"


class FFmpegNotAvailableError(ClassTranscriberError):
    """No se ha encontrado un binario de FFmpeg utilizable."""

    code = "FFMPEG_NOT_AVAILABLE"


# -- Audio -------------------------------------------------------------------


class AudioError(ClassTranscriberError):
    """Error generico durante el tratamiento de audio."""

    code = "AUDIO_ERROR"


class UnsupportedMediaTypeError(AudioError):
    """La extension o el contenedor del archivo no estan soportados."""

    code = "UNSUPPORTED_MEDIA_TYPE"


class FileTooLargeError(AudioError):
    """El archivo supera el tamano maximo permitido."""

    code = "FILE_TOO_LARGE"


class AudioProcessingError(AudioError):
    """FFmpeg fallo al inspeccionar o convertir el archivo."""

    code = "AUDIO_PROCESSING_FAILED"


class InvalidAudioRangeError(AudioError):
    """Puntos de corte o tramos incoherentes (fuera de la duracion, solapados...)."""

    code = "INVALID_AUDIO_RANGE"


class AudioStreamBusyError(AudioError):
    """Demasiadas descargas convertidas en streaming a la vez."""

    code = "AUDIO_STREAM_BUSY"


class AudioEditBusyError(AudioError):
    """Hay demasiadas operaciones de audio en cola; intentalo mas tarde."""

    code = "AUDIO_EDIT_BUSY"


# -- Transcripcion -----------------------------------------------------------


class TranscriptionError(ClassTranscriberError):
    """Error generico del motor de transcripcion."""

    code = "TRANSCRIPTION_FAILED"


class TranscriptionEngineNotAvailableError(TranscriptionError):
    """El motor de transcripcion no esta instalado o no puede cargarse."""

    code = "TRANSCRIPTION_ENGINE_NOT_AVAILABLE"


class UnknownModelError(TranscriptionError):
    """Se pidio un modelo de Whisper que no esta en la lista configurada."""

    code = "UNKNOWN_MODEL"


class UnknownLanguageError(TranscriptionError):
    """Se pidio un idioma que Whisper no conoce."""

    code = "UNKNOWN_LANGUAGE"


class TranscriptionNotReadyError(TranscriptionError):
    """Se ha pedido el resultado de una transcripcion que aun no ha terminado."""

    code = "TRANSCRIPTION_NOT_READY"


# -- Asignaturas / postprocesado --------------------------------------------


class SubjectNotFoundError(ClassTranscriberError):
    """No existe un perfil de asignatura con ese identificador."""

    code = "SUBJECT_NOT_FOUND"


class SubjectProfileError(ClassTranscriberError):
    """El perfil de asignatura existe pero no puede leerse correctamente."""

    code = "SUBJECT_PROFILE_INVALID"


class SubjectAlreadyExistsError(ClassTranscriberError):
    """Ya existe una asignatura con un nombre equivalente (mismo identificador)."""

    code = "SUBJECT_ALREADY_EXISTS"


class SubjectInUseError(ClassTranscriberError):
    """La asignatura no puede borrarse: un trabajo en curso la referencia."""

    code = "SUBJECT_IN_USE"


# -- Trabajos ----------------------------------------------------------------


class JobNotFoundError(ClassTranscriberError):
    """No existe un trabajo de transcripcion con ese identificador."""

    code = "JOB_NOT_FOUND"


class TranscriptionNotFoundError(ClassTranscriberError):
    """No existe una clase (grabacion) con ese identificador."""

    code = "TRANSCRIPTION_NOT_FOUND"


class TranscriptionMissingError(ClassTranscriberError):
    """La clase existe pero todavia no tiene ninguna transcripcion."""

    code = "TRANSCRIPTION_MISSING"


class VersionNotFoundError(ClassTranscriberError):
    """La clase no tiene una version de transcripcion con ese identificador."""

    code = "VERSION_NOT_FOUND"


class OperationConflictError(ClassTranscriberError):
    """La operacion choca con un trabajo en curso sobre la misma grabacion."""

    code = "OPERATION_CONFLICT"


class DiarizationError(ClassTranscriberError):
    """El motor de diarizacion fallo o no esta disponible."""

    code = "DIARIZATION_FAILED"


class InvalidJobIdError(ClassTranscriberError):
    """El identificador de trabajo no tiene el formato esperado.

    Se lanza antes de tocar el disco: ningun identificador que venga de fuera
    puede convertirse en una ruta sin pasar por esta validacion.
    """

    code = "INVALID_JOB_ID"


class InvalidJobTransitionError(ClassTranscriberError):
    """Se ha intentado modificar un trabajo que ya estaba en un estado terminal."""

    code = "INVALID_JOB_TRANSITION"


# -- Almacenamiento ----------------------------------------------------------


class StorageError(ClassTranscriberError):
    """Error de escritura o borrado en los directorios de datos."""

    code = "STORAGE_ERROR"


class UnsafePathError(StorageError):
    """Se ha intentado operar sobre una ruta fuera de los directorios permitidos."""

    code = "UNSAFE_PATH"


class StorageBusyError(StorageError):
    """Un archivo esta bloqueado por otro proceso (p. ej. el reproductor en Windows)."""

    code = "STORAGE_BUSY"


# -- Papelera ----------------------------------------------------------------


class TrashEntryNotFoundError(ClassTranscriberError):
    """No existe una entrada de la papelera con ese identificador."""

    code = "TRASH_ENTRY_NOT_FOUND"


class TrashRestoreConflictError(ClassTranscriberError):
    """No se puede restaurar: el destino ya existe (se volvio a crear algo con ese id)."""

    code = "TRASH_RESTORE_CONFLICT"


class ExportFormatError(ClassTranscriberError):
    """Formato de exportacion no soportado."""

    code = "EXPORT_FORMAT_NOT_SUPPORTED"


# -- Limpiador de documentos -------------------------------------------------


class DocumentSanitizeError(ClassTranscriberError):
    """Error generico del limpiador de marcas invisibles."""

    code = "DOCUMENT_SANITIZE_FAILED"


class UnsupportedDocumentError(DocumentSanitizeError):
    """El formato del documento no se puede limpiar."""

    code = "UNSUPPORTED_DOCUMENT"


class DocumentTooLargeError(DocumentSanitizeError):
    """El documento (o su contenido descomprimido) excede los limites."""

    code = "DOCUMENT_TOO_LARGE"


class CorruptDocumentError(DocumentSanitizeError):
    """El documento esta danado o no es lo que dice su extension."""

    code = "DOCUMENT_CORRUPT"


# -- Chat sobre la transcripcion ---------------------------------------------


class ChatError(ClassTranscriberError):
    """El modelo de lenguaje fallo al responder."""

    code = "CHAT_FAILED"


class ChatUnavailableError(ChatError):
    """El chat esta desactivado o no se puede contactar con Ollama."""

    code = "CHAT_UNAVAILABLE"


class ChatModelMissingError(ChatError):
    """Ollama responde pero el modelo configurado no esta descargado."""

    code = "CHAT_MODEL_MISSING"


class ChatBusyError(ChatError):
    """Ya se esta generando otra respuesta (un unico modelo, una unica GPU)."""

    code = "CHAT_BUSY"
