"""Fabrica del motor de diarizacion y de sus colaboradores."""

from __future__ import annotations

from app.core.config import Settings
from app.services.diarization.assignment import SpeakerAssigner
from app.services.diarization.base import DiarizationService, DisabledDiarizationService
from app.services.diarization.dominant import DominantSpeakerDetector
from app.services.diarization.pyannote_service import PyannoteDiarizationService
from app.services.hardware.detector import HardwareDetector


def create_diarization_service(
    settings: Settings, detector: HardwareDetector
) -> DiarizationService:
    """Motor configurado; uno nulo si la diarizacion esta desactivada."""
    if not settings.diarization_enabled:
        return DisabledDiarizationService()
    return PyannoteDiarizationService(settings, detector)


def create_dominant_speaker_detector(settings: Settings) -> DominantSpeakerDetector:
    return DominantSpeakerDetector(
        min_share=settings.dominant_speaker_min_share,
        min_margin=settings.dominant_speaker_min_margin,
    )


def create_speaker_assigner(settings: Settings) -> SpeakerAssigner:
    return SpeakerAssigner(tolerance_seconds=settings.speaker_assignment_tolerance_seconds)
