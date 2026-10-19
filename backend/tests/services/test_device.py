"""Tests de la resolucion de dispositivo (CUDA / CPU)."""

from __future__ import annotations

from app.core.config import Settings, TranscriptionDevice
from app.services.transcription.device import resolve_device
from tests.conftest import FakeHardwareDetector


def _with_device(settings: Settings, device: TranscriptionDevice) -> Settings:
    return settings.model_copy(update={"transcription_device": device})


def test_cpu_is_forced_when_configured(settings: Settings, rtx_gpu: FakeHardwareDetector) -> None:
    selection = resolve_device(_with_device(settings, TranscriptionDevice.CPU), rtx_gpu)

    assert selection.requested_device == "cpu"
    assert selection.device == "cpu"
    assert selection.compute_type == "int8"
    # La GPU se sigue reportando aunque no se use: el frontend lo muestra.
    assert selection.gpu.available is True
    assert selection.gpu_name is None


def test_auto_uses_gpu_when_available(settings: Settings, rtx_gpu: FakeHardwareDetector) -> None:
    selection = resolve_device(_with_device(settings, TranscriptionDevice.AUTO), rtx_gpu)

    assert selection.requested_device == "auto"
    assert selection.device == "cuda"
    assert selection.compute_type == "float16"
    assert selection.gpu_name == "NVIDIA GeForce RTX 5060 Laptop GPU"
    assert selection.fallback_reason is None


def test_auto_falls_back_to_cpu_without_gpu(
    settings: Settings, no_gpu: FakeHardwareDetector
) -> None:
    selection = resolve_device(_with_device(settings, TranscriptionDevice.AUTO), no_gpu)

    assert selection.device == "cpu"
    assert selection.compute_type == "int8"
    assert selection.cuda_available is False
    assert selection.fallback_reason is not None


def test_cuda_falls_back_to_cpu_without_gpu(
    settings: Settings, no_gpu: FakeHardwareDetector
) -> None:
    """Pedir CUDA sin GPU no rompe la aplicacion: avisa y usa CPU."""
    selection = resolve_device(_with_device(settings, TranscriptionDevice.CUDA), no_gpu)

    assert selection.requested_device == "cuda"
    assert selection.device == "cpu"
    assert selection.fallback_reason is not None


def test_cuda_is_used_when_explicitly_requested(
    settings: Settings, rtx_gpu: FakeHardwareDetector
) -> None:
    selection = resolve_device(_with_device(settings, TranscriptionDevice.CUDA), rtx_gpu)

    assert selection.device == "cuda"
    assert selection.compute_type == "float16"
    assert selection.fallback_reason is None
