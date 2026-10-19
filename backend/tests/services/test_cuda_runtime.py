"""Tests de la localizacion del runtime CUDA (cuBLAS / cuDNN).

Se usan nombres de libreria ficticios para que el resultado no dependa de lo
que haya instalado en la maquina que ejecuta los tests.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.core.config import Settings, TranscriptionDevice
from app.core.exceptions import TranscriptionEngineNotAvailableError
from app.models.hardware import GpuInfo
from app.services.hardware import cuda_runtime as module
from app.services.hardware.cuda_runtime import CudaRuntime
from app.services.transcription.faster_whisper_service import (
    FasterWhisperTranscriptionService,
)
from tests.conftest import FakeHardwareDetector

FAKE_LIBS = ("fake_cublas_test.dll", "fake_cudnn_test.dll")


@pytest.fixture(autouse=True)
def fake_requirements(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "_REQUIRED_LIBRARIES", {"win32": FAKE_LIBS})
    # `_register` toca el PATH del proceso: se restaura al terminar cada test.
    monkeypatch.setenv("PATH", os.environ.get("PATH", ""))


def _runtime_with_dirs(dirs: tuple[Path, ...], platform: str = "win32") -> CudaRuntime:
    runtime = CudaRuntime(platform=platform)
    runtime.library_dirs = lambda: dirs  # type: ignore[method-assign]
    return runtime


def _lib_dir(tmp_path: Path, name: str, *libs: str) -> Path:
    directory = tmp_path / "nvidia" / name / "bin"
    directory.mkdir(parents=True)
    for lib in libs:
        (directory / lib).write_bytes(b"MZ")
    return directory


# -- Localizacion ------------------------------------------------------------


def test_ready_when_every_library_is_present(tmp_path: Path) -> None:
    cublas = _lib_dir(tmp_path, "cublas", FAKE_LIBS[0])
    cudnn = _lib_dir(tmp_path, "cudnn", FAKE_LIBS[1])

    status = _runtime_with_dirs((cublas, cudnn)).ensure()

    assert status.ready is True
    assert status.missing == ()
    assert status.detail is None
    assert status.registered_dirs == (cublas, cudnn)


def test_registers_directories_in_the_process_path(tmp_path: Path) -> None:
    cublas = _lib_dir(tmp_path, "cublas", *FAKE_LIBS)

    _runtime_with_dirs((cublas,)).ensure()

    assert str(cublas) in os.environ["PATH"].split(os.pathsep)


def test_reports_missing_libraries_with_an_actionable_hint(tmp_path: Path) -> None:
    only_cublas = _lib_dir(tmp_path, "cublas", FAKE_LIBS[0])

    status = _runtime_with_dirs((only_cublas,)).ensure()

    assert status.ready is False
    assert status.missing == (FAKE_LIBS[1],)
    assert status.detail is not None
    assert FAKE_LIBS[1] in status.detail
    assert "pip install nvidia-cublas-cu12 nvidia-cudnn-cu12" in status.detail


def test_not_ready_when_nothing_is_installed() -> None:
    status = _runtime_with_dirs(()).ensure()

    assert status.ready is False
    assert status.missing == FAKE_LIBS


def test_platforms_without_requirements_are_always_ready() -> None:
    status = _runtime_with_dirs((), platform="darwin").ensure()

    assert status.ready is True
    assert status.missing == ()


def test_ensure_is_cached(tmp_path: Path) -> None:
    runtime = CudaRuntime(platform="win32")
    calls: list[int] = []

    def _dirs() -> tuple[Path, ...]:
        calls.append(1)
        return (_lib_dir(tmp_path, "cublas", *FAKE_LIBS),)

    runtime.library_dirs = _dirs  # type: ignore[method-assign]

    first = runtime.ensure()
    second = runtime.ensure()

    assert first is second
    assert len(calls) == 1


def test_library_dirs_finds_the_pip_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "site-packages" / "nvidia"
    (root / "cublas" / "bin").mkdir(parents=True)
    (root / "cudnn" / "bin").mkdir(parents=True)
    (root / "__init__.py").write_text("", encoding="utf-8")  # no es un directorio de libs

    class _Spec:
        submodule_search_locations = (str(root),)

    monkeypatch.setattr(module, "find_spec", lambda _name: _Spec())

    dirs = CudaRuntime(platform="win32").library_dirs()

    assert dirs == (root / "cublas" / "bin", root / "cudnn" / "bin")


# -- Integracion con el motor -------------------------------------------------


def _engine(settings: Settings, runtime: CudaRuntime) -> FasterWhisperTranscriptionService:
    auto = settings.model_copy(update={"transcription_device": TranscriptionDevice.AUTO})
    detector = FakeHardwareDetector(GpuInfo(available=True, name="RTX de prueba", device_count=1))
    return FasterWhisperTranscriptionService(auto, detector, runtime)


def test_engine_reports_missing_runtime_before_loading_any_model(settings: Settings) -> None:
    engine = _engine(settings, _runtime_with_dirs(()))

    assert engine.is_available() is False
    issue = engine.runtime_issue()
    assert issue is not None
    assert "nvidia-cublas-cu12" in issue

    with pytest.raises(TranscriptionEngineNotAvailableError) as info:
        engine.warmup()
    assert "runtime CUDA" in info.value.message


def test_engine_on_cpu_does_not_need_the_cuda_runtime(settings: Settings) -> None:
    """Con TRANSCRIPTION_DEVICE=cpu las librerias CUDA son irrelevantes."""
    engine = FasterWhisperTranscriptionService(
        settings, FakeHardwareDetector(), _runtime_with_dirs(())
    )

    assert engine.runtime_issue() is None
    assert engine.is_available() is True
