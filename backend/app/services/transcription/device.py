"""Resolucion del dispositivo de inferencia (CUDA / CPU).

Evita `device = "cuda"` hardcodeado: la configuracion puede pedir `auto` y la
aplicacion decide, con fallback siempre seguro a CPU. La deteccion del hardware
en si vive en `services/hardware`.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.config import ComputeType, Settings, TranscriptionDevice
from app.core.logging import get_logger
from app.models.hardware import GpuInfo
from app.services.hardware.detector import HardwareDetector

logger = get_logger(__name__)


@dataclass(frozen=True)
class DeviceSelection:
    """Que se pidio, que se va a usar de verdad y con que hardware."""

    #: Lo que dice la configuracion: `auto`, `cuda` o `cpu`.
    requested_device: str
    #: Lo que se usara realmente: `cuda` o `cpu`.
    device: str
    compute_type: str
    gpu: GpuInfo
    fallback_reason: str | None = None

    @property
    def cuda_available(self) -> bool:
        return self.gpu.available

    @property
    def gpu_name(self) -> str | None:
        return self.gpu.name if self.device == "cuda" else None


def resolve_device(settings: Settings, detector: HardwareDetector | None = None) -> DeviceSelection:
    """Decide dispositivo y `compute_type` segun configuracion y hardware."""
    hardware = detector or HardwareDetector(settings)
    gpu = hardware.detect_gpu()
    requested = settings.transcription_device

    if requested is TranscriptionDevice.CPU:
        return DeviceSelection(
            requested_device=requested.value,
            device="cpu",
            compute_type=settings.transcription_cpu_compute_type.value,
            gpu=gpu,
        )

    if requested is TranscriptionDevice.CUDA and not gpu.available:
        logger.warning("TRANSCRIPTION_DEVICE=cuda pero no se detecta GPU CUDA; se usara CPU.")
        return DeviceSelection(
            requested_device=requested.value,
            device="cpu",
            compute_type=settings.transcription_cpu_compute_type.value,
            gpu=gpu,
            fallback_reason="No se ha detectado ninguna GPU CUDA disponible.",
        )

    if gpu.available:
        return DeviceSelection(
            requested_device=requested.value,
            device="cuda",
            compute_type=settings.transcription_compute_type.value,
            gpu=gpu,
        )

    reason = (
        "No se ha detectado GPU CUDA; se usara CPU."
        if requested is TranscriptionDevice.AUTO
        else None
    )
    return DeviceSelection(
        requested_device=requested.value,
        device="cpu",
        compute_type=settings.transcription_cpu_compute_type.value,
        gpu=gpu,
        fallback_reason=reason,
    )


def default_compute_type(device: str, settings: Settings) -> ComputeType:
    """Precision recomendada para el dispositivo indicado."""
    return (
        settings.transcription_compute_type
        if device == "cuda"
        else settings.transcription_cpu_compute_type
    )
