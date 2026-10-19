"""Tests del endpoint de health y del runtime que consume el frontend."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, TranscriptionDevice
from app.main import create_app
from tests.conftest import FakeHardwareDetector


def test_health_returns_ok_payload(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] in {"ok", "degraded"}
    assert payload["service"] == "class-transcriber"
    assert payload["environment"] == "test"
    assert payload["version"]


def test_health_reports_ffmpeg(client: TestClient) -> None:
    ffmpeg = client.get("/api/v1/health").json()["ffmpeg"]

    assert set(ffmpeg) >= {"available", "detail", "version"}
    assert isinstance(ffmpeg["available"], bool)


def test_health_exposes_the_transcription_runtime(client: TestClient) -> None:
    runtime = client.get("/api/v1/health").json()["transcription"]

    assert runtime["engine"] == "faster-whisper"
    assert runtime["model"] == "large-v3"
    assert "large-v3" in runtime["available_models"]
    assert "small" in runtime["available_models"]
    assert runtime["loaded_model"] is None
    assert runtime["multilingual"] is True
    assert runtime["forced_language"] is None
    # El fixture fuerza CPU aunque el detector simule una RTX disponible.
    assert runtime["requested_device"] == "cpu"
    assert runtime["resolved_device"] == "cpu"
    assert runtime["compute_type"] == "int8"
    assert runtime["gpu"]["available"] is True
    assert runtime["gpu"]["name"] == "NVIDIA GeForce RTX 5060 Laptop GPU"


@pytest.fixture
def auto_device_client(settings: Settings, rtx_gpu: FakeHardwareDetector) -> Iterator[TestClient]:
    """Cliente con `TRANSCRIPTION_DEVICE=auto` y una GPU simulada."""
    app = create_app(settings.model_copy(update={"transcription_device": TranscriptionDevice.AUTO}))
    app.state.container.__dict__["hardware"] = rtx_gpu
    with TestClient(app) as test_client:
        yield test_client


def test_health_serialises_gpu_when_cuda_is_used(auto_device_client: TestClient) -> None:
    runtime = auto_device_client.get("/api/v1/health").json()["transcription"]

    assert runtime["requested_device"] == "auto"
    assert runtime["resolved_device"] == "cuda"
    assert runtime["compute_type"] == "float16"
    assert runtime["gpu"]["available"] is True
    assert runtime["gpu"]["name"] == "NVIDIA GeForce RTX 5060 Laptop GPU"
    assert runtime["gpu"]["device_count"] == 1
    assert runtime["gpu"]["torch_cuda_available"] is True
    assert runtime["gpu_available"] is True
    assert runtime["fallback_reason"] is None


@pytest.fixture
def cpu_only_client(settings: Settings, no_gpu: FakeHardwareDetector) -> Iterator[TestClient]:
    """Cliente con `auto` pero sin ninguna GPU en el equipo."""
    app = create_app(settings.model_copy(update={"transcription_device": TranscriptionDevice.AUTO}))
    app.state.container.__dict__["hardware"] = no_gpu
    with TestClient(app) as test_client:
        yield test_client


def test_health_falls_back_to_cpu_without_gpu(cpu_only_client: TestClient) -> None:
    runtime = cpu_only_client.get("/api/v1/health").json()["transcription"]

    assert runtime["resolved_device"] == "cpu"
    assert runtime["compute_type"] == "int8"
    assert runtime["gpu"]["available"] is False
    assert runtime["gpu"]["name"] is None
    assert "CPU" in (runtime["fallback_reason"] or "")


def test_root_endpoint_describes_service(client: TestClient) -> None:
    payload = client.get("/").json()

    assert payload["service"] == "class-transcriber"
    assert payload["api"] == "/api/v1"
