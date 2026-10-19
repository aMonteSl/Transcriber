"""Alta de grabaciones subidas: de archivo recibido a clase con ficha.

La subida crea la **clase** (grabacion + `recording.json`) de forma sincrona;
transcribirla es un trabajo aparte y opcional. Asi una grabacion puede ir a la
bandeja «Grabaciones sin clasificar», operarse (dividir, unir...) o
transcribirse mas tarde, y un fallo de transcripcion nunca destruye la subida.

Orden y garantias:

1. Se valida la extension y la asignatura antes de escribir nada.
2. Se guarda `data/audio/<id>/original.<ext>` por streaming (tamano maximo).
3. `ffprobe` la inspecciona en el acto: un archivo sin audio se rechaza (422).
4. Se resuelve la fecha real de la clase y se escribe la ficha (marcador de
   biblioteca). Hasta ese momento, cualquier fallo descarta la grabacion a
   medias con `CleanupService.discard_recording`, que se niega a tocar una
   clase ya confirmada.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import BinaryIO

from app.core.logging import get_logger
from app.models.recording import Recording, RecordingOrigin
from app.models.transcription import AudioInfo
from app.services.audio.metadata import resolve_recorded_at
from app.services.audio.service import AudioService
from app.services.library.repository import TranscriptionRepository
from app.services.storage.cleanup import CleanupService
from app.services.subjects.repository import SubjectRepository
from app.utils.files import media_type_for

logger = get_logger(__name__)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class RecordingIntakeService:
    """Convierte una subida en una clase de la biblioteca (o de la bandeja)."""

    def __init__(
        self,
        *,
        audio: AudioService,
        repository: TranscriptionRepository,
        subjects: SubjectRepository,
        cleanup: CleanupService,
    ) -> None:
        self._audio = audio
        self._repository = repository
        self._subjects = subjects
        self._cleanup = cleanup

    def store(
        self,
        stream: BinaryIO,
        filename: str | None,
        *,
        title: str | None = None,
        subject: str | None = None,
        lecture: str | None = None,
        professor_only: bool = True,
        inbox: bool = False,
        file_modified_at: datetime | None = None,
    ) -> Recording:
        """Guarda la grabacion, la inspecciona y escribe su ficha. Devuelve la clase.

        Las excepciones de dominio (extension, tamano, sin pista de audio,
        asignatura inexistente) se propagan sin dejar archivos.
        """
        original_name = filename or "clase"
        self._audio.validate_filename(original_name)
        subject = (subject or "").strip() or None
        if subject and not inbox:
            self._subjects.get(subject)  # SubjectNotFoundError si no existe
        if inbox:
            subject = None  # la bandeja no clasifica

        recording_id = uuid.uuid4().hex
        try:
            stored = self._audio.store_upload(recording_id, stream, original_name)
            info = self._audio.inspect(stored)
            now = _utcnow()
            recorded_at, source = resolve_recorded_at(info.tags, file_modified_at, now)
            recording = Recording(
                id=recording_id,
                title=(title or "").strip(),
                original_filename=original_name,
                subject=subject,
                lecture=(lecture or "").strip() or None,
                created_at=now,
                recorded_at=recorded_at,
                recorded_at_source=source,
                audio=AudioInfo(
                    filename=stored.name,
                    media_type=media_type_for(stored.name),
                    duration_seconds=info.duration_seconds,
                    size_bytes=info.size_bytes,
                ),
                inbox=inbox,
                origin=RecordingOrigin(operation="upload"),
                professor_only=professor_only,
            )
            self._repository.save_recording(recording)
        except Exception:
            # Nada a medias: la ficha aun no existe, asi que se puede descartar.
            self._cleanup.discard_recording(recording_id)
            raise

        logger.info(
            "Grabacion %s creada desde '%s' (%s; %.1f s; %s)",
            recording_id,
            original_name,
            "bandeja" if inbox else (subject or "sin asignatura"),
            info.duration_seconds,
            source.value,
        )
        return recording
