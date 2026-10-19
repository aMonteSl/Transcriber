"""Capa de transcripcion (abstraccion + implementaciones)."""

from app.services.transcription.base import (
    ProgressCallback,
    TranscriptionOptions,
    TranscriptionProgress,
    TranscriptionService,
)
from app.services.transcription.device import DeviceSelection, resolve_device
from app.services.transcription.factory import create_transcription_service
from app.services.transcription.faster_whisper_service import (
    FasterWhisperTranscriptionService,
)

__all__ = [
    "DeviceSelection",
    "FasterWhisperTranscriptionService",
    "ProgressCallback",
    "TranscriptionOptions",
    "TranscriptionProgress",
    "TranscriptionService",
    "create_transcription_service",
    "resolve_device",
]
