"""Modelos de dominio de Class Transcriber."""

from app.models.diarization import (
    DiarizationResult,
    DiarizationStatus,
    DiarizationSummary,
    DominantSpeakerAnalysis,
    SpeakerStats,
    SpeechTurn,
)
from app.models.hardware import GpuInfo
from app.models.job import JobStage, JobStatus, TranscriptionJob
from app.models.media import MediaInfo, PreparedAudio
from app.models.subject import SubjectProfile
from app.models.transcription import (
    AudioInfo,
    ProcessingMetrics,
    SpeakerRole,
    Transcription,
    TranscriptionMetadata,
    TranscriptionSegment,
    TranscriptionSummary,
    TranscriptView,
)

__all__ = [
    "AudioInfo",
    "DiarizationResult",
    "DiarizationStatus",
    "DiarizationSummary",
    "DominantSpeakerAnalysis",
    "GpuInfo",
    "JobStage",
    "JobStatus",
    "MediaInfo",
    "PreparedAudio",
    "ProcessingMetrics",
    "SpeakerRole",
    "SpeakerStats",
    "SpeechTurn",
    "SubjectProfile",
    "TranscriptView",
    "Transcription",
    "TranscriptionJob",
    "TranscriptionMetadata",
    "TranscriptionSegment",
    "TranscriptionSummary",
]
