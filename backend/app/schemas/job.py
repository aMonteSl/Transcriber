"""Esquema de un trabajo en segundo plano (transcribir u operar con audio)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.models.job import JobKind, JobStage, JobStatus, TranscriptionJob
from app.schemas.transcription import (
    DiarizationSummaryResponse,
    JobErrorResponse,
    TranscriptionResponse,
)


class JobResponse(BaseModel):
    """Estado de un trabajo. Su `id` NO es el id de una clase.

    Un `transcribe` apunta a su clase en `target_id`; un `audio_edit` lista sus
    grabaciones de origen (`source_ids`) y las que produce (`product_ids`).
    """

    id: str
    kind: JobKind
    operation: str | None = Field(default=None, description="split | trim | merge | enhance")
    filename: str
    title: str
    status: JobStatus
    stage: JobStage
    subject: str | None = None
    lecture: str | None = None
    professor_only: bool = True
    model: str | None = Field(default=None, description="Modelo de Whisper pedido.")
    language: str | None = Field(
        default=None, description="Idioma impuesto; null = deteccion automatica por tramo."
    )

    target_id: str | None = None
    source_ids: list[str] = Field(default_factory=list)
    product_ids: list[str] = Field(default_factory=list)
    options: dict[str, Any] = Field(default_factory=dict)

    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None

    progress: float = Field(ge=0.0, le=100.0, description="Porcentaje 0-100, monotonico.")
    processed_seconds: float = Field(ge=0.0, description="Segundos de audio ya procesados.")
    duration_seconds: float | None = Field(default=None, ge=0.0)
    processing_seconds: float | None = Field(
        default=None, ge=0.0, description="Tiempo de reloj empleado en procesar."
    )

    diarization: DiarizationSummaryResponse | None = None
    error: JobErrorResponse | None = None
    transcription: TranscriptionResponse | None = Field(
        default=None, description="Resultado de un `transcribe` completado."
    )

    @classmethod
    def from_domain(cls, job: TranscriptionJob) -> JobResponse:
        return cls(
            id=job.id,
            kind=job.kind,
            operation=job.operation,
            filename=job.filename,
            title=job.title,
            status=job.status,
            stage=job.stage,
            subject=job.subject,
            lecture=job.lecture,
            professor_only=job.professor_only,
            model=job.model,
            language=job.language,
            target_id=job.target_id,
            source_ids=list(job.source_ids),
            product_ids=list(job.product_ids),
            options=dict(job.options),
            created_at=job.created_at,
            started_at=job.started_at,
            completed_at=job.completed_at,
            progress=job.progress,
            processed_seconds=job.processed_seconds,
            duration_seconds=job.duration_seconds,
            processing_seconds=job.processing_seconds,
            diarization=(
                DiarizationSummaryResponse.from_domain(job.diarization) if job.diarization else None
            ),
            error=JobErrorResponse.from_domain(job.error) if job.error else None,
            transcription=(TranscriptionResponse.from_domain(job.result) if job.result else None),
        )


class JobListResponse(BaseModel):
    """Respuesta de `GET /api/v1/jobs`."""

    jobs: list[JobResponse]
