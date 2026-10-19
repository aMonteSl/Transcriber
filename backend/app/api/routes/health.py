"""Endpoint de estado del servicio y del runtime de transcripcion."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.dependencies.services import (
    AudioServiceDep,
    DiarizationServiceDep,
    HardwareDetectorDep,
    SettingsDep,
    TranscriptionServiceDep,
)
from app.core.version import __version__
from app.schemas.health import (
    DependencyStatus,
    DiarizationRuntime,
    HealthResponse,
    TranscriptionRuntime,
)
from app.services.transcription.catalog import available_models
from app.services.transcription.device import resolve_device

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Estado del servicio")
def health(
    settings: SettingsDep,
    audio: AudioServiceDep,
    transcriber: TranscriptionServiceDep,
    diarizer: DiarizationServiceDep,
    hardware: HardwareDetectorDep,
) -> HealthResponse:
    """Diagnostico completo: FFmpeg, motor, modelo, GPU y diarizacion.

    El frontend lo usa para mostrar con que hardware se va a procesar la clase
    y si el filtrado de hablantes esta disponible. La diarizacion es opcional:
    que falte no degrada el estado general.
    """
    ffmpeg_version = audio.ffmpeg_version
    ffmpeg_available = ffmpeg_version is not None or audio.ffmpeg_available
    engine_issue = transcriber.runtime_issue()
    engine_available = transcriber.is_available()
    selection = resolve_device(settings, hardware)
    models = available_models(settings, transcriber)
    loaded = transcriber.describe().get("loaded_model")

    return HealthResponse(
        status="ok" if ffmpeg_available and engine_available else "degraded",
        service=settings.app_name,
        version=__version__,
        environment=settings.app_env.value,
        ffmpeg=DependencyStatus(
            available=ffmpeg_available,
            detail=None if ffmpeg_available else "FFmpeg no encontrado en el PATH.",
            version=ffmpeg_version,
        ),
        transcription=TranscriptionRuntime.from_selection(
            selection,
            engine=transcriber.engine_name,
            model=settings.whisper_model,
            available=engine_available,
            detail=engine_issue if not engine_available else None,
            available_models=models,
            loaded_model=str(loaded) if loaded else None,
        ).model_copy(
            update={
                "multilingual": settings.transcription_multilingual,
                "forced_language": settings.transcription_language,
            }
        ),
        diarization=DiarizationRuntime.from_description(
            diarizer.describe(), gpu=hardware.detect_gpu()
        ),
    )
