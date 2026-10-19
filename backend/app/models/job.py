"""Modelo de trabajo en segundo plano.

Una clase de 60-120 minutos no puede transcribirse dentro del ciclo de una
peticion HTTP, por lo que la API crea un *job* y el cliente consulta su estado.
Lo mismo vale para las operaciones de audio (dividir, recortar, unir, mejorar):
FFmpeg tarda segundos o minutos y el resultado son grabaciones nuevas.

Se separan tres conceptos:

- `kind`: que hace el trabajo (`transcribe` una clase, `audio_edit` sobre una o
  varias grabaciones).
- `status`: en que punto del ciclo de vida esta (`queued`, `processing`,
  `completed`, `failed`, y `cancelled` reservado).
- `stage`: que se esta haciendo exactamente (`preparing`, `diarizing`,
  `transcribing`, `editing`...). Es informacion para la interfaz.

**El id del trabajo no es el id de la clase.** Un trabajo apunta a su clase
(`target_id`) o a sus fuentes y productos (`source_ids`, `product_ids`); asi un
fallo solo limpia lo que el propio trabajo creo y jamas la grabacion de una
clase existente.

El progreso va de 0 a 100 y es **monotonico**: nunca retrocede. Cada etapa tiene
reservado un tramo, de forma que el 100 % solo se alcanza al completar el
trabajo. Si una etapa se omite (diarizacion desactivada) el progreso salta al
inicio de la siguiente:

    transcribe                      audio_edit
    preparing            0 - 5      preparing        0 - 5
    diarizing            5 - 25     editing          5 - 90
    detecting_speaker   25 - 27     postprocessing  90 - 95
    transcribing        27 - 90     saving          95 - 100
    postprocessing      90 - 95
    saving              95 - 100
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from app.models.diarization import DiarizationSummary
from app.models.transcription import Transcription, title_from_filename


def utcnow() -> datetime:
    """Instante actual, siempre con zona horaria (UTC)."""
    return datetime.now(UTC)


class JobKind(StrEnum):
    """Que hace el trabajo."""

    TRANSCRIBE = "transcribe"
    AUDIO_EDIT = "audio_edit"


class JobStatus(StrEnum):
    """Ciclo de vida de un trabajo."""

    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    #: Reservado: cancelar trabajos manualmente llegara mas adelante.
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        """Un estado terminal no vuelve nunca a `processing`."""
        return self in _TERMINAL_STATUSES


_TERMINAL_STATUSES = frozenset({JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED})


class JobStage(StrEnum):
    """Etapa concreta del procesamiento."""

    QUEUED = "queued"
    PREPARING = "preparing"
    DIARIZING = "diarizing"
    DETECTING_SPEAKER = "detecting_speaker"
    TRANSCRIBING = "transcribing"
    #: Operacion de audio con FFmpeg (progreso real por `-progress`).
    EDITING = "editing"
    POSTPROCESSING = "postprocessing"
    SAVING = "saving"
    COMPLETED = "completed"
    FAILED = "failed"


#: Tramo de progreso (inicio, fin) reservado a cada etapa.
STAGE_PROGRESS_RANGE: dict[JobStage, tuple[float, float]] = {
    JobStage.QUEUED: (0.0, 0.0),
    JobStage.PREPARING: (0.0, 5.0),
    JobStage.DIARIZING: (5.0, 25.0),
    JobStage.DETECTING_SPEAKER: (25.0, 27.0),
    JobStage.TRANSCRIBING: (27.0, 90.0),
    JobStage.EDITING: (5.0, 90.0),
    JobStage.POSTPROCESSING: (90.0, 95.0),
    JobStage.SAVING: (95.0, 100.0),
    JobStage.COMPLETED: (100.0, 100.0),
    JobStage.FAILED: (0.0, 100.0),
}


def stage_progress(stage: JobStage, ratio: float = 0.0) -> float:
    """Progreso global (0-100) de una etapa avanzada al `ratio` indicado (0-1)."""
    start, end = STAGE_PROGRESS_RANGE[stage]
    bounded = min(1.0, max(0.0, ratio))
    return round(start + (end - start) * bounded, 1)


class JobError(BaseModel):
    """Error expuesto al cliente. Nunca contiene stack traces."""

    code: str
    message: str


class TranscriptionJob(BaseModel):
    """Estado de un trabajo en curso o finalizado."""

    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    kind: JobKind = JobKind.TRANSCRIBE
    #: Operacion de audio (`split`, `trim`, `merge`, `enhance`) si `kind=audio_edit`.
    operation: str | None = None
    #: Nombre original del archivo subido. Es metadato, NUNCA un identificador.
    filename: str
    #: Titulo de la clase; si el usuario no lo dio, el nombre sin extension.
    title: str = ""
    status: JobStatus = JobStatus.QUEUED
    stage: JobStage = JobStage.QUEUED
    subject: str | None = None
    lecture: str | None = None
    #: El usuario pidio quedarse solo con la voz principal (si hay diarizacion).
    professor_only: bool = True
    #: Modelo de Whisper pedido para este trabajo (None = el de la asignatura o
    #: el de la configuracion).
    model: str | None = None
    #: Idioma impuesto a la transcripcion (None = deteccion automatica por tramo).
    language: str | None = None
    #: Fecha de modificacion del archivo en el equipo del usuario
    #: (`File.lastModified`): candidata a fecha de la clase si el audio no trae.
    file_modified_at: datetime | None = None

    #: Clase sobre la que trabaja un `transcribe`.
    target_id: str | None = None
    #: Grabaciones de origen y productos de un `audio_edit`.
    source_ids: list[str] = Field(default_factory=list)
    product_ids: list[str] = Field(default_factory=list)
    #: Parametros de la operacion (cortes, tramos, filtros...), para el registro.
    options: dict[str, Any] = Field(default_factory=dict)

    created_at: datetime = Field(default_factory=utcnow)
    started_at: datetime | None = None
    completed_at: datetime | None = None

    progress: float = Field(default=0.0, ge=0.0, le=100.0)
    #: Segundos de audio ya transcritos y duracion total (para "57:13 / 1:29:22").
    processed_seconds: float = Field(default=0.0, ge=0.0)
    duration_seconds: float | None = Field(default=None, ge=0.0)

    #: Resultado del analisis de hablantes, disponible antes de transcribir.
    diarization: DiarizationSummary | None = None
    error: JobError | None = None
    result: Transcription | None = None

    def model_post_init(self, __context: object) -> None:
        if not self.title.strip():
            self.title = title_from_filename(self.filename)

    # -- Consultas ----------------------------------------------------------

    @property
    def is_terminal(self) -> bool:
        return self.status.is_terminal

    @property
    def processing_seconds(self) -> float | None:
        """Tiempo de reloj empleado en procesar, si el trabajo ya arranco."""
        if self.started_at is None:
            return None
        end = self.completed_at or utcnow()
        return round((end - self.started_at).total_seconds(), 3)

    def touches(self, recording_id: str) -> bool:
        """True si el trabajo transcribe, lee o produce esa grabacion."""
        return (
            self.target_id == recording_id
            or recording_id in self.source_ids
            or recording_id in self.product_ids
        )

    # -- Transiciones -------------------------------------------------------
    #
    # Todas son no-ops sobre un trabajo terminal: una vez completado o fallido,
    # ningun callback tardio puede resucitarlo.

    def mark_processing(self, *, duration_seconds: float | None = None) -> None:
        if self.is_terminal:
            return
        self.status = JobStatus.PROCESSING
        self.stage = JobStage.PREPARING
        self.started_at = self.started_at or utcnow()
        if duration_seconds is not None:
            self.duration_seconds = duration_seconds

    def advance(
        self,
        stage: JobStage,
        *,
        ratio: float = 0.0,
        processed_seconds: float | None = None,
        duration_seconds: float | None = None,
    ) -> None:
        """Avanza a una etapa y fija el progreso dentro de su tramo.

        Avanzar implica estar procesando: un trabajo en `queued` con etapa
        `transcribing` seria un estado incoherente.
        """
        if self.is_terminal:
            return
        if self.status is JobStatus.QUEUED and stage is not JobStage.QUEUED:
            self.mark_processing()
        self.stage = stage
        self.set_progress(stage_progress(stage, ratio))
        if processed_seconds is not None:
            self.processed_seconds = max(self.processed_seconds, max(0.0, processed_seconds))
        if duration_seconds is not None:
            self.duration_seconds = duration_seconds

    def set_progress(self, progress: float) -> None:
        """Fija el progreso acotado a [0, 100] y sin permitir retrocesos."""
        bounded = min(100.0, max(0.0, progress))
        self.progress = max(self.progress, round(bounded, 1))

    def set_diarization(self, summary: DiarizationSummary) -> None:
        """Publica el analisis de hablantes en cuanto existe."""
        if self.is_terminal:
            return
        self.diarization = summary

    def mark_completed(self, transcription: Transcription | None = None) -> None:
        if self.is_terminal:
            return
        self.status = JobStatus.COMPLETED
        self.stage = JobStage.COMPLETED
        self.progress = 100.0
        self.completed_at = utcnow()
        if transcription is not None:
            self.result = transcription
            self.diarization = transcription.diarization
            self.processed_seconds = transcription.duration_seconds or self.processed_seconds
            self.duration_seconds = transcription.duration_seconds or self.duration_seconds

    def mark_failed(self, code: str, message: str) -> None:
        """Marca el trabajo como fallido conservando etapa y progreso alcanzados."""
        if self.is_terminal:
            return
        self.status = JobStatus.FAILED
        self.error = JobError(code=code, message=message)
        self.completed_at = utcnow()
