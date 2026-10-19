"""Endpoints de las clases: subir, listar, detalle, transcribir, versiones, audio, exports.

Una clase es una grabacion (`recording.json`) con transcripcion opcional. Los
trabajos (transcribir, operar) tienen id propio y se consultan en `/jobs`; el
detalle de una clase incluye el trabajo que la esta tocando, si lo hay.
"""

from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, File, Form, Query, UploadFile, status
from fastapi.responses import FileResponse, Response

from app.api.dependencies.services import (
    AudioServiceDep,
    ExportServiceDep,
    JobRegistryDep,
    LibraryServiceDep,
    RecordingIntakeDep,
    SettingsDep,
    TranscriptionRepositoryDep,
    TranscriptionServiceDep,
    TranscriptionWorkflowDep,
)
from app.core.exceptions import TranscriptionNotFoundError
from app.core.logging import get_logger
from app.models.job import JobStatus
from app.schemas.job import JobResponse
from app.schemas.operations import WaveformResponse
from app.schemas.recording import (
    ClassResponse,
    LibraryListResponse,
    LibrarySummaryResponse,
    TranscribeRequest,
    VersionListResponse,
    VersionResponse,
)
from app.schemas.transcription import TranscriptionUpdateRequest
from app.schemas.trash import TrashEntryResponse
from app.services.audio.metadata import file_modified_to_datetime
from app.services.audio.streaming import FFmpegStreamingResponse
from app.services.storage.paths import validate_job_id
from app.services.transcription.catalog import ensure_known_language, ensure_known_model

logger = get_logger(__name__)

router = APIRouter(prefix="/transcriptions", tags=["transcriptions"])

_UNSAFE_NAME = re.compile(r"[\\/:*?\"<>|\x00-\x1f]+")


def _download_name(title: str, suffix: str) -> str:
    stem = _UNSAFE_NAME.sub(" ", title).strip().strip(".") or "clase"
    return f"{stem[:120]}{suffix}"


# -- Alta --------------------------------------------------------------------


@router.post(
    "",
    response_model=ClassResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Subir una grabacion (y, por defecto, lanzar su transcripcion)",
)
def create_transcription(
    background_tasks: BackgroundTasks,
    settings: SettingsDep,
    intake: RecordingIntakeDep,
    workflow: TranscriptionWorkflowDep,
    transcriber: TranscriptionServiceDep,
    file: Annotated[UploadFile, File(description="Audio o video de la clase.")],
    title: Annotated[str | None, Form(description="Titulo de la clase.")] = None,
    subject: Annotated[str | None, Form(description="Id de la asignatura.")] = None,
    lecture: Annotated[str | None, Form(description="Nombre o numero de clase.")] = None,
    professor_only: Annotated[
        bool | None,
        Form(description="Priorizar solo la voz principal (requiere diarizacion)."),
    ] = None,
    file_modified: Annotated[
        int | None,
        Form(description="`File.lastModified` del navegador (ms desde epoch), si se conoce."),
    ] = None,
    transcribe: Annotated[
        bool, Form(description="Lanzar la transcripcion al terminar la subida.")
    ] = True,
    inbox: Annotated[
        bool, Form(description="Dejar la grabacion en la bandeja «sin clasificar».")
    ] = False,
    model: Annotated[str | None, Form(description="Modelo de Whisper para esta clase.")] = None,
    language: Annotated[
        str | None,
        Form(
            description=(
                "`auto` (por defecto): detecta el idioma en cada tramo. "
                "Un codigo (`es`, `en`...) impone ese idioma."
            )
        ),
    ] = None,
) -> ClassResponse:
    """Crea la clase (grabacion + ficha) y, si se pide, encola su transcripcion (`202`).

    El nombre del archivo es solo metadato: el identificador de la clase lo
    genera el servidor. `file_modified` es una pista para la fecha de la
    clase; una fecha implausible se ignora. Una subida rechazada (extension,
    tamano, sin audio) no deja nada en disco ni ningun trabajo.
    """
    wanted_model = ensure_known_model(model, settings, transcriber)
    wanted_language = ensure_known_language(language)
    recording = intake.store(
        file.file,
        file.filename,
        title=title,
        subject=subject,
        lecture=lecture,
        professor_only=(
            settings.professor_only_default if professor_only is None else professor_only
        ),
        inbox=inbox,
        file_modified_at=file_modified_to_datetime(file_modified),
    )

    job_response: JobResponse | None = None
    if transcribe:
        job = workflow.create_job(
            target_id=recording.id,
            filename=recording.original_filename,
            title=recording.title,
            subject=recording.subject,
            lecture=recording.lecture,
            professor_only=recording.professor_only,
            model=wanted_model,
            language=wanted_language,
            file_modified_at=file_modified_to_datetime(file_modified),
        )
        background_tasks.add_task(workflow.run, job.id)
        job_response = JobResponse.from_domain(job)
        logger.info("Job %s creado para la clase %s ('%s')", job.id, recording.id, recording.title)

    return ClassResponse.from_recording(recording, job=job_response)


