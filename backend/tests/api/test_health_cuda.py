"""`/health` debe avisar cuando falta el runtime CUDA, antes de lanzar nada."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, TranscriptionDevice
from app.main import create_app
from app.services.hardware import cuda_runtime as module
from app.services.hardware.cuda_runtime import CudaRuntime
from tests.conftest import FakeHardwareDetector


def _client(
    settings: Settings, detector: FakeHardwareDetector, runtime: CudaRuntime
) -> Iterator[TestClient]:
    app = create_app(settings.model_copy(update={"transcription_device": TranscriptionDevice.AUTO}))
    app.state.container.__dict__["hardware"] = detector
    app.state.container.__dict__["cuda_runtime"] = runtime
    with TestClient(app) as client:
        yield client


@pytest.fixture
def missing_runtime_client(
    settings: Settings, rtx_gpu: FakeHardwareDetector, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setattr(module, "_REQUIRED_LIBRARIES", {"win32": ("fake_cublas_test.dll",)})
    runtime = CudaRuntime(platform="win32")
    runtime.library_dirs = lambda: ()  # type: ignore[method-assign]
    yield from _client(settings, rtx_gpu, runtime)


@pytest.fixture
def ready_runtime_client(
    settings: Settings,
    rtx_gpu: FakeHardwareDetector,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Iterator[TestClient]:
    monkeypatch.setattr(module, "_REQUIRED_LIBRARIES", {"win32": ("fake_cublas_test.dll",)})
    lib_dir = tmp_path / "nvidia" / "cublas" / "bin"
    lib_dir.mkdir(parents=True)
    (lib_dir / "fake_cublas_test.dll").write_bytes(b"MZ")
    runtime = CudaRuntime(platform="win32")
    runtime.library_dirs = lambda: (lib_dir,)  # type: ignore[method-assign]
    yield from _client(settings, rtx_gpu, runtime)


def test_health_is_degraded_when_cuda_runtime_is_missing(
    missing_runtime_client: TestClient,
) -> None:
    payload = missing_runtime_client.get("/api/v1/health").json()

    assert payload["status"] == "degraded"
    runtime = payload["transcription"]
    assert runtime["available"] is False
    assert runtime["resolved_device"] == "cuda"  # la GPU existe; falta el runtime
    assert "pip install nvidia-cublas-cu12 nvidia-cudnn-cu12" in runtime["detail"]


def test_health_is_ok_when_cuda_runtime_is_present(ready_runtime_client: TestClient) -> None:
    payload = ready_runtime_client.get("/api/v1/health").json()

    assert payload["transcription"]["available"] is True
    assert payload["transcription"]["detail"] is None
