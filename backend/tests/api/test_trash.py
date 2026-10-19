"""Tests de la API de la papelera."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.container import ServiceContainer
from app.main import create_app
from tests.conftest import FakeDiarizationService, FakeHardwareDetector, seed_container
from tests.services.test_library_repository import make_transcription


@pytest.fixture
def trashed(client: TestClient) -> dict[str, Any]:
    """Dos clases; una de ellas (con audio) ya enviada a la papelera."""
    container: ServiceContainer = client.app.state.container  # type: ignore[attr-defined]
    repository = container.transcription_repository
    repository.save(make_transcription("kept1"))
    repository.save(make_transcription("gone1", title="Clase borrada", subject="test_subject"))
    job = container.storage_paths.create_job_dirs("gone1")
    (job.audio_dir / "original.m4a").write_bytes(b"audio" * 10)
    entry = client.delete("/api/v1/transcriptions/gone1").json()
    return {"container": container, "entry": entry}


def test_list_shows_entries_with_retention_and_expiry(
    client: TestClient, trashed: dict[str, Any]
) -> None:
    payload = client.get("/api/v1/trash").json()

    assert payload["retention_days"] == 30
    [entry] = payload["entries"]
    assert entry["entry_id"] == trashed["entry"]["entry_id"]
    assert entry["kind"] == "transcription"
    assert entry["id"] == "gone1"
    assert entry["title"] == "Clase borrada"
    assert entry["subject"] == "test_subject"
    assert entry["items"] == ["audio", "transcripts"]
    assert entry["size_bytes"] > 0
    deleted = datetime.fromisoformat(entry["deleted_at"])
    expires = datetime.fromisoformat(entry["expires_at"])
    assert expires - deleted == timedelta(days=30)


def test_restore_brings_the_class_back(client: TestClient, trashed: dict[str, Any]) -> None:
    entry_id = trashed["entry"]["entry_id"]

    response = client.post(f"/api/v1/trash/{entry_id}/restore")

    assert response.status_code == 200
    assert response.json()["id"] == "gone1"
    assert client.get("/api/v1/transcriptions/gone1").status_code == 200
    assert client.get("/api/v1/transcriptions/gone1/audio").status_code == 200
    assert client.get("/api/v1/trash").json()["entries"] == []


def test_restore_never_overwrites(client: TestClient, trashed: dict[str, Any]) -> None:
    trashed["container"].transcription_repository.save(
        make_transcription("gone1", title="Otra con el mismo id")
    )

    response = client.post(f"/api/v1/trash/{trashed['entry']['entry_id']}/restore")

    assert response.status_code == 409
    assert response.json()["error"] == "TRASH_RESTORE_CONFLICT"
    assert client.get("/api/v1/transcriptions/gone1").json()["title"] == "Otra con el mismo id"
    assert len(client.get("/api/v1/trash").json()["entries"]) == 1


def test_purge_entry(client: TestClient, trashed: dict[str, Any]) -> None:
    entry_id = trashed["entry"]["entry_id"]

    assert client.delete(f"/api/v1/trash/{entry_id}").status_code == 204

    assert client.get("/api/v1/trash").json()["entries"] == []
    assert client.delete(f"/api/v1/trash/{entry_id}").status_code == 404
    assert client.get("/api/v1/transcriptions/gone1").status_code == 404


def test_empty_trash(client: TestClient, trashed: dict[str, Any]) -> None:
    client.delete("/api/v1/transcriptions/kept1")
    assert len(client.get("/api/v1/trash").json()["entries"]) == 2

    assert client.delete("/api/v1/trash").status_code == 204

    assert client.get("/api/v1/trash").json()["entries"] == []
    assert not any(trashed["container"].storage_paths.trash_root.iterdir())


def test_unknown_entry_is_404(client: TestClient) -> None:
    assert client.post("/api/v1/trash/nope1/restore").status_code == 404
    response = client.delete("/api/v1/trash/nope1")
    assert response.status_code == 404
    assert response.json()["error"] == "TRASH_ENTRY_NOT_FOUND"


@pytest.mark.parametrize("bad_id", ["..%2F..%2Fetc", "a%20b", "%2E%2E"])
def test_manipulated_entry_ids_are_404(client: TestClient, bad_id: str) -> None:
    assert client.post(f"/api/v1/trash/{bad_id}/restore").status_code == 404
    assert client.delete(f"/api/v1/trash/{bad_id}").status_code == 404


def test_startup_purges_only_expired_entries(
    settings: Settings, rtx_gpu: FakeHardwareDetector, fake_diarizer: FakeDiarizationService
) -> None:
    settings.ensure_directories()
    _write_entry(settings, "expired1", datetime.now(UTC) - timedelta(days=40))
    _write_entry(settings, "fresh1", datetime.now(UTC) - timedelta(days=3))

    app = create_app(settings)
    seed_container(app.state.container, hardware=rtx_gpu, diarizer=fake_diarizer)
    with TestClient(app) as client:
        ids = [e["entry_id"] for e in client.get("/api/v1/trash").json()["entries"]]

    assert ids == ["fresh1"]
    assert not (settings.trash_dir / "expired1").exists()
    assert (settings.trash_dir / "fresh1" / "manifest.json").exists()


def _write_entry(settings: Settings, entry_id: str, deleted_at: datetime) -> None:
    entry_dir = settings.trash_dir / entry_id
    (entry_dir / "transcripts").mkdir(parents=True)
    (entry_dir / "transcripts" / "transcription.json").write_text("{}", encoding="utf-8")
    (entry_dir / "manifest.json").write_text(
        json.dumps(
            {
                "entry_id": entry_id,
                "kind": "transcription",
                "id": "abc123",
                "title": "x",
                "deleted_at": deleted_at.isoformat(),
                "items": ["transcripts"],
            }
        ),
        encoding="utf-8",
    )
