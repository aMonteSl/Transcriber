"""Esquemas del endpoint de health.

Se ha ampliado `/health` en lugar de crear un `/runtime` aparte: la informacion
que necesita el frontend (modelo, dispositivo, GPU, diarizacion) es exactamente
el diagnostico que ya daba este endpoint.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.models.hardware import GpuInfo
from app.services.transcription.device import DeviceSelection


class DependencyStatus(BaseModel):
    """Estado de una dependencia externa del sistema (FFmpeg...)."""

    available: bool
    detail: str | None = None
    version: str | None = None


class GpuStatus(BaseModel):
    """GPU disponible para los motores."""

    available: bool = Field(description="CTranslate2 (Faster-Whisper) ve la GPU.")
    name: str | None = None
    device_count: int = 0
    torch_installed: bool = False
    torch_cuda_available: bool = Field(default=False, description="PyTorch (pyannote) ve la GPU.")
    torch_version: str | None = None

    @classmethod
    def from_domain(cls, gpu: GpuInfo) -> GpuStatus:
        return cls(
            available=gpu.available,
            name=gpu.name,
            device_count=gpu.device_count,
            torch_installed=gpu.torch_installed,
            torch_cuda_available=gpu.torch_cuda_available,
            torch_version=gpu.torch_version,
        )


class TranscriptionRuntime(BaseModel):
    """Con que se va a transcribir realmente."""

    available: bool = Field(description="True si el motor esta instalado y utilizable.")
    detail: str | None = None
    engine: str
    model: str = Field(description="Modelo por defecto (`WHISPER_MODEL`).")
    available_models: list[str] = Field(
        default_factory=list,
        description="Modelos que se pueden elegir al transcribir (se descargan al primer uso).",
    )
    loaded_model: str | None = Field(default=None, description="Modelo cargado en memoria ahora.")
    multilingual: bool = Field(
        default=True,
        description="Por defecto el idioma se detecta en cada tramo (audio con varios idiomas).",
    )
    forced_language: str | None = Field(
        default=None, description="`TRANSCRIPTION_LANGUAGE`: idioma impuesto a todas las clases."
    )
    requested_device: str = Field(description="Lo que pide la configuracion: auto | cuda | cpu.")
    resolved_device: str = Field(description="Lo que se usara de verdad: cuda | cpu.")
    compute_type: str
    gpu_available: bool = Field(description="transcription_gpu_available: CTranslate2 ve CUDA.")
    gpu: GpuStatus
    fallback_reason: str | None = Field(
        default=None, description="Por que no se usa la GPU, si se pidio."
    )

    @classmethod
    def from_selection(
        cls,
        selection: DeviceSelection,
        *,
        engine: str,
        model: str,
        available: bool,
        detail: str | None = None,
        available_models: list[str] | None = None,
        loaded_model: str | None = None,
    ) -> TranscriptionRuntime:
        return cls(
            available=available,
            detail=detail,
            engine=engine,
            model=model,
            available_models=list(available_models or [model]),
            loaded_model=loaded_model,
            requested_device=selection.requested_device,
            resolved_device=selection.device,
            compute_type=selection.compute_type,
            gpu_available=selection.gpu.available,
            gpu=GpuStatus.from_domain(selection.gpu),
            fallback_reason=selection.fallback_reason,
        )


class DiarizationRuntime(BaseModel):
    """Estado del componente opcional de diarizacion."""

    enabled: bool
    available: bool = Field(description="Instalada, con token y lista para usarse.")
    installed: bool = False
    token_configured: bool = Field(
        default=False, description="Hay HF_TOKEN configurado (nunca se expone su valor)."
    )
    engine: str
    model: str | None = None
    requested_device: str | None = None
    resolved_device: str | None = None
    gpu_available: bool = Field(
        default=False, description="diarization_gpu_available: PyTorch ve CUDA."
    )
    detail: str | None = None

    @classmethod
    def from_description(cls, description: dict[str, Any], *, gpu: GpuInfo) -> DiarizationRuntime:
        return cls(
            enabled=bool(description.get("enabled", False)),
            available=bool(description.get("available", False)),
            installed=bool(description.get("installed", False)),
            token_configured=bool(description.get("token_configured", False)),
            engine=str(description.get("engine", "unknown")),
            model=description.get("model"),
            requested_device=description.get("requested_device"),
            resolved_device=description.get("resolved_device"),
            gpu_available=gpu.torch_cuda_available,
            detail=description.get("detail"),
        )


class HealthResponse(BaseModel):
    """Respuesta de `GET /api/v1/health`."""

    status: str = Field(description="'ok' o 'degraded'.")
    service: str
    version: str
    environment: str
    ffmpeg: DependencyStatus
    transcription: TranscriptionRuntime
    diarization: DiarizationRuntime
