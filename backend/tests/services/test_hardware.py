"""Tests de la deteccion de hardware.

La regla que se comprueba aqui es que el detector NUNCA lanza: sin CTranslate2,
sin `nvidia-smi` o con `nvidia-smi` fallando, la aplicacion debe seguir viva y
caer a CPU.
"""

from __future__ import annotations

import subprocess

import pytest

from app.core.config import Settings
from app.services.hardware import detector as detector_module
from app.services.hardware.detector import HardwareDetector


def _fake_run(stdout: str) -> object:
    return subprocess.CompletedProcess(args=[], returncode=0, stdout=stdout, stderr="")


@pytest.fixture(autouse=True)
def _no_torch(monkeypatch: pytest.MonkeyPatch) -> None:
    """Por defecto PyTorch no esta: los tests no dependen de la maquina."""
    monkeypatch.setattr(HardwareDetector, "_probe_torch", lambda self: (False, False, None, None))


@pytest.fixture
def detector(settings: Settings) -> HardwareDetector:
    return HardwareDetector(settings)


def test_reports_no_gpu_when_ctranslate2_sees_none(
    detector: HardwareDetector, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(HardwareDetector, "_cuda_device_count", lambda self: 0)

    gpu = detector.detect_gpu()

    assert gpu.available is False
    assert gpu.name is None
    assert gpu.device_count == 0
    assert detector.cuda_available() is False


def test_reads_gpu_name_from_nvidia_smi(
    detector: HardwareDetector, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(HardwareDetector, "_cuda_device_count", lambda self: 1)
    monkeypatch.setattr(detector_module.shutil, "which", lambda _: "C:/nvidia-smi.exe")
    monkeypatch.setattr(
        detector_module.subprocess,
        "run",
        lambda *a, **k: _fake_run("NVIDIA GeForce RTX 5060 Laptop GPU\n"),
    )

    gpu = detector.detect_gpu()

    assert gpu.available is True
    assert gpu.name == "NVIDIA GeForce RTX 5060 Laptop GPU"
    assert gpu.device_count == 1
    assert gpu.source == "nvidia-smi"


def test_gpu_without_nvidia_smi_still_works(
    detector: HardwareDetector, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin `nvidia-smi` se pierde el nombre, no la GPU."""
    monkeypatch.setattr(HardwareDetector, "_cuda_device_count", lambda self: 1)
    monkeypatch.setattr(detector_module.shutil, "which", lambda _: None)

    gpu = detector.detect_gpu()

    assert gpu.available is True
    assert gpu.name is None
    assert gpu.source == "ctranslate2"
    assert gpu.display_name == "GPU NVIDIA"


@pytest.mark.parametrize(
    "failure",
    [
        FileNotFoundError("no existe"),
        subprocess.TimeoutExpired(cmd="nvidia-smi", timeout=5),
        subprocess.CalledProcessError(returncode=9, cmd="nvidia-smi"),
        OSError("acceso denegado"),
    ],
)
def test_nvidia_smi_failures_never_propagate(
    detector: HardwareDetector, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    monkeypatch.setattr(HardwareDetector, "_cuda_device_count", lambda self: 1)
    monkeypatch.setattr(detector_module.shutil, "which", lambda _: "C:/nvidia-smi.exe")

    def _boom(*_args: object, **_kwargs: object) -> None:
        raise failure

    monkeypatch.setattr(detector_module.subprocess, "run", _boom)

    gpu = detector.detect_gpu()

    assert gpu.available is True
    assert gpu.name is None


def test_empty_nvidia_smi_output_is_tolerated(
    detector: HardwareDetector, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(HardwareDetector, "_cuda_device_count", lambda self: 1)
    monkeypatch.setattr(detector_module.shutil, "which", lambda _: "C:/nvidia-smi.exe")
    monkeypatch.setattr(detector_module.subprocess, "run", lambda *a, **k: _fake_run("  \n"))

    assert detector.detect_gpu().name is None


def test_result_is_cached(detector: HardwareDetector, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def _count(self: HardwareDetector) -> int:
        calls.append(1)
        return 0

    monkeypatch.setattr(HardwareDetector, "_cuda_device_count", _count)

    detector.detect_gpu()
    detector.detect_gpu()
    detector.detect_gpu()

    assert len(calls) == 1

    detector.refresh()
    assert len(calls) == 2


# -- PyTorch (pyannote) ----------------------------------------------------


def test_torch_runtime_is_detected_independently(
    detector: HardwareDetector, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Que CTranslate2 no vea la GPU no significa que PyTorch tampoco."""
    monkeypatch.setattr(HardwareDetector, "_cuda_device_count", lambda self: 0)
    monkeypatch.setattr(
        HardwareDetector,
        "_probe_torch",
        lambda self: (True, True, "2.11.0+cu128", "NVIDIA GeForce RTX 5060 Laptop GPU"),
    )
    monkeypatch.setattr(detector_module.shutil, "which", lambda _: None)

    gpu = detector.detect_gpu()

    assert gpu.available is False  # transcription_gpu_available
    assert gpu.torch_cuda_available is True  # diarization_gpu_available
    assert gpu.torch_installed is True
    assert gpu.torch_version == "2.11.0+cu128"
    assert gpu.name == "NVIDIA GeForce RTX 5060 Laptop GPU"
    assert gpu.source == "torch"


def test_torch_installed_without_cuda(
    detector: HardwareDetector, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(HardwareDetector, "_cuda_device_count", lambda self: 1)
    monkeypatch.setattr(
        HardwareDetector, "_probe_torch", lambda self: (True, False, "2.11.0", None)
    )
    monkeypatch.setattr(detector_module.shutil, "which", lambda _: None)

    gpu = detector.detect_gpu()

    assert gpu.available is True
    assert gpu.torch_installed is True
    assert gpu.torch_cuda_available is False
    assert gpu.source == "ctranslate2"


def test_nvidia_smi_name_wins_over_torch_name(
    detector: HardwareDetector, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(HardwareDetector, "_cuda_device_count", lambda self: 1)
    monkeypatch.setattr(
        HardwareDetector, "_probe_torch", lambda self: (True, True, "2.11.0", "torch-name")
    )
    monkeypatch.setattr(detector_module.shutil, "which", lambda _: "C:/nvidia-smi.exe")
    monkeypatch.setattr(detector_module.subprocess, "run", lambda *a, **k: _fake_run("smi-name\n"))

    gpu = detector.detect_gpu()

    assert gpu.name == "smi-name"
    assert gpu.source == "nvidia-smi"
