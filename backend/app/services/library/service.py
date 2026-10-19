"""Casos de uso de la biblioteca: consultar, editar y borrar clases, versiones, asignaturas.

Una clase es una grabacion con su ficha (`recording.json`) y, opcionalmente,
una transcripcion activa y varias versiones. Una edicion o un borrado tocan
varias cosas a la vez: la ficha, la transcripcion activa y sus exports
(regenerables), la copia en memoria del registro de trabajos (que quedaria
obsoleta), la papelera y las asignaturas. Aqui se coordina todo eso; ninguna
ruta de la API lo hace por su cuenta.

El registro de trabajos vive en memoria: es aqui donde se cruza con la
biblioteca para decir si una clase se esta procesando o si su ultima
transcripcion fallo.
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Mapping

from app.core.exceptions import (
    OperationConflictError,
    SubjectInUseError,
    TranscriptionMissingError,
    TranscriptionNotFoundError,
    TranscriptionNotReadyError,
)
from app.core.logging import get_logger
from app.models.job import JobError, JobKind, JobStatus, TranscriptionJob
from app.models.recording import (
    ClassDetail,
    LibrarySummary,
    Recording,
    TranscriptionStatus,
)
from app.models.transcription import Transcription
from app.models.trash import TrashEntry
from app.services.export.service import ExportService
from app.services.jobs.registry import JobRegistry
from app.services.library.repository import TranscriptionRepository
from app.services.storage.paths import validate_job_id
from app.services.storage.trash import TrashService
from app.services.subjects.repository import SubjectRepository

logger = get_logger(__name__)

#: Lo que se puede cambiar de una clase. La fecha de la clase (`recorded_at`)
#: no: se deriva de la grabacion y no se edita.
EDITABLE_FIELDS: frozenset[str] = frozenset({"title", "subject", "lecture", "inbox"})
#: Campos que la transcripcion activa copia de la ficha (aparecen en los exports).
_MIRRORED_FIELDS: tuple[str, ...] = ("title", "subject", "lecture")


class LibraryService:
    """Operaciones de la biblioteca que van mas alla de leer un documento."""

    def __init__(
        self,
        *,
        repository: TranscriptionRepository,
        exports: ExportService,
        registry: JobRegistry,
        trash: TrashService,
        subjects: SubjectRepository,
    ) -> None:
        self._repository = repository
        self._exports = exports
        self._registry = registry
        self._trash = trash
        self._subjects = subjects

    # -- Consulta -----------------------------------------------------------

    def list_classes(
        self, *, subject: str | None = None, inbox: bool | None = False
    ) -> list[LibrarySummary]:
        """Fichas de biblioteca con el estado de los trabajos en memoria superpuesto."""
        summaries = self._repository.list(inbox=inbox)
        if subject:
            summaries = [s for s in summaries if s.subject == subject]
        return [self._overlay_job(summary) for summary in summaries]

    def get_class(self, recording_id: str) -> ClassDetail:
        """Ficha + transcripcion activa + versiones + trabajo vivo de una clase."""
        validate_job_id(recording_id)
        recording = self._repository.get_recording(recording_id)
        transcription = (
            self._repository.get(recording_id)
            if self._repository.has_transcription(recording_id)
            else None
        )
        job = self.find_job(recording_id)
        return ClassDetail(
            recording=recording,
            transcription=transcription,
            versions=self._repository.versions(recording_id),
            job=job if job is not None and not job.is_terminal else None,
            status=self._status(recording_id, job, transcribed=transcription is not None),
            last_error=self._last_error(recording_id, job),
        )

    def get_active_transcription(self, recording_id: str) -> Transcription:
        """Transcripcion activa para exportar; 409 si se esta generando la primera."""
        validate_job_id(recording_id)
        if not self._repository.has_transcription(recording_id):
            job = self.find_job(recording_id)
            if job is not None and not job.is_terminal:
                raise TranscriptionNotReadyError(
                    "La transcripcion todavia no esta disponible.",
                    detail=f"Estado actual del trabajo: {job.status.value}.",
                )
        return self._repository.get(recording_id)

    def find_job(self, recording_id: str) -> TranscriptionJob | None:
        """Trabajo mas relevante para la clase: uno vivo si lo hay; si no, el mas reciente."""
        related = [
            job
            for job in self._registry.list()  # de mas reciente a mas antiguo
            if job.id == recording_id or job.touches(recording_id)
        ]
        for job in related:
            if not job.is_terminal:
                return job
        return related[0] if related else None

    def count_by_subject(self) -> dict[str, int]:
        """Cuantas clases de la biblioteca (bandeja excluida) tiene cada asignatura."""
        return dict(Counter(s.subject for s in self._repository.list() if s.subject))

    # -- Alta ---------------------------------------------------------------

    def create_recording(self, recording: Recording) -> Recording:
        """Da de alta la ficha de una grabacion nueva (subida o producto)."""
        if recording.subject:
            self._subjects.get(recording.subject)  # SubjectNotFoundError si no existe
        self._repository.save_recording(recording)
        return recording

    # -- Edicion ------------------------------------------------------------

    def update_recording(self, recording_id: str, changes: Mapping[str, object]) -> Recording:
        """Aplica `changes` (titulo, asignatura, referencia, bandeja) a la ficha.

        Si la clase tiene transcripcion activa, titulo/asignatura/referencia se
        copian tambien a ella y se regeneran los exports. Es la primera vez que
        una clase antigua recibe su `recording.json`.
        """
        unknown = set(changes) - EDITABLE_FIELDS
        if unknown:
            raise ValueError(f"Campos no editables: {', '.join(sorted(unknown))}.")
        if "title" in changes and not str(changes.get("title") or "").strip():
            raise ValueError("El titulo no puede estar vacio.")
        if "inbox" in changes and not isinstance(changes["inbox"], bool):
            raise ValueError("El campo 'inbox' debe ser booleano.")

        self._ensure_not_in_progress(recording_id)
        recording = self._repository.get_recording(recording_id)
        subject = changes.get("subject")
        if subject:
            self._subjects.get(str(subject))  # SubjectNotFoundError si no existe

        updated = recording.model_copy(update=dict(changes))
        if "title" in changes:
            updated.title = str(changes["title"]).strip()
        self._repository.save_recording(updated)

        mirrored = {k: v for k, v in changes.items() if k in _MIRRORED_FIELDS}
        if mirrored and self._repository.has_transcription(recording_id):
            document = self._repository.get(recording_id).model_copy(update=mirrored)
            if "title" in mirrored:
                document.title = updated.title
            self._repository.save(document)
            # El titulo y la asignatura aparecen en las cabeceras de los exports.
            self._exports.write_exports(document, self._repository.transcript_dir(recording_id))
            self._sync_registry(document)

        logger.info(
            "Clase %s editada: %s",
            recording_id,
            ", ".join(f"{k}={v!r}" for k, v in changes.items()),
        )
        return updated

    def update_transcription(
        self, recording_id: str, changes: Mapping[str, object]
    ) -> Transcription:
        """Como `update_recording`, devolviendo la transcripcion activa actualizada."""
        self.update_recording(recording_id, changes)
        return self._repository.get(recording_id)

    def activate_version(self, recording_id: str, version_id: str) -> Transcription:
        """Hace activa una version guardada y regenera los exports con la ficha vigente."""
        self._ensure_not_in_progress(recording_id)
        document = self._repository.activate_version(recording_id, version_id)
        recording = self._repository.get_recording(recording_id)
        mirrored = {
            "title": recording.title,
            "subject": recording.subject,
            "lecture": recording.lecture,
        }
        if any(getattr(document, field) != value for field, value in mirrored.items()):
            document = document.model_copy(update=mirrored)
            self._repository.save(document)
        self._exports.write_exports(document, self._repository.transcript_dir(recording_id))
        self._sync_registry(document)
        logger.info("Clase %s: version %s activada", recording_id, version_id)
        return document

    # -- Borrado ------------------------------------------------------------

    def delete_recording(self, recording_id: str) -> TrashEntry:
        """Envia la clase (grabacion, ficha, transcripciones y exports) a la papelera."""
        self._ensure_not_in_progress(recording_id)
        recording = self._repository.get_recording(recording_id)
        entry = self._trash.trash_recording(
            recording_id, title=recording.title, subject=recording.subject
        )
        self._forget_jobs(recording_id)
        return entry

    #: Nombre historico (cuando una clase era siempre una transcripcion).
    delete_transcription = delete_recording

    # -- Transcribir --------------------------------------------------------

    def ensure_operable(self, recording_id: str, *, action: str = "operar") -> Recording:
        """La clase existe, conserva su grabacion y no tiene trabajos en curso."""
        validate_job_id(recording_id)
        recording = self._repository.get_recording(recording_id)
        if self._repository.audio_path(recording_id) is None:
            raise TranscriptionNotFoundError(
                f"La clase '{recording_id}' no conserva su grabacion; no se puede {action}.",
                detail="Puede haberse descartado por la politica KEEP_ORIGINAL_AUDIO.",
            )
        job = self.find_job(recording_id)
        if job is not None and not job.is_terminal:
            raise OperationConflictError(
                "La clase ya tiene un trabajo en curso; espera a que termine.",
                detail=f"Trabajo {job.id}: {job.kind.value} ({job.status.value}).",
            )
        return recording

    def ensure_can_transcribe(self, recording_id: str) -> Recording:
        return self.ensure_operable(recording_id, action="transcribir")

    # -- Asignaturas --------------------------------------------------------

    def delete_subject(self, subject_id: str) -> list[TrashEntry]:
        """Envia a la papelera la asignatura y todas sus clases, como un lote.

        Devuelve las entradas creadas (la asignatura primero). Si una clase no
        se puede mover (grabacion bloqueada) se propaga el error: lo ya movido
        queda en la papelera, restaurable, y la asignatura sigue existiendo.
        """
        profile = self._subjects.get(subject_id)
        busy = [job for job in self._registry.list() if self._uses_subject(job, subject_id)]
        if busy:
            raise SubjectInUseError(
                f"La asignatura '{profile.name}' tiene {len(busy)} clase(s) en proceso; "
                "espera a que terminen antes de borrarla.",
            )

        batch_id = uuid.uuid4().hex
        entries: list[TrashEntry] = []
        for summary in self._repository.list():
            if summary.subject != subject_id:
                continue
            entries.append(
                self._trash.trash_recording(
                    summary.id, title=summary.title, subject=subject_id, batch_id=batch_id
                )
            )
            self._forget_jobs(summary.id)

        subject_entry = self._trash.trash_subject(subject_id, name=profile.name, batch_id=batch_id)
        logger.info(
            "Asignatura '%s' (%s) enviada a la papelera con %d clase(s); lote %s",
            profile.name,
            subject_id,
            len(entries),
            batch_id,
        )
        return [subject_entry, *entries]

    # -- Internos -----------------------------------------------------------

    @staticmethod
    def _uses_subject(job: TranscriptionJob, subject_id: str) -> bool:
        return job.subject == subject_id and not job.is_terminal

    def _ensure_not_in_progress(self, recording_id: str) -> None:
        validate_job_id(recording_id)
        job = self.find_job(recording_id)
        if job is not None and not job.is_terminal:
            raise TranscriptionNotReadyError(
                "La clase todavia se esta procesando; espera a que termine.",
                detail=f"Estado actual del trabajo: {job.status.value}.",
            )

    def _overlay_job(self, summary: LibrarySummary) -> LibrarySummary:
        job = self.find_job(summary.id)
        if job is None:
            return summary
        transcribed = summary.transcription_status is TranscriptionStatus.TRANSCRIBED
        return summary.model_copy(
            update={
                "transcription_status": self._status(summary.id, job, transcribed=transcribed),
                "job_id": job.id if not job.is_terminal else None,
                "last_error": self._last_error(summary.id, job),
            }
        )

    @staticmethod
    def _status(
        recording_id: str, job: TranscriptionJob | None, *, transcribed: bool
    ) -> TranscriptionStatus:
        if job is not None and job.kind is JobKind.TRANSCRIBE and job.target_id == recording_id:
            if not job.is_terminal:
                return TranscriptionStatus.PROCESSING
            if job.status is JobStatus.FAILED and not transcribed:
                return TranscriptionStatus.FAILED
        return TranscriptionStatus.TRANSCRIBED if transcribed else TranscriptionStatus.UNTRANSCRIBED

    @staticmethod
    def _last_error(recording_id: str, job: TranscriptionJob | None) -> JobError | None:
        if (
            job is not None
            and job.status is JobStatus.FAILED
            and job.error is not None
            and (job.target_id == recording_id or job.id == recording_id)
        ):
            return job.error
        return None

    def _forget_jobs(self, recording_id: str) -> None:
        """Los trabajos terminados de una clase borrada no deben resucitarla."""
        for job in self._registry.list():
            if job.id == recording_id or job.touches(recording_id):
                self._registry.remove(job.id)

    def _sync_registry(self, document: Transcription) -> None:
        """La copia en memoria de un trabajo completado no debe quedarse antigua."""

        def _apply(job: TranscriptionJob) -> None:
            if job.result is not None:
                job.result = document
            job.title = document.title
            job.subject = document.subject
            job.lecture = document.lecture

        for job in self._registry.list():
            if job.id == document.id or job.target_id == document.id:
                self._registry.apply(job.id, _apply)

    def missing_transcription(self, recording_id: str) -> TranscriptionMissingError:
        """Error estandar para "la clase existe pero no esta transcrita"."""
        return TranscriptionMissingError(
            f"La clase '{recording_id}' todavia no esta transcrita.",
            detail="Lanza una transcripcion o activa una version guardada.",
        )
