"""Tests del motor de diarizacion sobre pyannote, con el pipeline simulado.

No se descarga ningun modelo: se inyecta un `pipeline_loader` falso que imita
la forma de la salida de pyannote (3.x y 4.x) y su hook de progreso.
"""

from __future__ import annotations

import wave
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from pydantic import SecretStr

from app.core.config import DiarizationDevice, Settings
from app.core.exceptions import DiarizationError
from app.models.hardware import GpuInfo
from app.models.media import MediaInfo, PreparedAudio
from app.services.diarization import pyannote_service as module
from app.services.diarization.base import DiarizationProgress, DisabledDiarizationService
from app.services.diarization.factory import create_diarization_service
from app.services.diarization.pyannote_service import PyannoteDiarizationService
from tests.conftest import FakeHardwareDetector

# -- Imitaciones minimas de los objetos de pyannote ------------------------------


class _Segment:
    def __init__(self, start: float, end: float) -> None:
        self.start = start
        self.end = end


class _Annotation:
    def __init__(self, turns: list[tuple[float, float, str]]) -> None:
        self._turns = turns

    def itertracks(self, yield_label: bool = False):
        for start, end, label in self._turns:
            yield _Segment(start, end), "track", label


class _Output4x:
    """pyannote.audio 4: objeto con diarizacion normal y exclusiva."""

    def __init__(self, turns: list[tuple[float, float, str]], exclusive: list | None) -> None:
        self.speaker_diarization = _Annotation(turns)
        self.exclusive_speaker_diarization = _Annotation(exclusive) if exclusive else None


class FakePipeline:
    def __init__(
        self,
        turns: list[tuple[float, float, str]],
        *,
        exclusive: list | None = None,
        legacy: bool = False,
        fail: Exception | None = None,
    ) -> None:
        self._turns = turns
        self._exclusive = exclusive
        self._legacy = legacy
        self._fail = fail
        self.device: Any = None
        self.received: dict | None = None

    def to(self, device: Any) -> FakePipeline:
        self.device = device
        return self

    def __call__(self, payload: dict, hook: Any = None) -> Any:
        self.received = payload
        if self._fail is not None:
            raise self._fail
        if hook is not None:
            hook("segmentation", None, file=None, total=4, completed=2)
            hook("segmentation", None, file=None, total=4, completed=4)
            hook("embeddings", None, file=None, total=2, completed=1)
            hook("embeddings", None, file=None, total=2, completed=2)
            hook("clustering", None)  # paso sin total
        if self._legacy:
            return _Annotation(self._turns)
        return _Output4x(self._turns, self._exclusive)


# -- Fixtures ---------------------------------------------------------------------


@pytest.fixture
def wav(tmp_path: Path) -> PreparedAudio:
    """WAV PCM16 mono de 2 s a 16 kHz, como el que produce FFmpeg."""
    path = tmp_path / "normalized.wav"
    samples = (np.sin(np.linspace(0, 200, 32_000)) * 12_000).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16_000)
        handle.writeframes(samples.tobytes())
    return PreparedAudio(
        path=path,
        source_info=MediaInfo(path=path, duration_seconds=2.0),
        sample_rate=16_000,
        channels=1,
    )


@pytest.fixture
def diarization_settings(settings: Settings) -> Settings:
    return settings.model_copy(update={"hf_token": SecretStr("hf_test_token_123")})


def _service(
    settings: Settings, pipeline: FakePipeline | None, *, installed: bool = True
) -> PyannoteDiarizationService:
    detector = FakeHardwareDetector(GpuInfo(available=True, torch_installed=True))
    service = PyannoteDiarizationService(
        settings, detector, pipeline_loader=lambda model, token: pipeline
    )
    if installed:
        service.__class__.installed = property(lambda self: True)  # type: ignore[assignment]
    return service


@pytest.fixture(autouse=True)
def _restore_installed() -> Any:
    original = PyannoteDiarizationService.installed
    yield
    PyannoteDiarizationService.installed = original  # type: ignore[assignment]


# -- Disponibilidad ---------------------------------------------------------------


def test_unavailable_without_dependencies(diarization_settings: Settings) -> None:
    service = _service(diarization_settings, None, installed=False)
    service.__class__.installed = property(lambda self: False)  # type: ignore[assignment]

    assert service.is_available() is False
    assert "requirements-diarization.txt" in (service.runtime_issue() or "")


def test_unavailable_without_token(settings: Settings) -> None:
    service = _service(settings, FakePipeline([]))

    assert service.token_configured is False
    assert service.is_available() is False
    assert "HF_TOKEN" in (service.runtime_issue() or "")


def test_disabled_by_configuration(settings: Settings, rtx_gpu: FakeHardwareDetector) -> None:
    disabled = settings.model_copy(update={"diarization_enabled": False})

    service = create_diarization_service(disabled, rtx_gpu)

    assert isinstance(service, DisabledDiarizationService)
    assert service.is_available() is False
    assert "DIARIZATION_ENABLED" in (service.runtime_issue() or "")


def test_diarize_refuses_when_unavailable(settings: Settings, wav: PreparedAudio) -> None:
    service = _service(settings, FakePipeline([]))  # sin token

    with pytest.raises(DiarizationError):
        service.diarize(wav)


def test_describe_never_exposes_the_token(diarization_settings: Settings) -> None:
    description = _service(diarization_settings, FakePipeline([])).describe()

    assert description["token_configured"] is True
    assert "hf_test_token_123" not in repr(description)
    assert "hf_test_token_123" not in repr(diarization_settings)


