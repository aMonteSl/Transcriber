"""Repositorio de la biblioteca: grabaciones (clases) y sus transcripciones.

Distinto del `JobRegistry` (procesos vivos, en memoria): esto es la biblioteca,
sobrevive a reinicios y es la unica fuente de verdad para el historial. La API
nunca recorre directorios; pregunta aqui.

Implementacion sobre el sistema de archivos, sin base de datos:

    data/audio/<id>/recording.json               ficha de la clase (fuente de verdad)
    data/transcripts/<id>/transcription.json     transcripcion ACTIVA
    data/transcripts/<id>/summary.json           ficha ligera de la activa (cache)
    data/transcripts/<id>/versions/<vid>/        otras versiones (documento + ficha)

Una clase puede no tener transcripcion (bandeja, producto de una operacion,
transcripcion fallida) y puede tener varias versiones con una activa.

Compatibilidad: las clases anteriores no tienen `recording.json`. Su ficha se
**deriva** de la transcripcion al leer y solo se escribe en disco la primera
vez que algo cambia (editar, transcribir de nuevo, operar). Leer nunca escribe
el documento. Los documentos del layout mas antiguo (`data/transcripts/<id>.json`)
se migran a `<id>/transcription.json` con un `rename` la primera vez que se
ven. Nunca se borra nada que no se haya podido leer.
"""

from __future__ import annotations

import contextlib
import os
import uuid
from abc import ABC, abstractmethod
from pathlib import Path

from pydantic import ValidationError

from app.core.config import Settings
from app.core.exceptions import (
    InvalidJobIdError,
    StorageError,
    TranscriptionMissingError,
    TranscriptionNotFoundError,
    VersionNotFoundError,
)
from app.core.logging import get_logger
from app.models.recording import (
    LEGACY_VERSION_ID,
    LibrarySummary,
    Recording,
    TranscriptionStatus,
    VersionInfo,
)
from app.models.transcription import AudioInfo, Transcription, TranscriptionSummary
from app.services.storage.atomic import write_text_atomic
from app.services.storage.paths import (
    SUMMARY_DOCUMENT,
    TRANSCRIPTION_DOCUMENT,
    JobPaths,
    StoragePaths,
    validate_job_id,
)
from app.utils.files import media_type_for

logger = get_logger(__name__)


def new_version_id() -> str:
    return uuid.uuid4().hex


class TranscriptionRepository(ABC):
    """Almacen de clases: fichas, transcripcion activa y versiones."""

    # -- Fichas / biblioteca -------------------------------------------------

    @abstractmethod
    def list(self, *, inbox: bool | None = False) -> list[LibrarySummary]:
        """Fichas de biblioteca, de la mas reciente a la mas antigua.

        `inbox=False` (por defecto) devuelve solo las clases clasificadas;
        `True`, solo la bandeja «Grabaciones sin clasificar»; `None`, todo.
        "Reciente" se refiere a cuando se dio la clase (`recorded_at`), no a
        cuando se subio.
        """

    @abstractmethod
    def get_recording(self, recording_id: str) -> Recording:
        """Ficha de la clase (leida o derivada). `TranscriptionNotFoundError` si no existe."""

    @abstractmethod
    def exists(self, recording_id: str) -> bool:
        """La clase existe en la biblioteca (tiene ficha o alguna transcripcion)."""

    @abstractmethod
    def has_card(self, recording_id: str) -> bool:
        """Hay `recording.json` en disco (las clases antiguas no lo tienen aun)."""

    @abstractmethod
    def save_recording(self, recording: Recording) -> Path:
        """Escribe la ficha de forma atomica y devuelve su ruta."""

    # -- Transcripcion activa ------------------------------------------------

    @abstractmethod
    def get(self, recording_id: str) -> Transcription:
        """Transcripcion activa.

        `TranscriptionMissingError` si la clase existe pero no esta transcrita;
        `TranscriptionNotFoundError` si la clase no existe.
        """

    @abstractmethod
    def has_transcription(self, recording_id: str) -> bool:
        """Hay una transcripcion activa."""

    @abstractmethod
    def save(self, transcription: Transcription) -> Path:
        """Reescribe la transcripcion activa (misma version) de forma atomica."""

    # -- Versiones -----------------------------------------------------------

    @abstractmethod
    def versions(self, recording_id: str) -> list[VersionInfo]:
        """Todas las versiones de la clase, la activa primero."""

    @abstractmethod
    def get_version(self, recording_id: str, version_id: str) -> Transcription: ...

    @abstractmethod
    def save_version(self, transcription: Transcription) -> str:
        """Guarda una transcripcion nueva como version activa; la anterior se archiva.

        Devuelve el identificador de la version creada.
        """

    @abstractmethod
    def activate_version(self, recording_id: str, version_id: str) -> Transcription:
        """Convierte una version archivada en la activa (y archiva la actual)."""

    # -- Rutas ---------------------------------------------------------------

    @abstractmethod
    def audio_path(self, recording_id: str) -> Path | None:
        """Grabacion original de la clase, verificada dentro de `AUDIO_DIR`."""

    @abstractmethod
    def transcript_dir(self, recording_id: str) -> Path:
        """Directorio donde viven la transcripcion activa y sus exports."""