# -- Biblioteca --------------------------------------------------------------


@router.get(
    "",
    response_model=LibraryListResponse,
    summary="Biblioteca de clases (o bandeja) y trabajos en curso",
)
def list_transcriptions(
    registry: JobRegistryDep,
    library: LibraryServiceDep,
    subject: Annotated[
        str | None, Query(description="Solo las clases (y trabajos) de esta asignatura.")
    ] = None,
    inbox: Annotated[
        bool, Query(description="Solo la bandeja «Grabaciones sin clasificar».")
    ] = False,
) -> LibraryListResponse:
    """Clases persistidas (sobreviven a reinicios) mas los trabajos vivos.

    Ordenadas por la fecha de la clase, de la mas reciente a la mas antigua.
    Los trabajos completados ya estan en la biblioteca y no se repiten.
    """
    wanted = subject.strip() if subject else None
    persisted = [
        LibrarySummaryResponse.from_domain(s)
        for s in library.list_classes(subject=wanted, inbox=inbox)
    ]
    jobs = [
        JobResponse.from_domain(job)
        for job in registry.list()
        if job.status is not JobStatus.COMPLETED and (wanted is None or job.subject == wanted)
    ]
    return LibraryListResponse(transcriptions=persisted, jobs=jobs)


@router.get(
    "/{transcription_id}",
    response_model=ClassResponse,
    summary="Detalle de una clase",
)
def get_transcription(transcription_id: str, library: LibraryServiceDep) -> ClassResponse:
    """Ficha, estado, transcripcion activa (si la hay), versiones y trabajo en curso."""
    return ClassResponse.from_domain(library.get_class(transcription_id))


# -- Transcribir -------------------------------------------------------------


@router.post(
    "/{transcription_id}/transcribe",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Transcribir (o volver a transcribir) una clase",
)
def transcribe_recording(
    transcription_id: str,
    payload: TranscribeRequest,
    background_tasks: BackgroundTasks,
    settings: SettingsDep,
    library: LibraryServiceDep,
    workflow: TranscriptionWorkflowDep,
    transcriber: TranscriptionServiceDep,
) -> JobResponse:
    """Encola una transcripcion de la grabacion (`202`).

    Cada transcripcion completada es una version nueva y activa; las
    anteriores se conservan. `409` si la clase ya tiene un trabajo en curso.
    """
    wanted_model = ensure_known_model(payload.model, settings, transcriber)
    wanted_language = ensure_known_language(payload.language)
    recording = library.ensure_can_transcribe(transcription_id)
    professor_only = (
        recording.professor_only if payload.professor_only is None else payload.professor_only
    )
    job = workflow.create_job(
        target_id=recording.id,
        filename=recording.original_filename,
        title=recording.title,
        subject=recording.subject,
        lecture=recording.lecture,
        professor_only=professor_only,
        model=wanted_model,
        language=wanted_language,
    )
    background_tasks.add_task(workflow.run, job.id)
    logger.info("Job %s creado para transcribir la clase %s", job.id, recording.id)
    return JobResponse.from_domain(job)


# -- Versiones ---------------------------------------------------------------


@router.get(
    "/{transcription_id}/versions",
    response_model=VersionListResponse,
    summary="Versiones de la transcripcion de una clase",
)
def list_versions(
    transcription_id: str, repository: TranscriptionRepositoryDep
) -> VersionListResponse:
    """La activa primero; el resto de la mas reciente a la mas antigua."""
    validate_job_id(transcription_id)
    if not repository.exists(transcription_id):
        raise TranscriptionNotFoundError(f"No existe la clase '{transcription_id}'.")
    return VersionListResponse(
        versions=[VersionResponse.from_domain(v) for v in repository.versions(transcription_id)]
    )


@router.post(
    "/{transcription_id}/versions/{version_id}/activate",
    response_model=ClassResponse,
    summary="Hacer activa una version guardada",
)
def activate_version(
    transcription_id: str, version_id: str, library: LibraryServiceDep
) -> ClassResponse:
    """La version elegida pasa a ser la activa (exports regenerados); la anterior se guarda."""
    library.activate_version(transcription_id, version_id)
    return ClassResponse.from_domain(library.get_class(transcription_id))


# -- Exports y audio ---------------------------------------------------------


