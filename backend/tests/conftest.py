"""Fixtures compartidas por los tests."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import AppEnv, Settings, TranscriptionDevice
from app.core.container import ServiceContainer, build_container
from app.core.exceptions import DiarizationError
from app.main import create_app
from app.models.diarization import DiarizationResult, SpeechTurn, has_overlap
from app.models.hardware import GpuInfo
from app.models.media import PreparedAudio
from app.services.diarization.base import (
    DiarizationProgress,
    DiarizationProgressCallback,
    DiarizationService,
)
from app.services.hardware.detector import HardwareDetector
from app.services.transcription import availability

#: Duracion de la "clase" de los tests (1 h 29 min 22 s).
AUDIO_DURATION = 5362.5


class FakeHardwareDetector(HardwareDetector):
    """Detector con un resultado fijo: los tests no dependen de la maquina."""

    def __init__(self, gpu: GpuInfo | None = None) -> None:
        self.gpu = gpu or GpuInfo(available=False)

    def detect_gpu(self) -> GpuInfo:
        return self.gpu

    def refresh(self) -> GpuInfo:
        return self.gpu


def lecture_turns() -> list[SpeechTurn]:
    """Clase magistral: SPEAKER_00 domina, dos alumnos intervienen."""
    return [
        SpeechTurn(start=0.0, end=2000.0, speaker="SPEAKER_00"),
        SpeechTurn(start=2000.0, end=2100.0, speaker="SPEAKER_01"),
        SpeechTurn(start=2100.0, end=4000.0, speaker="SPEAKER_00"),
        SpeechTurn(start=4000.0, end=4800.0, speaker="SPEAKER_02"),
        SpeechTurn(start=4800.0, end=AUDIO_DURATION, speaker="SPEAKER_00"),
    ]


class FakeDiarizationService(DiarizationService):
    """Motor de diarizacion falso: devuelve turnos fijos y emite progreso."""

    engine_name = "fake-diarizer"

    def __init__(
        self,
        turns: list[SpeechTurn] | None = None,
        *,
        available: bool = True,
        issue: str | None = None,
        fail: bool = False,
    ) -> None:
        self.turns = lecture_turns() if turns is None else turns
        self._available = available
        self._issue = issue
        self._fail = fail
        self.calls = 0
        self.released = 0
        self.events: list[str] = []

    def is_available(self) -> bool:
        return self._available

    def runtime_issue(self) -> str | None:
        if self._available:
            return None
        return self._issue or "pyannote.audio no esta instalado."

    def describe(self) -> dict[str, object]:
        return {
            "engine": self.engine_name,
            "available": self._available,
            "enabled": True,
            "installed": self._available,
            "token_configured": self._available,
            "model": "fake-model",
            "requested_device": "auto",
            "resolved_device": "cpu",
            "detail": self.runtime_issue(),
        }

    def diarize(
        self,
        audio: PreparedAudio,
        progress: DiarizationProgressCallback | None = None,
    ) -> DiarizationResult:
        self.calls += 1
        self.events.append("diarize")
        if self._fail:
            raise DiarizationError("El motor de diarizacion fallo.", detail="fallo simulado")
        if progress is not None:
            progress(DiarizationProgress(ratio=0.4, step="segmentation"))
            progress(DiarizationProgress(ratio=1.0, step="embeddings"))
        return DiarizationResult(
            turns=list(self.turns),
            exclusive_turns=None,
            engine=self.engine_name,
            model="fake-model",
            device="cpu",
            processing_seconds=0.05,
            overlap_detected=has_overlap(self.turns),
        )

    def release(self) -> None:
        self.released += 1
        self.events.append("release")


@pytest.fixture(autouse=True)
def engine_is_importable() -> Iterator[None]:
    """El motor se da por cargable salvo que el test diga lo contrario.

    `probe_engine()` importa faster-whisper de verdad, y en un equipo donde el
    sistema lo bloquee (o no este instalado) los tests que no van de eso
    fallarian sin motivo.
    """
    availability.set_probe(availability.EngineProbe(ok=True))
    yield
    availability.reset_cache()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Configuracion aislada que escribe unicamente en `tmp_path`."""
    subjects_dir = tmp_path / "subjects"
    (subjects_dir / "test_subject").mkdir(parents=True)
    (subjects_dir / "test_subject" / "config.yaml").write_text(
        "name: Asignatura de test\nlanguages:\n  - es\n  - en\n", encoding="utf-8"
    )
    (subjects_dir / "test_subject" / "vocabulary.txt").write_text(
        "# comentario\ngradient descent\nbackpropagation\nBGP\n", encoding="utf-8"
    )

    # `_env_file=None` aisla los tests del `.env` local del desarrollador.
    return Settings(
        _env_file=None,
        app_env=AppEnv.TEST,
        data_dir=tmp_path / "data",
        audio_dir=tmp_path / "data" / "audio",
        transcripts_dir=tmp_path / "data" / "transcripts",
        temp_dir=tmp_path / "data" / "temp",
        trash_dir=tmp_path / "data" / "trash",
        subjects_dir=subjects_dir,
        transcription_device=TranscriptionDevice.CPU,
        max_upload_size_mb=1,
        sanitize_max_size_mb=1,
        check_ffmpeg_on_startup=False,
        hf_token=None,
    )


@pytest.fixture
def no_gpu() -> FakeHardwareDetector:
    return FakeHardwareDetector(GpuInfo(available=False))


@pytest.fixture
def rtx_gpu() -> FakeHardwareDetector:
    return FakeHardwareDetector(
        GpuInfo(
            available=True,
            name="NVIDIA GeForce RTX 5060 Laptop GPU",
            device_count=1,
            source="nvidia-smi",
            torch_installed=True,
            torch_cuda_available=True,
            torch_version="2.11.0+cu128",
        )
    )


@pytest.fixture
def fake_diarizer() -> FakeDiarizationService:
    return FakeDiarizationService()


def seed_container(
    container: ServiceContainer,
    *,
    hardware: FakeHardwareDetector,
    diarizer: DiarizationService | None = None,
) -> ServiceContainer:
    """Siembra los `cached_property` del contenedor antes del primer acceso."""
    container.__dict__["hardware"] = hardware
    if diarizer is not None:
        container.__dict__["diarization_service"] = diarizer
    return container


@pytest.fixture
def container(
    settings: Settings, rtx_gpu: FakeHardwareDetector, fake_diarizer: FakeDiarizationService
) -> ServiceContainer:
    """Contenedor de servicios con hardware y diarizacion simulados."""
    return seed_container(build_container(settings), hardware=rtx_gpu, diarizer=fake_diarizer)


@pytest.fixture
def client(
    settings: Settings, rtx_gpu: FakeHardwareDetector, fake_diarizer: FakeDiarizationService
) -> Iterator[TestClient]:
    """Cliente HTTP contra una instancia aislada de la aplicacion."""
    app = create_app(settings)
    seed_container(app.state.container, hardware=rtx_gpu, diarizer=fake_diarizer)
    with TestClient(app) as test_client:
        yield test_client