class FileSystemTranscriptionRepository(TranscriptionRepository):
    """Repositorio respaldado por `data/audio/` y `data/transcripts/`."""

    def __init__(self, settings: Settings, *, paths: StoragePaths | None = None) -> None:
        self._settings = settings
        self._paths = paths or StoragePaths(settings)

    # -- Fichas / biblioteca -------------------------------------------------

    def list(self, *, inbox: bool | None = False) -> list[LibrarySummary]:
        self._migrate_legacy_documents()
        summaries: list[LibrarySummary] = []
        for recording_id in sorted(self._library_ids()):
            summary = self._summarise(self._paths.for_job(recording_id))
            if summary is None:
                continue
            if inbox is not None and summary.inbox != inbox:
                continue
            summaries.append(summary)

        # Mas reciente primero segun cuando se dio la clase; a igual fecha, la
        # subida mas tarde; el id solo desempata de forma estable.
        summaries.sort(key=lambda s: (s.sort_timestamp, s.created_at, s.id), reverse=True)
        return summaries

    def get_recording(self, recording_id: str) -> Recording:
        job = self._job_paths(recording_id)
        card = self._read_card(job)
        if card is not None:
            return self._card_with_audio(card, job)
        if not job.transcript_file.is_file():
            self._migrate_one(job)
        if job.transcript_file.is_file():
            return Recording.from_transcription(self._read_document(job))
        latest = self._latest_version_document(job)
        if latest is not None:
            return Recording.from_transcription(latest)
        raise TranscriptionNotFoundError(f"No existe la clase '{recording_id}'.")

    def exists(self, recording_id: str) -> bool:
        try:
            return self._job_paths(recording_id).is_library_entry
        except InvalidJobIdError:
            return False

    def has_card(self, recording_id: str) -> bool:
        return self._job_paths(recording_id).has_recording

    def save_recording(self, recording: Recording) -> Path:
        job = self._job_paths(recording.id)
        job.audio_dir.mkdir(parents=True, exist_ok=True)
        write_text_atomic(job.recording_file, recording.model_dump_json(indent=2))
        logger.info("Ficha de la clase %s guardada", recording.id)
        return job.recording_file

    # -- Transcripcion activa ------------------------------------------------

    def get(self, recording_id: str) -> Transcription:
        job = self._job_paths(recording_id)
        if not job.transcript_file.is_file():
            self._migrate_one(job)
        if job.transcript_file.is_file():
            return self._read_document(job)
        if job.is_library_entry:
            raise TranscriptionMissingError(
                f"La clase '{recording_id}' todavia no esta transcrita.",
                detail="Lanza una transcripcion o activa una version guardada.",
            )
        raise TranscriptionNotFoundError(f"No existe la clase '{recording_id}'.")

    def has_transcription(self, recording_id: str) -> bool:
        try:
            job = self._job_paths(recording_id)
        except InvalidJobIdError:
            return False
        return job.has_transcript

    def save(self, transcription: Transcription) -> Path:
        """Reescribe la activa. Si el documento no tenia `version_id`, se le asigna uno."""
        if transcription.version_id is None:
            transcription.version_id = new_version_id()
        job = self._job_paths(transcription.id)
        self._write_active(job, transcription)
        logger.info("Transcripcion %s guardada en %s", transcription.id, job.transcript_dir)
        return job.transcript_file

    # -- Versiones -----------------------------------------------------------

    def versions(self, recording_id: str) -> list[VersionInfo]:
        job = self._job_paths(recording_id)
        if not job.transcript_file.is_file():
            self._migrate_one(job)
        infos: list[VersionInfo] = []
        if job.transcript_file.is_file():
            summary = self._read_summary(job)
            if summary is not None:
                infos.append(_version_info(summary, active=True))
        for directory in self._version_dirs(job):
            summary = self._read_summary(job, directory=directory)
            if summary is not None:
                infos.append(
                    _version_info(summary, active=False, fallback_version_id=directory.name)
                )
        infos.sort(key=lambda v: (v.active, v.created_at), reverse=True)
        return infos

    def get_version(self, recording_id: str, version_id: str) -> Transcription:
        job = self._job_paths(recording_id)
        directory = job.version_dir(version_id)
        if (directory / TRANSCRIPTION_DOCUMENT).is_file():
            return self._read_document(job, directory=directory)
        if job.transcript_file.is_file():
            active = self._read_document(job)
            if (active.version_id or LEGACY_VERSION_ID) == version_id:
                return active
        raise VersionNotFoundError(
            f"La clase '{recording_id}' no tiene ninguna version '{version_id}'."
        )

    def save_version(self, transcription: Transcription) -> str:
        job = self._job_paths(transcription.id)
        job.transcript_dir.mkdir(parents=True, exist_ok=True)
        if transcription.version_id is None:
            transcription.version_id = new_version_id()
        if job.transcript_file.is_file():
            self._archive_active(job, avoid=transcription.version_id)
        self._write_active(job, transcription)
        logger.info(
            "Transcripcion %s guardada como version activa %s",
            transcription.id,
            transcription.version_id,
        )
        return transcription.version_id

    def activate_version(self, recording_id: str, version_id: str) -> Transcription:
        job = self._job_paths(recording_id)
        source = job.version_dir(version_id)
        if not (source / TRANSCRIPTION_DOCUMENT).is_file():
            if job.transcript_file.is_file():
                active = self._read_document(job)
                if (active.version_id or LEGACY_VERSION_ID) == version_id:
                    return active  # ya es la activa
            raise VersionNotFoundError(
                f"La clase '{recording_id}' no tiene ninguna version '{version_id}'."
            )

        if job.transcript_file.is_file():
            self._archive_active(job, avoid=version_id)
        os.replace(source / TRANSCRIPTION_DOCUMENT, job.transcript_file)
        if (source / SUMMARY_DOCUMENT).is_file():
            os.replace(source / SUMMARY_DOCUMENT, job.summary_file)
        with contextlib.suppress(OSError):  # quedaba algo dentro: se conserva
            source.rmdir()

        document = self._read_document(job)
        if not job.summary_file.is_file():
            self._write_summary(job, TranscriptionSummary.from_transcription(document))
        logger.info("Version %s activada en la clase %s", version_id, recording_id)
        return document

    # -- Rutas ---------------------------------------------------------------

    def audio_path(self, recording_id: str) -> Path | None:
        return self._paths.resolve_audio_file(validate_job_id(recording_id))

    def transcript_dir(self, recording_id: str) -> Path:
        return self._job_paths(recording_id).transcript_dir

    # -- Internos: fichas ---------------------------------------------------

    def _job_paths(self, recording_id: str) -> JobPaths:
        # Un identificador malformado no es "no encontrado": es rechazado.
        return self._paths.for_job(recording_id)

    def _library_ids(self) -> set[str]:
        """Ids con ficha (`audio/<id>/recording.json`) o con transcripcion."""
        ids: set[str] = set()
        for root in (self._paths.audio_root, self._paths.transcripts_root):
            if not root.is_dir():
                continue
            for entry in root.iterdir():
                if not entry.is_dir():
                    continue
                try:
                    job = self._paths.for_job(entry.name)
                except InvalidJobIdError:
                    continue
                if job.is_library_entry:
                    ids.add(job.job_id)
        return ids

    def _summarise(self, job: JobPaths) -> LibrarySummary | None:
        recording = self._read_card(job)
        active = self._read_summary(job) if job.transcript_file.is_file() else None
        version_count = (1 if active is not None else 0) + len(self._version_dirs(job))

        if recording is None:
            if active is not None:
                recording = Recording.from_summary(active)
            else:
                latest = self._latest_version_document(job)
                if latest is None:
                    # Nunca se borra: se avisa y se omite de la biblioteca.
                    logger.warning(
                        "Se omite %s de la biblioteca: sin ficha ni transcripcion legible",
                        job.job_id,
                    )
                    return None
                recording = Recording.from_transcription(latest)

        status = (
            TranscriptionStatus.TRANSCRIBED
            if active is not None
            else TranscriptionStatus.UNTRANSCRIBED
        )
        return LibrarySummary.build(recording, active, version_count=version_count, status=status)

    def _read_card(self, job: JobPaths) -> Recording | None:
        """`recording.json` si existe y se puede leer; None (con aviso) si esta roto."""
        if not job.recording_file.is_file():
            return None
        try:
            return Recording.model_validate_json(job.recording_file.read_text(encoding="utf-8"))
        except (OSError, ValueError, ValidationError) as exc:
            logger.warning(
                "Ficha ilegible en audio/%s (%s); se deriva de la transcripcion",
                job.job_id,
                type(exc).__name__,
            )
            return None

    @staticmethod
    def _card_with_audio(card: Recording, job: JobPaths) -> Recording:
        """Completa `audio` desde disco si la ficha no lo describe (sin reescribirla)."""
        if card.audio is not None:
            return card
        found = job.find_original_audio()
        if found is None:
            return card
        try:
            size = found.stat().st_size
        except OSError:
            size = 0
        return card.model_copy(
            update={
                "audio": AudioInfo(
                    filename=found.name, media_type=media_type_for(found.name), size_bytes=size
                )
            }
        )

    # -- Internos: documentos ----------------------------------------------

    def _read_document(self, job: JobPaths, *, directory: Path | None = None) -> Transcription:
        source = (directory or job.transcript_dir) / TRANSCRIPTION_DOCUMENT
        try:
            document = Transcription.model_validate_json(source.read_text(encoding="utf-8"))
        except (OSError, ValueError, ValidationError) as exc:
            raise TranscriptionNotFoundError(
                f"La transcripcion '{job.job_id}' no se puede leer.",
                detail=type(exc).__name__,
            ) from exc
        return self._with_audio_info(document, job)

    @staticmethod
    def _with_audio_info(document: Transcription, job: JobPaths) -> Transcription:
        """Documentos anteriores a la biblioteca no describian su grabacion.

        Si el archivo sigue en disco se completa al leer (sin reescribir el
        documento) para que el reproductor y el endpoint de audio funcionen.
        """
        if document.audio is not None:
            return document
        found = job.find_original_audio()
        if found is None:
            return document
        try:
            size = found.stat().st_size
        except OSError:
            size = 0
        return document.model_copy(
            update={
                "audio": AudioInfo(
                    filename=found.name,
                    media_type=media_type_for(found.name),
                    duration_seconds=document.duration_seconds,
                    size_bytes=size,
                )
            }
        )

    def _write_active(self, job: JobPaths, transcription: Transcription) -> None:
        job.transcript_dir.mkdir(parents=True, exist_ok=True)
        write_text_atomic(job.transcript_file, transcription.model_dump_json(indent=2))
        self._write_summary(job, TranscriptionSummary.from_transcription(transcription))

    def _read_summary(
        self, job: JobPaths, *, directory: Path | None = None
    ) -> TranscriptionSummary | None:
        """Ficha desde `summary.json`; si falta o esta rota, desde el documento."""
        folder = directory or job.transcript_dir
        summary_file = folder / SUMMARY_DOCUMENT
        if summary_file.is_file():
            try:
                return TranscriptionSummary.model_validate_json(
                    summary_file.read_text(encoding="utf-8")
                )
            except (OSError, ValueError, ValidationError):
                logger.warning("summary.json ilegible en %s; se regenera", folder)

        try:
            document = self._read_document(job, directory=directory)
        except TranscriptionNotFoundError as exc:
            # Nunca se borra: se avisa y se omite.
            logger.warning("Se omite %s: %s", folder, exc.message)
            return None
        summary = TranscriptionSummary.from_transcription(document)
        self._write_summary(job, summary, directory=directory)
        return summary

    def _write_summary(
        self, job: JobPaths, summary: TranscriptionSummary, *, directory: Path | None = None
    ) -> None:
        target = (directory or job.transcript_dir) / SUMMARY_DOCUMENT
        try:
            write_text_atomic(target, summary.model_dump_json(indent=2))
        except Exception:  # pragma: no cover - la ficha es solo una cache
            logger.warning("No se pudo escribir %s", target, exc_info=True)

    # -- Internos: versiones -----------------------------------------------

    @staticmethod
    def _version_dirs(job: JobPaths) -> list[Path]:
        if not job.versions_dir.is_dir():
            return []
        return sorted(
            entry
            for entry in job.versions_dir.iterdir()
            if entry.is_dir() and (entry / TRANSCRIPTION_DOCUMENT).is_file()
        )

    def _latest_version_document(self, job: JobPaths) -> Transcription | None:
        """La version archivada mas reciente que se pueda leer (si no hay activa)."""
        latest: Transcription | None = None
        for directory in self._version_dirs(job):
            try:
                document = self._read_document(job, directory=directory)
            except TranscriptionNotFoundError:
                continue
            stamp = document.completed_at or document.created_at
            if latest is None or stamp > (latest.completed_at or latest.created_at):
                latest = document
        return latest

    def _archive_active(self, job: JobPaths, *, avoid: str | None = None) -> str:
        """Baja la transcripcion activa (documento + ficha) a `versions/<vid>/`.

        Si el documento no llevaba `version_id` (clase antigua) se le asigna
        uno antes de moverlo, para que la version sea reconocible. Un documento
        ilegible se archiva tal cual: se aparta, nunca se borra.
        """
        version_id: str | None = None
        try:
            document = self._read_document(job)
            version_id = document.version_id
            if version_id is None or version_id == avoid:
                version_id = new_version_id()
                document.version_id = version_id
                write_text_atomic(job.transcript_file, document.model_dump_json(indent=2))
                self._write_summary(job, TranscriptionSummary.from_transcription(document))
        except TranscriptionNotFoundError:
            version_id = new_version_id()

        target = job.version_dir(version_id)
        if target.exists():
            raise StorageError(
                f"La version '{version_id}' ya existe en la clase '{job.job_id}'.",
                detail=str(target),
            )
        target.mkdir(parents=True)
        os.replace(job.transcript_file, target / TRANSCRIPTION_DOCUMENT)
        if job.summary_file.is_file():
            os.replace(job.summary_file, target / SUMMARY_DOCUMENT)
        logger.info("Transcripcion activa de %s archivada como version %s", job.job_id, version_id)
        return version_id

    # -- Internos: migracion del layout antiguo -----------------------------

    def _migrate_legacy_documents(self) -> None:
        """Mueve `<id>.json` sueltos a `<id>/transcription.json` (rename atomico)."""
        root = self._paths.transcripts_root
        if not root.is_dir():
            return
        for entry in root.iterdir():
            if entry.is_file() and entry.suffix == ".json":
                try:
                    job = self._paths.for_job(entry.stem)
                except InvalidJobIdError:
                    continue
                self._migrate_one(job)

    def _migrate_one(self, job: JobPaths) -> None:
        legacy = job.legacy_transcript_file
        if not legacy.is_file():
            return
        if job.transcript_file.is_file():
            logger.warning(
                "Existen %s y %s/%s; se conservan ambos sin tocar",
                legacy.name,
                job.job_id,
                TRANSCRIPTION_DOCUMENT,
            )
            return
        job.transcript_dir.mkdir(parents=True, exist_ok=True)
        os.replace(legacy, job.transcript_file)
        logger.info("Migrada la transcripcion %s al layout por carpeta", job.job_id)


def _version_info(
    summary: TranscriptionSummary, *, active: bool, fallback_version_id: str | None = None
) -> VersionInfo:
    return VersionInfo(
        version_id=summary.version_id or fallback_version_id or LEGACY_VERSION_ID,
        active=active,
        created_at=summary.completed_at or summary.created_at,
        model=summary.model,
        device=summary.device,
        segment_count=summary.segment_count,
        diarization_status=summary.diarization_status,
        speaker_count=summary.speaker_count,
        dominant_speaker_confident=summary.dominant_speaker_confident,
        detected_language=summary.detected_language,
        languages=list(summary.languages),
    )
