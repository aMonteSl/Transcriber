"""Esquemas de las clases (grabaciones) de la biblioteca y de la bandeja."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.models.recording import (
    ClassDetail,
    LibrarySummary,
    Recording,
    RecordingOrigin,
    VersionInfo,
)
from app.schemas.job import JobResponse
from app.schemas.transcription import (
    AudioInfoResponse,
    JobErrorResponse,
    TranscriptionResponse,
)


class RecordingOriginResponse(BaseModel):
    """De donde salio la grabacion."""

    operation: str = Field(description="upload | split | trim | merge | enhance")
    sources: list[str] = Field(default_factory=list)
    ranges: list[list[float]] = Field(default_factory=list)
    job_id: str | None = None
    detail: str | None = None

    @classmethod
    def from_domain(cls, origin: RecordingOrigin) -> RecordingOriginResponse:
        return cls(
            operation=origin.operation,
            sources=list(origin.sources),
            ranges=[list(r) for r in origin.ranges],
            job_id=origin.job_id,
            detail=origin.detail,
        )


class VersionResponse(BaseModel):
    """Una transcripcion de la clase (activa o guardada)."""

    version_id: str
    active: bool
    created_at: datetime
    model: str
    device: str
    segment_count: int
    diarization_status: str
    speaker_count: int
    dominant_speaker_confident: bool
    detected_language: str | None = None
    languages: list[str] = Field(default_factory=list)

    @classmethod
    def from_domain(cls, info: VersionInfo) -> VersionResponse:
        return cls(
            version_id=info.version_id,
            active=info.active,
            created_at=info.created_at,
            model=info.model,
            device=info.device,
            segment_count=info.segment_count,
            diarization_status=info.diarization_status,
            speaker_count=info.speaker_count,
            dominant_speaker_confident=info.dominant_speaker_confident,
            detected_language=info.detected_language,
            languages=list(info.languages),
        )


class LibrarySummaryResponse(BaseModel):
    """Ficha de una clase en la biblioteca (o en la bandeja)."""

    id: str
    title: str
    original_filename: str | None = None
    subject: str | None = None
    lecture: str | None = None
    created_at: datetime
    recorded_at: datetime | None = None
    recorded_at_source: str | None = None
    duration_seconds: float
    inbox: bool
    origin: str = Field(description="upload | split | trim | merge | enhance")
    transcription_status: str = Field(
        description="untranscribed | processing | failed | transcribed"
    )
    version_count: int
    job_id: str | None = Field(default=None, description="Trabajo vivo sobre la clase.")
    last_error: JobErrorResponse | None = None

    completed_at: datetime | None = None
    segment_count: int = 0
    model: str | None = None
    device: str | None = None
    detected_language: str | None = None
    languages: list[str] = Field(
        default_factory=list, description="Idiomas presentes, mas hablado primero."
    )
    diarization_status: str = "disabled"
    speaker_count: int = 0
    dominant_speaker: str | None = None
    dominant_speaker_share: float | None = None
    dominant_speaker_confident: bool = False

    @classmethod
    def from_domain(cls, summary: LibrarySummary) -> LibrarySummaryResponse:
        return cls(
            id=summary.id,
            title=summary.title,
            original_filename=summary.original_filename,
            subject=summary.subject,
            lecture=summary.lecture,
            created_at=summary.created_at,
            recorded_at=summary.recorded_at,
            recorded_at_source=(
                summary.recorded_at_source.value if summary.recorded_at_source else None
            ),
            duration_seconds=summary.duration_seconds,
            inbox=summary.inbox,
            origin=summary.origin,
            transcription_status=summary.transcription_status.value,
            version_count=summary.version_count,
            job_id=summary.job_id,
            last_error=(
                JobErrorResponse.from_domain(summary.last_error) if summary.last_error else None
            ),
            completed_at=summary.completed_at,
            segment_count=summary.segment_count,
            model=summary.model,
            device=summary.device,
            detected_language=summary.detected_language,
            languages=list(summary.languages),
            diarization_status=summary.diarization_status,
            speaker_count=summary.speaker_count,
            dominant_speaker=summary.dominant_speaker,
            dominant_speaker_share=summary.dominant_speaker_share,
            dominant_speaker_confident=summary.dominant_speaker_confident,
        )


class LibraryListResponse(BaseModel):
    """Respuesta de `GET /api/v1/transcriptions`: fichas + trabajos vivos."""

    transcriptions: list[LibrarySummaryResponse] = Field(
        description="Clases de la biblioteca (o de la bandeja), de mas reciente a mas antigua."
    )
    jobs: list[JobResponse] = Field(
        description="Trabajos de este proceso que aun no han terminado (o han fallado)."
    )


class ClassResponse(BaseModel):
    """Detalle de una clase: ficha, estado, transcripcion activa, versiones y trabajo."""

    id: str
    title: str
    original_filename: str
    subject: str | None = None
    lecture: str | None = None
    created_at: datetime
    recorded_at: datetime | None = None
    recorded_at_source: str | None = None
    duration_seconds: float
    audio: AudioInfoResponse | None = None
    inbox: bool
    origin: RecordingOriginResponse
    professor_only: bool
    transcription_status: str = Field(
        description="untranscribed | processing | failed | transcribed"
    )
    transcription: TranscriptionResponse | None = None
    versions: list[VersionResponse] = Field(default_factory=list)
    job: JobResponse | None = Field(default=None, description="Trabajo en curso sobre la clase.")
    last_error: JobErrorResponse | None = None

    @classmethod
    def from_domain(cls, detail: ClassDetail) -> ClassResponse:
        recording = detail.recording
        audio = recording.audio
        duration = recording.duration_seconds
        if not duration and detail.transcription is not None:
            duration = detail.transcription.duration_seconds
        return cls(
            id=recording.id,
            title=recording.title,
            original_filename=recording.original_filename,
            subject=recording.subject,
            lecture=recording.lecture,
            created_at=recording.created_at,
            recorded_at=recording.recorded_at,
            recorded_at_source=(
                recording.recorded_at_source.value if recording.recorded_at_source else None
            ),
            duration_seconds=duration,
            audio=(
                AudioInfoResponse(
                    filename=audio.filename,
                    media_type=audio.media_type,
                    duration_seconds=audio.duration_seconds or duration,
                    size_bytes=audio.size_bytes,
                )
                if audio
                else None
            ),
            inbox=recording.inbox,
            origin=RecordingOriginResponse.from_domain(recording.origin),
            professor_only=recording.professor_only,
            transcription_status=detail.status.value,
            transcription=(
                TranscriptionResponse.from_domain(detail.transcription)
                if detail.transcription
                else None
            ),
            versions=[VersionResponse.from_domain(v) for v in detail.versions],
            job=JobResponse.from_domain(detail.job) if detail.job else None,
            last_error=(
                JobErrorResponse.from_domain(detail.last_error) if detail.last_error else None
            ),
        )

    @classmethod
    def from_recording(
        cls, recording: Recording, *, job: JobResponse | None = None
    ) -> ClassResponse:
        """Respuesta de una clase recien creada (sin transcripcion todavia)."""
        detail = ClassDetail(recording=recording)
        response = cls.from_domain(detail)
        if job is not None:
            response.job = job
            response.transcription_status = "processing"
        return response


class TranscribeRequest(BaseModel):
    """Cuerpo de `POST /api/v1/transcriptions/{id}/transcribe`."""

    model: str | None = Field(default=None, max_length=64)
    professor_only: bool | None = None
    language: str | None = Field(
        default=None,
        max_length=8,
        description=(
            "null o `auto`: detecta el idioma en cada tramo (audio con varios idiomas). "
            "Un codigo (`es`, `en`...) impone ese idioma a toda la grabacion."
        ),
    )

    @field_validator("model", "language")
    @classmethod
    def _blank_is_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class VersionListResponse(BaseModel):
    """Respuesta de `GET /api/v1/transcriptions/{id}/versions`."""

    versions: list[VersionResponse]
