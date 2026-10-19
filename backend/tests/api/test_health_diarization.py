"""`/health` describe la diarizacion sin exponer jamas el token."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.main import create_app
from tests.conftest import FakeDiarizationService, FakeHardwareDetector, seed_container


def test_health_reports_diarization_block(client: TestClient) -> None:
    payload = client.get("/api/v1/health").json()

    diarization = payload["diarization"]
    assert diarization["enabled"] is True
    assert diarization["available"] is True
    assert diarization["engine"] == "fake-diarizer"
    assert diarization["model"] == "fake-model"
    assert diarization["gpu_available"] is True  # torch ve la GPU en el fixture
    assert payload["transcription"]["gpu_available"] is True
    expected = (
        "ok"
        if payload["ffmpeg"]["available"] and payload["transcription"]["available"]
        else "degraded"
    )
    assert payload["status"] == expected


@pytest.fixture
def unavailable_client(settings: Settings, rtx_gpu: FakeHardwareDetector) -> Iterator[TestClient]:
    app = create_app(settings)
    seed_container(
        app.state.container,
        hardware=rtx_gpu,
        diarizer=FakeDiarizationService(available=False, issue="Falta HF_TOKEN en backend/.env."),
    )
    with TestClient(app) as test_client:
        yield test_client


def test_missing_diarization_does_not_degrade_the_service(unavailable_client: TestClient) -> None:
    payload = unavailable_client.get("/api/v1/health").json()

    # Transcribir sigue siendo posible: la diarizacion no cambia el estado global.
    expected = (
        "ok"
        if payload["ffmpeg"]["available"] and payload["transcription"]["available"]
        else "degraded"
    )
    assert payload["status"] == expected
    assert payload["diarization"]["available"] is False
    assert "HF_TOKEN" in payload["diarization"]["detail"]


def test_real_pyannote_service_reports_token_state_without_value(
    settings: Settings, rtx_gpu: FakeHardwareDetector
) -> None:
    secret = "hf_super_secret_token"
    app = create_app(settings.model_copy(update={"hf_token": SecretStr(secret)}))
    seed_container(app.state.container, hardware=rtx_gpu)
    with TestClient(app) as test_client:
        response = test_client.get("/api/v1/health")

    assert secret not in response.text
    assert response.json()["diarization"]["token_configured"] is True


def test_separate_gpu_flags_for_each_runtime(settings: Settings) -> None:
    from app.models.hardware import GpuInfo

    only_ctranslate = FakeHardwareDetector(GpuInfo(available=True, torch_cuda_available=False))
    app = create_app(settings)
    seed_container(app.state.container, hardware=only_ctranslate, diarizer=FakeDiarizationService())
    with TestClient(app) as test_client:
        payload = test_client.get("/api/v1/health").json()

    assert payload["transcription"]["gpu_available"] is True
    assert payload["diarization"]["gpu_available"] is False
