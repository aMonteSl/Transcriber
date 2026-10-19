"""Tests de la deteccion de un motor instalado pero que no se puede cargar."""

from __future__ import annotations

import builtins
from collections.abc import Iterator

import pytest

from app.core.config import Settings
from app.models.hardware import GpuInfo
from app.services.transcription import availability
from app.services.transcription.device import DeviceSelection
from app.services.transcription.faster_whisper_service import FasterWhisperTranscriptionService

#: Lo que dice Windows cuando el Control de aplicaciones bloquea la DLL.
BLOCKED = (
    "DLL load failed while importing _ext: Una directiva de Control de "
    "aplicaciones bloqueo este archivo."
)


@pytest.fixture(autouse=True)
def _clear_cache() -> Iterator[None]:
    availability.reset_cache()
    yield
    availability.reset_cache()


def fail_import(monkeypatch: pytest.MonkeyPatch, message: str) -> None:
    real_import = builtins.__import__

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "faster_whisper" or name.startswith("faster_whisper."):
            raise ImportError(message)
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(builtins, "__import__", fake_import)


def service(settings: Settings) -> FasterWhisperTranscriptionService:
    instance = FasterWhisperTranscriptionService(settings)
    instance._selection = DeviceSelection(
        requested_device="cpu", device="cpu", compute_type="int8", gpu=GpuInfo(available=False)
    )
    return instance


def test_blocked_engine_is_not_available_and_explains_why(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_import(monkeypatch, BLOCKED)

    probe = availability.probe_engine()

    assert not probe.ok
    assert probe.blocked
    assert "Control de aplicaciones" in (probe.detail or "")
    assert "Seguridad de Windows" in (probe.detail or "")

    engine = service(settings)
    assert engine.is_available() is False
    assert "Control de aplicaciones" in (engine.runtime_issue() or "")


def test_other_import_errors_point_at_the_launcher(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_import(monkeypatch, "No module named 'ctranslate2'")

    probe = availability.probe_engine()

    assert not probe.ok
    assert not probe.blocked
    assert "start.ps1" in (probe.detail or "")


def test_a_working_engine_reports_no_problem(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(availability, "_probe", lambda: availability.EngineProbe(ok=True))

    engine = service(settings)

    assert availability.probe_engine().ok
    assert engine.runtime_issue() is None
    assert engine.is_available() is True


def test_the_result_is_cached_until_it_is_refreshed(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def counting() -> availability.EngineProbe:
        calls.append(1)
        return availability.EngineProbe(ok=True)

    monkeypatch.setattr(availability, "_probe", counting)

    availability.probe_engine()
    availability.probe_engine()
    assert len(calls) == 1

    availability.probe_engine(refresh=True)
    assert len(calls) == 2
