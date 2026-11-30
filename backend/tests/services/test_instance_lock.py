"""Tests del cerrojo de instancia y de como condiciona la limpieza de arranque."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.storage.instance_lock import LOCK_FILE_NAME, InstanceLock
from app.services.storage.paths import StoragePaths
from tests.conftest import FakeHardwareDetector, seed_container


def test_second_lock_on_the_same_file_is_refused(tmp_path: Path) -> None:
    first = InstanceLock(tmp_path / LOCK_FILE_NAME)
    second = InstanceLock(tmp_path / LOCK_FILE_NAME)

    assert first.acquire() is True
    assert first.held
    assert second.acquire() is False
    assert not second.held

    first.release()
    assert second.acquire() is True
    second.release()


def test_acquire_and_release_are_idempotent(tmp_path: Path) -> None:
    lock = InstanceLock(tmp_path / "data" / LOCK_FILE_NAME)  # crea la carpeta

    assert lock.acquire() is True
    assert lock.acquire() is True
    lock.release()
    lock.release()
    assert not lock.held


def test_unusable_lock_path_is_treated_as_not_acquired(tmp_path: Path) -> None:
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x", encoding="utf-8")

    lock = InstanceLock(blocker / LOCK_FILE_NAME)

    assert lock.acquire() is False


def _seed_in_flight_job(settings: Settings) -> Path:
    """Temporal de un trabajo que otro backend tendria a medias."""
    settings.ensure_directories()
    job = StoragePaths(settings).create_job_dirs("job1")
    wav = job.temp_dir / "normalized.wav"
    wav.write_bytes(b"wav")
    return wav


def _run_lifespan(settings: Settings, no_gpu: FakeHardwareDetector) -> None:
    app = create_app(settings)
    seed_container(app.state.container, hardware=no_gpu)
    with TestClient(app) as client:
        assert client.get("/").status_code == 200


def test_startup_cleanup_runs_when_this_is_the_only_backend(
    settings: Settings, no_gpu: FakeHardwareDetector
) -> None:
    wav = _seed_in_flight_job(settings)

    _run_lifespan(settings, no_gpu)

    assert not wav.exists()


def test_startup_cleanup_is_skipped_while_another_backend_holds_the_data(
    settings: Settings, no_gpu: FakeHardwareDetector
) -> None:
    wav = _seed_in_flight_job(settings)
    other_backend = InstanceLock(settings.data_dir / LOCK_FILE_NAME)
    assert other_backend.acquire()

    try:
        _run_lifespan(settings, no_gpu)
        assert wav.exists(), "la limpieza borro los temporales de otro backend vivo"
    finally:
        other_backend.release()

    # Con el otro cerrado, el siguiente arranque ya limpia con normalidad.
    _run_lifespan(settings, no_gpu)
    assert not wav.exists()


def test_startup_survives_a_failing_cleanup(
    settings: Settings, no_gpu: FakeHardwareDetector, monkeypatch
) -> None:
    app = create_app(settings)
    container = seed_container(app.state.container, hardware=no_gpu)

    def boom() -> None:
        raise PermissionError("archivo en uso")

    monkeypatch.setattr(container.cleanup_service, "cleanup_orphans", boom)

    with TestClient(app) as client:
        assert client.get("/").status_code == 200