# -- Diarizacion ------------------------------------------------------------------


def test_diarize_adapts_pyannote_4_output(
    diarization_settings: Settings, wav: PreparedAudio
) -> None:
    pipeline = FakePipeline(
        [(0.0, 1.2, "SPEAKER_00"), (1.0, 2.0, "SPEAKER_01")],
        exclusive=[(0.0, 1.1, "SPEAKER_00"), (1.1, 2.0, "SPEAKER_01")],
    )

    result = _service(diarization_settings, pipeline).diarize(wav)

    assert [t.speaker for t in result.turns] == ["SPEAKER_00", "SPEAKER_01"]
    assert result.exclusive_turns is not None
    assert result.exclusive_turns[0].end == 1.1
    assert result.overlap_detected is True  # 1.0 < 1.2
    assert result.speakers == ["SPEAKER_00", "SPEAKER_01"]
    assert result.engine == "pyannote"
    assert result.processing_seconds is not None


def test_diarize_adapts_pyannote_3_output(
    diarization_settings: Settings, wav: PreparedAudio
) -> None:
    pipeline = FakePipeline([(0.0, 1.0, "SPEAKER_00"), (1.0, 2.0, "SPEAKER_00")], legacy=True)

    result = _service(diarization_settings, pipeline).diarize(wav)

    assert len(result.turns) == 2
    assert result.exclusive_turns is None
    assert result.overlap_detected is False


def test_audio_is_passed_as_in_memory_waveform(
    diarization_settings: Settings, wav: PreparedAudio
) -> None:
    """No se depende de torchaudio: el WAV se lee con la biblioteca estandar."""
    pipeline = FakePipeline([(0.0, 2.0, "SPEAKER_00")])

    _service(diarization_settings, pipeline).diarize(wav)

    assert pipeline.received is not None
    assert pipeline.received["sample_rate"] == 16_000
    waveform = pipeline.received["waveform"]
    assert tuple(waveform.shape) == (1, 32_000)


def test_progress_hook_is_monotonic_and_bounded(
    diarization_settings: Settings, wav: PreparedAudio
) -> None:
    seen: list[DiarizationProgress] = []
    pipeline = FakePipeline([(0.0, 2.0, "SPEAKER_00")])

    _service(diarization_settings, pipeline).diarize(wav, seen.append)

    ratios = [p.ratio for p in seen]
    assert ratios == sorted(ratios)
    assert all(0.0 <= r <= 1.0 for r in ratios)
    assert seen[0].step == "segmentation"
    assert seen[-1].step == "clustering"
    assert ratios[-1] >= 0.95


def test_engine_failure_becomes_diarization_error(
    diarization_settings: Settings, wav: PreparedAudio
) -> None:
    pipeline = FakePipeline([], fail=RuntimeError("CUDA out of memory"))

    with pytest.raises(DiarizationError) as info:
        _service(diarization_settings, pipeline).diarize(wav)

    assert info.value.code == "DIARIZATION_FAILED"
    assert "CUDA out of memory" in (info.value.detail or "")


def test_loader_failure_hides_the_token(diarization_settings: Settings, wav: PreparedAudio) -> None:
    def _loader(model: str, token: str | None) -> Any:
        raise RuntimeError(f"401 for token {token}")

    detector = FakeHardwareDetector(GpuInfo(available=True))
    service = PyannoteDiarizationService(diarization_settings, detector, pipeline_loader=_loader)
    service.__class__.installed = property(lambda self: True)  # type: ignore[assignment]

    with pytest.raises(DiarizationError) as info:
        service.diarize(wav)

    assert "hf_test_token_123" not in (info.value.detail or "")
    assert "***" in (info.value.detail or "")


def test_release_drops_the_pipeline(diarization_settings: Settings, wav: PreparedAudio) -> None:
    pipeline = FakePipeline([(0.0, 2.0, "SPEAKER_00")])
    service = _service(diarization_settings, pipeline)
    service.diarize(wav)
    assert service._pipeline is not None

    service.release()
    service.release()  # idempotente

    assert service._pipeline is None


# -- Dispositivo ------------------------------------------------------------------


def test_device_follows_torch_not_ctranslate2(diarization_settings: Settings) -> None:
    """Que Faster-Whisper vea la GPU no significa que PyTorch la vea."""
    only_ctranslate = FakeHardwareDetector(GpuInfo(available=True, torch_cuda_available=False))
    both = FakeHardwareDetector(GpuInfo(available=True, torch_cuda_available=True))

    assert (
        PyannoteDiarizationService(diarization_settings, only_ctranslate).resolve_device() == "cpu"
    )
    assert PyannoteDiarizationService(diarization_settings, both).resolve_device() == "cuda"


def test_cpu_can_be_forced(diarization_settings: Settings) -> None:
    forced = diarization_settings.model_copy(update={"diarization_device": DiarizationDevice.CPU})
    both = FakeHardwareDetector(GpuInfo(available=True, torch_cuda_available=True))

    assert PyannoteDiarizationService(forced, both).resolve_device() == "cpu"


def test_waveform_loader_rejects_non_pcm16(tmp_path: Path) -> None:
    path = tmp_path / "bad.wav"
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(1)
        handle.setframerate(8_000)
        handle.writeframes(b"\x00" * 100)

    with pytest.raises(DiarizationError):
        module._load_waveform(path)
