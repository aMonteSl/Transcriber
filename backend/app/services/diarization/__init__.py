"""Diarizacion de hablantes: motor, hablante dominante y asignacion de texto."""

from app.services.diarization.assignment import SpeakerAssigner
from app.services.diarization.base import (
    DiarizationProgress,
    DiarizationProgressCallback,
    DiarizationService,
    DisabledDiarizationService,
)
from app.services.diarization.dominant import DominantSpeakerDetector
from app.services.diarization.factory import (
    create_diarization_service,
    create_dominant_speaker_detector,
    create_speaker_assigner,
)
from app.services.diarization.pyannote_service import PyannoteDiarizationService

__all__ = [
    "DiarizationProgress",
    "DiarizationProgressCallback",
    "DiarizationService",
    "DisabledDiarizationService",
    "DominantSpeakerDetector",
    "PyannoteDiarizationService",
    "SpeakerAssigner",
    "create_diarization_service",
    "create_dominant_speaker_detector",
    "create_speaker_assigner",
]
