"""Tests de la API de subida de clases: validacion, contratos y trabajos."""

from __future__ import annotations

import io
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.container import ServiceContainer
from app.core.exceptions import AudioProcessingError
from app.models.job import JobStage
from app.models.media import MediaInfo
from app.schemas.job import JobResponse
from tests.conftest import AUDIO_DURATION


def _upload(
    client: TestClient,
    filename: str,
    content: bytes = b"fake-audio",
    **fields: str,
):
    return client.post(
        "/api/v1/transcriptions",
        files={"file": (filename, io.BytesIO(content), "application/octet-stream")},
        data={"subject": "test_subject", **fields},
    )


def _fake_inspect(path: Path) -> MediaInfo:
    return MediaInfo(
        path=path,
        duration_seconds=AUDIO_DURATION,
        has_audio_stream=True,
        size_bytes=path.stat().st_size if path.exists() else 0,
        tags={},
    )


def _disable_processing(client: TestClient) -> ServiceContainer:
    """Sin FFmpeg ni motor real: ffprobe falso en la subida y trabajos que no corren."""
    container: ServiceContainer = client.app.state.container  # type: ignore[attr-defined]
    container.audio_service.inspect = _fake_inspect  # type: ignore[method-assign]
    container.transcription_workflow.run = lambda job_id, source_path=None: None  # type: ignore[method-assign]
    return container


def _nothing_stored(container: ServiceContainer) -> bool:
    audio_root = container.storage_paths.audio_root
    transcripts_root = container.storage_paths.transcripts_root
    return not any(audio_root.iterdir()) and not any(transcripts_root.iterdir())


# -- Validacion de entrada ---------------------------------------------------


def test_rejects_unsupported_extension(client: TestClient) -> None:
    response = _upload(client, "apuntes.pdf")

    assert response.status_code == 415
    body = response.json()
    assert body["error"] == "UNSUPPORTED_MEDIA_TYPE"
    assert ".mp3" in body["detail"]
    assert ".ogg" in body["detail"]  # los .ogg se admiten


def test_rejects_file_without_extension(client: TestClient) -> None:
    assert _upload(client, "clase_sin_extension").status_code == 415


def test_rejects_file_over_max_size(client: TestClient) -> None:
    # El fixture limita la subida a 1 MB.
    response = _upload(client, "clase_01.mp3", content=b"0" * (2 * 1024 * 1024))

    assert response.status_code == 413
    assert response.json()["error"] == "FILE_TOO_LARGE"


def test_rejected_upload_leaves_no_files_no_class_and_no_job(client: TestClient) -> None:
    """Una subida rechazada no deja grabacion, ni ficha, ni trabajo."""
    container = _disable_processing(client)

    _upload(client, "clase_01.mp3", content=b"0" * (2 * 1024 * 1024))

    assert _nothing_stored(container)
    payload = client.get("/api/v1/transcriptions").json()
    assert payload == {"transcriptions": [], "jobs": []}


def test_upload_without_audio_stream_is_rejected_and_discarded(client: TestClient) -> None:
    container = _disable_processing(client)

    def _no_audio(path: Path) -> MediaInfo:
        raise AudioProcessingError("El archivo no contiene ninguna pista de audio.")

    container.audio_service.inspect = _no_audio  # type: ignore[method-assign]

    response = _upload(client, "clase_01.mp3")

    assert response.status_code == 422
    assert response.json()["error"] == "AUDIO_PROCESSING_FAILED"
    assert _nothing_stored(container)


def test_upload_to_an_unknown_subject_is_404_and_discarded(client: TestClient) -> None:
    container = _disable_processing(client)

    response = _upload(client, "clase_01.mp3", subject="no_existe")

    assert response.status_code == 404
    assert response.json()["error"] == "SUBJECT_NOT_FOUND"
    assert _nothing_stored(container)


def test_upload_with_an_unknown_model_is_422(client: TestClient) -> None:
    container = _disable_processing(client)

    response = _upload(client, "clase_01.mp3", model="gpt-whisper-9000")

    assert response.status_code == 422
    assert response.json()["error"] == "UNKNOWN_MODEL"
    assert _nothing_stored(container)


def test_requires_a_file(client: TestClient) -> None:
    assert client.post("/api/v1/transcriptions", data={"subject": "x"}).status_code == 422


# -- Alta de una clase -------------------------------------------------------


def test_upload_creates_the_class_and_queues_its_transcription(client: TestClient) -> None:
    container = _disable_processing(client)

    response = _upload(client, "clase_01.mp3", title="Clase 1", lecture="Tema 1")

    assert response.status_code == 202
    payload = response.json()
    assert payload["title"] == "Clase 1"
    assert payload["subject"] == "test_subject"
    assert payload["lecture"] == "Tema 1"
    assert payload["original_filename"] == "clase_01.mp3"
    assert payload["duration_seconds"] == AUDIO_DURATION
    assert payload["inbox"] is False
    assert payload["origin"]["operation"] == "upload"
    assert payload["transcription_status"] == "processing"
    assert payload["transcription"] is None
    job = payload["job"]
    assert job["kind"] == "transcribe"
    assert job["target_id"] == payload["id"]
    assert job["id"] != payload["id"]
    assert job["status"] == "queued"
    # La ficha existe en disco antes de transcribir.
    card = container.storage_paths.for_job(payload["id"]).recording_file
    assert card.is_file()
    assert container.transcription_repository.get_recording(payload["id"]).title == "Clase 1"
    assert container.job_registry.get(job["id"]).target_id == payload["id"]