@router.get(
    "/{transcription_id}/export",
    summary="Exportar la transcripcion activa",
    response_class=Response,
)
def export_transcription(
    transcription_id: str,
    library: LibraryServiceDep,
    exporter: ExportServiceDep,
    export_format: Annotated[
        str, Query(alias="format", description="txt | md | json | srt | vtt")
    ] = "md",
    view: Annotated[
        str | None, Query(description="primary (por defecto) | professor | full")
    ] = None,
) -> Response:
    """Descarga la transcripcion activa en el formato y la vista indicados."""
    document = library.get_active_transcription(transcription_id)
    content, media_type, filename = exporter.render(document, export_format, view)
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/{transcription_id}/audio",
    summary="Grabacion original de la clase",
    response_class=FileResponse,
)
def get_transcription_audio(
    transcription_id: str,
    repository: TranscriptionRepositoryDep,
    download: Annotated[
        bool, Query(description="Forzar descarga (`attachment`) en lugar de reproducir.")
    ] = False,
) -> FileResponse:
    """Sirve la grabacion original con soporte de `Range` (seek en el navegador).

    Solo se recibe un identificador: la ruta la resuelve el repositorio dentro
    de `AUDIO_DIR`, sin aceptar jamas una ruta del cliente. Starlette resuelve
    las peticiones `Range` (206) sin cargar el archivo en memoria.
    """
    validate_job_id(transcription_id)
    if not repository.exists(transcription_id):
        raise TranscriptionNotFoundError(f"No existe la clase '{transcription_id}'.")

    path = repository.audio_path(transcription_id)
    if path is None:
        raise TranscriptionNotFoundError(
            f"La clase '{transcription_id}' no conserva su grabacion.",
            detail="Puede haberse descartado por la politica KEEP_ORIGINAL_AUDIO.",
        )

    recording = repository.get_recording(transcription_id)
    media_type = recording.audio.media_type if recording.audio else None
    return FileResponse(
        path,
        media_type=media_type,
        filename=recording.original_filename or path.name,
        content_disposition_type="attachment" if download else "inline",
    )


@router.get(
    "/{transcription_id}/waveform",
    response_model=WaveformResponse,
    summary="Forma de onda de la grabacion",
)
def get_waveform(
    transcription_id: str, repository: TranscriptionRepositoryDep, audio: AudioServiceDep
) -> WaveformResponse:
    """Picos normalizados por cubo; se calcula la primera vez y se cachea junto al audio."""
    validate_job_id(transcription_id)
    if not repository.exists(transcription_id):
        raise TranscriptionNotFoundError(f"No existe la clase '{transcription_id}'.")
    return WaveformResponse.from_domain(audio.waveform(transcription_id))


@router.get(
    "/{transcription_id}/download",
    summary="Descargar la grabacion convertida (mp3, wav, ogg o m4a)",
    response_class=FFmpegStreamingResponse,
)
def download_recording(
    transcription_id: str,
    repository: TranscriptionRepositoryDep,
    audio: AudioServiceDep,
    export_format: Annotated[
        str,
        Query(alias="format", pattern="^(mp3|wav|ogg|m4a)$", description="mp3 | wav | ogg | m4a"),
    ] = "mp3",
    bitrate: Annotated[
        str | None, Query(pattern=r"^\d{2,3}k$", description="p. ej. 128k (mp3, ogg, m4a)")
    ] = None,
) -> FFmpegStreamingResponse:
    """Convierte al vuelo con FFmpeg y responde en streaming (`attachment`).

    No se guarda nada en disco. `503` si hay demasiadas descargas a la vez;
    `422` si FFmpeg no puede leer la grabacion.
    """
    validate_job_id(transcription_id)
    if not repository.exists(transcription_id):
        raise TranscriptionNotFoundError(f"No existe la clase '{transcription_id}'.")
    path = repository.audio_path(transcription_id)
    if path is None:
        raise TranscriptionNotFoundError(
            f"La clase '{transcription_id}' no conserva su grabacion.",
            detail="Puede haberse descartado por la politica KEEP_ORIGINAL_AUDIO.",
        )
    recording = repository.get_recording(transcription_id)
    stream, media_type, suffix = audio.open_download(path, export_format, bitrate=bitrate)
    return FFmpegStreamingResponse(
        stream, media_type=media_type, filename=_download_name(recording.title, suffix)
    )


# -- Edicion y borrado -------------------------------------------------------


@router.patch(
    "/{transcription_id}",
    response_model=ClassResponse,
    summary="Editar el titulo, la asignatura, la referencia o la bandeja de una clase",
)
def update_transcription(
    transcription_id: str,
    payload: TranscriptionUpdateRequest,
    library: LibraryServiceDep,
) -> ClassResponse:
    """Aplica solo los campos enviados y regenera los exports.

    La fecha de la clase no se edita: se deriva de la grabacion. `inbox: false`
    clasifica una grabacion de la bandeja. `409` si la clase se esta procesando.
    """
    changes = payload.changes()
    if changes:
        library.update_recording(transcription_id, changes)
    return ClassResponse.from_domain(library.get_class(transcription_id))


@router.delete(
    "/{transcription_id}",
    response_model=TrashEntryResponse,
    summary="Enviar una clase a la papelera",
)
def delete_transcription(
    transcription_id: str, library: LibraryServiceDep, settings: SettingsDep
) -> TrashEntryResponse:
    """Mueve grabacion, ficha, transcripciones y exports a la papelera (restaurable en Ajustes)."""
    entry = library.delete_recording(transcription_id)
    return TrashEntryResponse.from_domain(entry, retention_days=settings.trash_retention_days)
