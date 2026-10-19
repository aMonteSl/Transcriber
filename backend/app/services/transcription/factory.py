"""Fabrica del motor de transcripcion.

Centraliza que implementacion concreta de `TranscriptionService` se usa, de modo
que anadir un motor nuevo sea un cambio de una sola linea.
"""

from __future__ import annotations

from app.core.config import Settings
from app.services.hardware.cuda_runtime import CudaRuntime
from app.services.hardware.detector import HardwareDetector
from app.services.transcription.base import TranscriptionService
from app.services.transcription.faster_whisper_service import (
    FasterWhisperTranscriptionService,
)


def create_transcription_service(
    settings: Settings,
    detector: HardwareDetector | None = None,
    cuda_runtime: CudaRuntime | None = None,
) -> TranscriptionService:
    """Devuelve el motor de transcripcion configurado."""
    return FasterWhisperTranscriptionService(settings, detector, cuda_runtime)
