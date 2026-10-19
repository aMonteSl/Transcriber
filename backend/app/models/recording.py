"""Ficha de una grabacion (clase) de la biblioteca.

Una clase es una **grabacion** mas, opcionalmente, una o varias transcripciones.
La ficha vive en `data/audio/<id>/recording.json` y es la fuente de verdad de los
datos de la clase: titulo, asignatura, referencia, fecha real de la clase, de
donde salio (subida u operacion de audio) y si esta en la bandeja de
«Grabaciones sin clasificar».

Las clases anteriores a este archivo no tienen ficha: se deriva al vuelo de su
`transcription.json` (`Recording.from_transcription`) y se escribe en disco la
primera vez que se modifica algo. Leer nunca escribe.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.models.job import JobError, TranscriptionJob
from app.models.transcription import (
    AudioInfo,
    RecordedAtSource,
    Transcription,
    TranscriptionSummary,
    title_from_filename,
)

#: Identificador que se muestra para la transcripcion activa de una clase
#: anterior a las versiones (su documento no lleva `version_id`).
LEGACY_VERSION_ID = "legacy"


def _utcnow() -> datetime:
    return datetime.now(UTC)


class TranscriptionStatus(StrEnum):
    """Que tiene la clase en cuanto a transcripcion."""

    UNTRANSCRIBED = "untranscribed"
    PROCESSING = "processing"
    FAILED = "failed"
    TRANSCRIBED = "transcribed"


class RecordingOrigin(BaseModel):
    """De donde salio la grabacion: subida directa u operacion de audio."""

    #: `upload` | `split` | `trim` | `merge` | `enhance`
    operation: str = "upload"
    #: Grabaciones de origen (ids) cuando es un producto de una operacion.
    sources: list[str] = Field(default_factory=list)
    #: Tramos `[inicio, fin]` de la fuente que componen el producto, si aplica.
    ranges: list[list[float]] = Field(default_factory=list)
    job_id: str | None = None
    #: Aclaracion legible (filtros aplicados, si se recodifico...).
    detail: str | None = None


class Recording(BaseModel):
    """Ficha de una clase (`data/audio/<id>/recording.json`)."""

    version: int = 1
    id: str
    title: str = ""
    #: Nombre del archivo subido (o el derivado para un producto). Metadato.
    original_filename: str
    subject: str | None = None
    lecture: str | None = None
    created_at: datetime = Field(default_factory=_utcnow)
    #: Cuando se dio la clase; ordena la biblioteca (ver `services/audio/metadata.py`).
    recorded_at: datetime | None = None
    recorded_at_source: RecordedAtSource | None = None
    audio: AudioInfo | None = None
    #: En la bandeja «Grabaciones sin clasificar»: fuera de biblioteca y asignaturas.
    inbox: bool = False
    origin: RecordingOrigin = Field(default_factory=RecordingOrigin)
    #: Preferencia al transcribir: priorizar solo la voz principal.
    professor_only: bool = True

    def model_post_init(self, __context: object) -> None:
        if not self.title.strip():
            self.title = title_from_filename(self.original_filename)

    @property
    def sort_timestamp(self) -> datetime:
        return self.recorded_at or self.created_at

    @property
    def duration_seconds(self) -> float:
        return self.audio.duration_seconds if self.audio else 0.0

    @classmethod
    def from_transcription(cls, transcription: Transcription) -> Recording:
        """Ficha equivalente para una clase anterior a `recording.json`."""
        return cls(
            id=transcription.id,
            title=transcription.title,
            original_filename=transcription.original_filename or transcription.filename,
            subject=transcription.subject,
            lecture=transcription.lecture,
            created_at=transcription.created_at,
            recorded_at=transcription.recorded_at,
            recorded_at_source=transcription.recorded_at_source,
            audio=transcription.audio,
            inbox=False,
            origin=RecordingOrigin(operation="upload"),
            professor_only=transcription.diarization.professor_only_requested,
        )

    @classmethod
    def from_summary(cls, summary: TranscriptionSummary) -> Recording:
        """Ficha minima a partir de la ficha ligera (sin leer el documento entero)."""
        return cls(
            id=summary.id,
            title=summary.title,
            original_filename=summary.original_filename or summary.id,
            subject=summary.subject,
            lecture=summary.lecture,
            created_at=summary.created_at,
            recorded_at=summary.recorded_at,
            recorded_at_source=summary.recorded_at_source,
            audio=None,
            inbox=False,
            origin=RecordingOrigin(operation="upload"),
        )


class VersionInfo(BaseModel):
    """Una transcripcion de la clase (activa o guardada en `versions/`)."""

    version_id: str
    active: bool
    created_at: datetime
    model: str
    device: str
    segment_count: int = Field(default=0, ge=0)
    diarization_status: str = "disabled"
    speaker_count: int = Field(default=0, ge=0)
    dominant_speaker_confident: bool = False
    detected_language: str | None = None
    languages: list[str] = Field(default_factory=list)
    processing_seconds: float | None = None


class LibrarySummary(BaseModel):
    """Ficha de biblioteca: la grabacion mas el estado de su transcripcion activa."""

    id: str
    title: str
    original_filename: str | None = None
    subject: str | None = None
    lecture: str | None = None
    created_at: datetime
    recorded_at: datetime | None = None
    recorded_at_source: RecordedAtSource | None = None
    duration_seconds: float = Field(default=0.0, ge=0.0)
    inbox: bool = False
    origin: str = "upload"
    transcription_status: TranscriptionStatus = TranscriptionStatus.UNTRANSCRIBED
    version_count: int = Field(default=0, ge=0)
    #: Trabajo vivo que toca la clase y ultimo error de transcripcion, si los hay
    #: (los pone el servicio de biblioteca a partir del registro de trabajos).
    job_id: str | None = None
    last_error: JobError | None = None

    # De la transcripcion activa (si existe).
    completed_at: datetime | None = None
    segment_count: int = Field(default=0, ge=0)
    model: str | None = None
    device: str | None = None
    detected_language: str | None = None
    languages: list[str] = Field(default_factory=list)
    diarization_status: str = "disabled"
    speaker_count: int = Field(default=0, ge=0)
    dominant_speaker: str | None = None
    dominant_speaker_share: float | None = None
    dominant_speaker_confident: bool = False

    @property
    def sort_timestamp(self) -> datetime:
        return self.recorded_at or self.created_at

    @classmethod
    def build(
        cls,
        recording: Recording,
        transcription: TranscriptionSummary | None,
        *,
        version_count: int,
        status: TranscriptionStatus,
    ) -> LibrarySummary:
        duration = recording.duration_seconds
        if not duration and transcription is not None:
            duration = transcription.duration_seconds
        summary = cls(
            id=recording.id,
            title=recording.title,
            original_filename=recording.original_filename,
            subject=recording.subject,
            lecture=recording.lecture,
            created_at=recording.created_at,
            recorded_at=recording.recorded_at,
            recorded_at_source=recording.recorded_at_source,
            duration_seconds=duration,
            inbox=recording.inbox,
            origin=recording.origin.operation,
            transcription_status=status,
            version_count=version_count,
        )
        if transcription is None:
            return summary
        return summary.model_copy(
            update={
                "completed_at": transcription.completed_at,
                "segment_count": transcription.segment_count,
                "model": transcription.model,
                "device": transcription.device,
                "detected_language": transcription.detected_language,
                "languages": list(transcription.languages),
                "diarization_status": transcription.diarization_status,
                "speaker_count": transcription.speaker_count,
                "dominant_speaker": transcription.dominant_speaker,
                "dominant_speaker_share": transcription.dominant_speaker_share,
                "dominant_speaker_confident": transcription.dominant_speaker_confident,
            }
        )


class ClassDetail(BaseModel):
    """Todo lo que la interfaz necesita de una clase: ficha, transcripcion, versiones, trabajo."""

    recording: Recording
    transcription: Transcription | None = None
    versions: list[VersionInfo] = Field(default_factory=list)
    #: Trabajo en curso que toca la clase (transcribir u operar), si lo hay.
    job: TranscriptionJob | None = None
    status: TranscriptionStatus = TranscriptionStatus.UNTRANSCRIBED
    #: Error del ultimo intento de transcripcion, si fallo y no hay otro en curso.
    last_error: JobError | None = None