def test_upload_keeps_the_file_modification_time_as_the_class_date(client: TestClient) -> None:
    _disable_processing(client)
    modified = datetime(2026, 9, 5, 12, 0, tzinfo=UTC)

    response = _upload(client, "clase_01.mp3", file_modified=str(int(modified.timestamp() * 1000)))

    assert response.status_code == 202
    assert response.json()["recorded_at"].startswith("2026-09-05T12:00:00")
    assert response.json()["recorded_at_source"] == "file_modified"


def test_upload_ignores_an_implausible_file_modification_time(client: TestClient) -> None:
    _disable_processing(client)
    year_1980 = int(datetime(1980, 1, 1, tzinfo=UTC).timestamp() * 1000)

    response = _upload(client, "clase_01.mp3", file_modified=str(year_1980))

    assert response.status_code == 202
    assert response.json()["recorded_at_source"] == "upload"


def test_upload_can_skip_the_transcription(client: TestClient) -> None:
    _disable_processing(client)

    response = _upload(client, "clase_01.mp3", transcribe="false")

    assert response.status_code == 202
    assert response.json()["job"] is None
    assert response.json()["transcription_status"] == "untranscribed"
    payload = client.get("/api/v1/transcriptions").json()
    assert payload["jobs"] == []
    assert [c["transcription_status"] for c in payload["transcriptions"]] == ["untranscribed"]
    assert payload["transcriptions"][0]["version_count"] == 0


def test_upload_to_the_inbox_is_unclassified_and_untranscribed(client: TestClient) -> None:
    _disable_processing(client)

    response = _upload(client, "clase_01.mp3", inbox="true", transcribe="false")

    assert response.status_code == 202
    body = response.json()
    assert body["inbox"] is True
    assert body["subject"] is None  # la bandeja no clasifica
    assert client.get("/api/v1/transcriptions").json()["transcriptions"] == []
    inbox = client.get("/api/v1/transcriptions", params={"inbox": "true"}).json()
    assert [c["id"] for c in inbox["transcriptions"]] == [body["id"]]
    assert client.get("/api/v1/subjects").json()["subjects"][0]["transcription_count"] == 0


def test_upload_can_choose_the_whisper_model(client: TestClient) -> None:
    container = _disable_processing(client)

    response = _upload(client, "clase_01.mp3", model="small")

    assert response.status_code == 202
    job_id = response.json()["job"]["id"]
    assert container.job_registry.get(job_id).model == "small"


# -- Trabajos ------------------------------------------------------------------


def test_unknown_class_returns_404(client: TestClient) -> None:
    response = client.get("/api/v1/transcriptions/no-existe")

    assert response.status_code == 404
    assert response.json()["error"] == "TRANSCRIPTION_NOT_FOUND"


def test_library_is_empty_initially(client: TestClient) -> None:
    assert client.get("/api/v1/transcriptions").json() == {"transcriptions": [], "jobs": []}


def test_job_response_exposes_progress_fields(client: TestClient) -> None:
    """El contrato que sondea el frontend cada 1-2 s."""
    container: ServiceContainer = client.app.state.container  # type: ignore[attr-defined]
    job = container.transcription_workflow.create_job(filename="clase_01.m4a", target_id="clase1")
    container.job_registry.advance(
        job.id,
        JobStage.TRANSCRIBING,
        ratio=0.641,
        processed_seconds=3433.2,
        duration_seconds=5362.5,
    )

    payload = client.get(f"/api/v1/jobs/{job.id}").json()

    assert payload["id"] == job.id
    assert payload["kind"] == "transcribe"
    assert payload["target_id"] == "clase1"
    assert payload["status"] == "processing"
    assert payload["stage"] == "transcribing"
    assert 0.0 <= payload["progress"] <= 100.0
    assert payload["processed_seconds"] == 3433.2
    assert payload["duration_seconds"] == 5362.5
    assert payload["error"] is None
    assert payload["transcription"] is None


def test_job_response_schema_covers_every_field() -> None:
    """El esquema publico no debe filtrar detalles internos."""
    fields = set(JobResponse.model_fields)

    assert {
        "id",
        "kind",
        "operation",
        "filename",
        "status",
        "stage",
        "progress",
        "processed_seconds",
        "duration_seconds",
        "processing_seconds",
        "target_id",
        "source_ids",
        "product_ids",
        "error",
    } <= fields


def test_export_while_the_first_transcription_runs_is_409(client: TestClient) -> None:
    _disable_processing(client)
    created = _upload(client, "clase_01.mp3").json()
    container: ServiceContainer = client.app.state.container  # type: ignore[attr-defined]
    container.job_registry.advance(created["job"]["id"], JobStage.TRANSCRIBING, ratio=0.5)

    response = client.get(f"/api/v1/transcriptions/{created['id']}/export?format=md")

    assert response.status_code == 409
    assert response.json()["error"] == "TRANSCRIPTION_NOT_READY"
    assert (
        client.get(f"/api/v1/transcriptions/{created['id']}").json()["job"]["id"]
        == (created["job"]["id"])
    )


def test_export_of_an_untranscribed_class_is_404_missing(client: TestClient) -> None:
    _disable_processing(client)
    created = _upload(client, "clase_01.mp3", transcribe="false").json()

    response = client.get(f"/api/v1/transcriptions/{created['id']}/export?format=md")

    assert response.status_code == 404
    assert response.json()["error"] == "TRANSCRIPTION_MISSING"
