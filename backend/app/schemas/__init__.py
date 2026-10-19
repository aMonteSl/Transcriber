"""Esquemas (DTOs) de entrada y salida de la API."""

from app.schemas.common import ErrorResponse
from app.schemas.health import (
    DependencyStatus,
    DiarizationRuntime,
    GpuStatus,
    HealthResponse,
    TranscriptionRuntime,
)
from app.schemas.job import JobListResponse, JobResponse
from app.schemas.recording import (
    ClassResponse,
    LibraryListResponse,
    LibrarySummaryResponse,
    RecordingOriginResponse,
    TranscribeRequest,
    VersionListResponse,
    VersionResponse,
)
from app.schemas.subject import SubjectListResponse, SubjectResponse
from app.schemas.transcription import (
    DiarizationSummaryResponse,
    JobErrorResponse,
    ProcessingMetadataResponse,
    ProcessingMetricsResponse,
    SegmentResponse,
    TranscriptionResponse,
    TranscriptionUpdateRequest,
)

__all__ = [
    "ClassResponse",
    "DependencyStatus",
    "DiarizationRuntime",
    "DiarizationSummaryResponse",
    "ErrorResponse",
    "GpuStatus",
    "HealthResponse",
    "JobErrorResponse",
    "JobListResponse",
    "JobResponse",
    "LibraryListResponse",
    "LibrarySummaryResponse",
    "ProcessingMetadataResponse",
    "ProcessingMetricsResponse",
    "RecordingOriginResponse",
    "SegmentResponse",
    "SubjectListResponse",
    "SubjectResponse",
    "TranscribeRequest",
    "TranscriptionResponse",
    "TranscriptionRuntime",
    "TranscriptionUpdateRequest",
    "VersionListResponse",
    "VersionResponse",
]
