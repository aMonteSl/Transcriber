"""Tests de la API de biblioteca: listado, detalle, audio y exports."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.container import ServiceContainer
from app.main import create_app
from app.models.job import JobStage, TranscriptionJob
from app.models.recording import Recording
from tests.conftest import FakeDiarizationService, FakeHardwareDetector, seed_container
from tests.services.test_library_repository import make_transcription

# -- Listado --------------------------------------------------------------------


def test_list_returns_persisted_transcriptions_newest_first(
    client: TestClient, library: ServiceContainer
) -> None:
    payload = client.get("/api/v1/transcriptions").json()

    assert [t["id"] for t in payload["transcriptions"]] == ["newer1", "older1"]
    assert payload["jobs"] == []
    card = payload["transcriptions"][1]
    assert card["title"] == "OSPF y BGP"
    assert card["subject"] == "redes"
    assert card["transcription_status"] == "transcribed"
    assert card["version_count"] == 1
    assert card["inbox"] is False
    assert card["origin"] == "upload"
    assert card["job_id"] is None
    assert card["speaker_count"] == 4
    assert card["dominant_speaker"] == "SPEAKER_00"


def test_list_includes_live_jobs_but_not_completed_ones(
    client: TestClient, library: ServiceContainer
) -> None:
    workflow = library.transcription_workflow
    running = workflow.create_job(filename="en_curso.m4a")
    library.job_registry.advance(running.id, JobStage.TRANSCRIBING, ratio=0.5)

    payload = client.get("/api/v1/transcriptions").json()

    assert [j["id"] for j in payload["jobs"]] == [running.id]
    assert payload["jobs"][0]["status"] == "processing"


def test_list_can_be_filtered_by_subject(client: TestClient, library: ServiceContainer) -> None:
    workflow = library.transcription_workflow
    mine = workflow.create_job(filename="en_curso.m4a", subject="redes")
    other = workflow.create_job(filename="otra.m4a", subject="machine_learning")
    library.job_registry.advance(mine.id, JobStage.TRANSCRIBING, ratio=0.5)
    library.job_registry.advance(other.id, JobStage.TRANSCRIBING, ratio=0.5)

    payload = client.get("/api/v1/transcriptions", params={"subject": "redes"}).json()

    assert [t["id"] for t in payload["transcriptions"]] == ["older1"]
    assert [j["id"] for j in payload["jobs"]] == [mine.id]


def test_empty_subject_filter_means_everything(
    client: TestClient, library: ServiceContainer
) -> None:
    payload = client.get("/api/v1/transcriptions", params={"subject": ""}).json()

    assert [t["id"] for t in payload["transcriptions"]] == ["newer1", "older1"]


def test_cards_expose_the_date_of_the_class(client: TestClient, library: ServiceContainer) -> None:
    library.transcription_repository.save(
        make_transcription(
            "dated1",
            created_at=datetime(2026, 9, 12, tzinfo=UTC),
            recorded_at=datetime(2026, 9, 2, 9, 0, tzinfo=UTC),
        )
    )

    cards = client.get("/api/v1/transcriptions").json()["transcriptions"]

    by_id = {card["id"]: card for card in cards}
    assert by_id["dated1"]["recorded_at"].startswith("2026-09-02T09:00:00")
    assert by_id["dated1"]["recorded_at_source"] == "audio_metadata"
    assert by_id["older1"]["recorded_at"] is None
    # La clase del dia 2 se subio la ultima pero se dio la primera.
    assert [card["id"] for card in cards] == ["newer1", "older1", "dated1"]


def test_library_survives_a_backend_restart(client: TestClient, library: ServiceContainer) -> None:
    """Un nuevo proceso (nuevo contenedor) sigue viendo las clases en disco."""
    from app.core.container import build_container

    fresh = build_container(library.settings)

    assert [s.id for s in fresh.transcription_repository.list()] == ["newer1", "older1"]


# -- Detalle --------------------------------------------------------------------


def test_detail_of_a_persisted_class(client: TestClient, library: ServiceContainer) -> None:
    payload = client.get("/api/v1/transcriptions/newer1").json()

    assert payload["transcription_status"] == "transcribed"
    assert payload["job"] is None
    assert payload["last_error"] is None
    assert payload["title"] == "Clase 03 - Redes neuronales"
    assert payload["original_filename"] == "clase03.m4a"
    assert payload["duration_seconds"] == 5362.0
    assert payload["inbox"] is False
    assert payload["origin"]["operation"] == "upload"
    assert payload["professor_only"] is True
    assert [v["active"] for v in payload["versions"]] == [True]
    doc = payload["transcription"]
    assert doc["id"] == "newer1"
    assert doc["has_professor_view"] is True
    assert doc["primary_view"] == "professor"
    assert doc["diarization"]["dominant_speaker"] == "SPEAKER_00"
    assert doc["diarization"]["speaker_count"] == 4
    assert doc["audio"]["media_type"] == "audio/mp4"
    assert [s["speaker_role"] for s in doc["segments"]] == ["professor", "professor", "other"]


def test_detail_of_unknown_id_is_404(client: TestClient, library: ServiceContainer) -> None:
    response = client.get("/api/v1/transcriptions/nope1")

    assert response.status_code == 404
    assert response.json()["error"] == "TRANSCRIPTION_NOT_FOUND"


# -- Audio ----------------------------------------------------------------------


def test_audio_is_served_from_the_id_only(client: TestClient, library: ServiceContainer) -> None:
    response = client.get("/api/v1/transcriptions/newer1/audio")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("audio/mp4")
    assert response.headers.get("accept-ranges") == "bytes"
    assert int(response.headers["content-length"]) == 10_000
    assert "inline" in response.headers.get("content-disposition", "")


def test_audio_supports_http_range_requests(client: TestClient, library: ServiceContainer) -> None:
    """El navegador puede saltar al minuto 56 sin descargar toda la grabacion."""
    response = client.get("/api/v1/transcriptions/newer1/audio", headers={"Range": "bytes=100-199"})

    assert response.status_code == 206
    assert response.headers["content-range"] == "bytes 100-199/10000"
    assert len(response.content) == 100


def test_audio_range_beyond_file_is_416(client: TestClient, library: ServiceContainer) -> None:
    response = client.get(
        "/api/v1/transcriptions/newer1/audio", headers={"Range": "bytes=50000-60000"}
    )

    assert response.status_code == 416


def test_audio_missing_for_a_transcription_without_recording(
    client: TestClient, library: ServiceContainer
) -> None:
    response = client.get("/api/v1/transcriptions/older1/audio")

    assert response.status_code == 404
    assert response.json()["error"] == "TRANSCRIPTION_NOT_FOUND"


def test_audio_of_unknown_transcription_is_404(
    client: TestClient, library: ServiceContainer
) -> None:
    assert client.get("/api/v1/transcriptions/nope1/audio").status_code == 404


@pytest.mark.parametrize(
    "bad_id",
    ["..%2F..%2Fetc%2Fpasswd", "..", "%2E%2E%2F%2E%2E", "C%3A%5CWindows", "a%20b"],
)
def test_audio_rejects_manipulated_ids(
    client: TestClient, library: ServiceContainer, bad_id: str
) -> None:
    response = client.get(f"/api/v1/transcriptions/{bad_id}/audio")

    assert response.status_code in (400, 404)
    assert not response.headers.get("content-type", "").startswith("audio/")


def test_audio_never_accepts_a_path_parameter(
    client: TestClient, library: ServiceContainer
) -> None:
    """Un `?path=` se ignora: la ruta la decide el servidor."""
    response = client.get(
        "/api/v1/transcriptions/newer1/audio", params={"path": "C:/Windows/system.ini"}
    )

    assert response.status_code == 200
    assert int(response.headers["content-length"]) == 10_000


# -- Exports --------------------------------------------------------------------


def test_export_default_view_is_professor_when_confident(
    client: TestClient, library: ServiceContainer
) -> None:
    response = client.get("/api/v1/transcriptions/newer1/export?format=txt")

    assert response.status_code == 200
    assert "gradient descent" in response.text
    assert "Esto entra en el examen" not in response.text
    assert "profesor" in response.headers["content-disposition"]


def test_export_full_view_includes_students(client: TestClient, library: ServiceContainer) -> None:
    response = client.get("/api/v1/transcriptions/newer1/export?format=md&view=full")

    assert "Esto entra en el examen" in response.text
    assert "SPEAKER_02" in response.text
    assert "completa" in response.headers["content-disposition"]


@pytest.mark.parametrize("fmt", ["txt", "md", "json", "srt", "vtt"])
def test_all_formats_export(client: TestClient, library: ServiceContainer, fmt: str) -> None:
    assert client.get(f"/api/v1/transcriptions/newer1/export?format={fmt}").status_code == 200


def test_export_unknown_view_is_400(client: TestClient, library: ServiceContainer) -> None:
    response = client.get("/api/v1/transcriptions/newer1/export?format=md&view=alumnos")

    assert response.status_code == 400


# -- Edicion --------------------------------------------------------------------


def test_patch_title_updates_detail_list_and_exports(
    client: TestClient, library: ServiceContainer
) -> None:
    response = client.patch("/api/v1/transcriptions/newer1", json={"title": "Renombrada"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["title"] == "Renombrada"
    assert payload["transcription_status"] == "transcribed"
    assert payload["transcription"]["title"] == "Renombrada"
    # Primera edicion de una clase antigua: nace su ficha, con el mismo titulo.
    card = library.storage_paths.for_job("newer1").recording_file
    assert card.is_file()
    assert library.transcription_repository.get_recording("newer1").title == "Renombrada"
    cards = client.get("/api/v1/transcriptions").json()["transcriptions"]
    assert {c["id"]: c["title"] for c in cards}["newer1"] == "Renombrada"
    assert client.get("/api/v1/transcriptions/newer1").json()["title"] == "Renombrada"
    export = client.get("/api/v1/transcriptions/newer1/export?format=md&view=full")
    assert "# Renombrada" in export.text
    stored = library.transcription_repository.transcript_dir("newer1") / "full.md"
    assert "# Renombrada" in stored.read_text(encoding="utf-8")


def test_patch_subject_and_lecture(client: TestClient, library: ServiceContainer) -> None:
    response = client.patch(
        "/api/v1/transcriptions/newer1", json={"subject": "test_subject", "lecture": " Tema 4 "}
    )

    assert response.status_code == 200
    assert response.json()["subject"] == "test_subject"
    assert response.json()["lecture"] == "Tema 4"

    cleared = client.patch("/api/v1/transcriptions/newer1", json={"subject": None, "lecture": ""})

    assert cleared.status_code == 200
    assert cleared.json()["subject"] is None
    assert cleared.json()["lecture"] is None
    assert library.transcription_repository.get("newer1").subject is None


def test_patch_with_an_unknown_subject_is_404(
    client: TestClient, library: ServiceContainer
) -> None:
    response = client.patch("/api/v1/transcriptions/newer1", json={"subject": "no_existe"})

    assert response.status_code == 404
    assert response.json()["error"] == "SUBJECT_NOT_FOUND"
    assert library.transcription_repository.get("newer1").subject == "machine_learning"


def test_patch_blank_title_is_422(client: TestClient, library: ServiceContainer) -> None:
    assert client.patch("/api/v1/transcriptions/newer1", json={"title": "   "}).status_code == 422
    assert client.patch("/api/v1/transcriptions/newer1", json={"title": None}).status_code == 422


def test_patch_unknown_transcription_is_404(client: TestClient, library: ServiceContainer) -> None:
    assert client.patch("/api/v1/transcriptions/nope1", json={"title": "x"}).status_code == 404


def test_patch_without_changes_returns_the_document_untouched(
    client: TestClient, library: ServiceContainer
) -> None:
    response = client.patch("/api/v1/transcriptions/newer1", json={})

    assert response.status_code == 200
    assert response.json()["title"] == "Clase 03 - Redes neuronales"


def test_patch_a_class_being_processed_is_409(
    client: TestClient, library: ServiceContainer
) -> None:
    job = library.transcription_workflow.create_job(filename="en_curso.m4a", target_id="newer1")
    library.job_registry.advance(job.id, JobStage.TRANSCRIBING, ratio=0.5)

    response = client.patch("/api/v1/transcriptions/newer1", json={"title": "x"})

    assert response.status_code == 409
    assert response.json()["error"] == "TRANSCRIPTION_NOT_READY"
    detail = client.get("/api/v1/transcriptions/newer1").json()
    assert detail["transcription_status"] == "processing"
    assert detail["job"]["id"] == job.id


def test_patch_can_move_a_recording_out_of_the_inbox(
    client: TestClient, library: ServiceContainer
) -> None:
    library.transcription_repository.save_recording(
        Recording(id="inbox1", original_filename="suelta.mp3", inbox=True)
    )
    assert [c["id"] for c in client.get("/api/v1/transcriptions").json()["transcriptions"]] == [
        "newer1",
        "older1",
    ]

    response = client.patch(
        "/api/v1/transcriptions/inbox1",
        json={"inbox": False, "subject": "test_subject", "title": "Clasificada"},
    )

    assert response.status_code == 200
    assert response.json()["inbox"] is False
    assert response.json()["subject"] == "test_subject"
    assert response.json()["transcription_status"] == "untranscribed"
    ids = [c["id"] for c in client.get("/api/v1/transcriptions").json()["transcriptions"]]
    assert "inbox1" in ids
    assert client.get("/api/v1/transcriptions", params={"inbox": "true"}).json() == {
        "transcriptions": [],
        "jobs": [],
    }


# -- Borrado --------------------------------------------------------------------


def test_delete_moves_the_class_to_the_trash(client: TestClient, library: ServiceContainer) -> None:
    response = client.delete("/api/v1/transcriptions/newer1")

    assert response.status_code == 200
    entry = response.json()
    assert entry["kind"] == "transcription"
    assert entry["id"] == "newer1"
    assert entry["title"] == "Clase 03 - Redes neuronales"
    assert entry["items"] == ["audio", "transcripts"]
    assert entry["expires_at"] is not None
    assert client.get("/api/v1/transcriptions/newer1").status_code == 404
    assert client.get("/api/v1/transcriptions/newer1/audio").status_code == 404
    ids = [t["id"] for t in client.get("/api/v1/transcriptions").json()["transcriptions"]]
    assert ids == ["older1"]
    trash = client.get("/api/v1/trash").json()
    assert [e["entry_id"] for e in trash["entries"]] == [entry["entry_id"]]


def test_delete_unknown_transcription_is_404(client: TestClient, library: ServiceContainer) -> None:
    assert client.delete("/api/v1/transcriptions/nope1").status_code == 404


def test_delete_a_class_being_processed_is_409(
    client: TestClient, library: ServiceContainer
) -> None:
    job = library.transcription_workflow.create_job(filename="en_curso.m4a", target_id="newer1")
    library.job_registry.advance(job.id, JobStage.TRANSCRIBING, ratio=0.5)

    assert client.delete("/api/v1/transcriptions/newer1").status_code == 409


def test_delete_an_untranscribed_recording(client: TestClient, library: ServiceContainer) -> None:
    library.transcription_repository.save_recording(
        Recording(id="solo1", original_filename="suelta.mp3", title="Suelta")
    )
    (library.storage_paths.for_job("solo1").audio_dir / "original.mp3").write_bytes(b"x")

    response = client.delete("/api/v1/transcriptions/solo1")

    assert response.status_code == 200
    assert response.json()["items"] == ["audio"]
    assert response.json()["title"] == "Suelta"
    assert client.get("/api/v1/transcriptions/solo1").status_code == 404


def test_delete_forgets_the_in_memory_copy(client: TestClient, library: ServiceContainer) -> None:
    """Tras borrar, el detalle no debe resucitar desde el registro de trabajos."""
    document = library.transcription_repository.get("newer1")
    library.job_registry.add(TranscriptionJob(id="newer1", filename="clase03.m4a"))
    library.job_registry.apply("newer1", lambda job: job.mark_completed(document))
    assert client.get("/api/v1/transcriptions/newer1").status_code == 200

    assert client.delete("/api/v1/transcriptions/newer1").status_code == 200

    assert client.get("/api/v1/transcriptions/newer1").status_code == 404


# -- Persistencia --------------------------------------------------------------


def test_subjects_and_trash_survive_a_backend_restart(
    client: TestClient,
    library: ServiceContainer,
    settings: Settings,
    rtx_gpu: FakeHardwareDetector,
    fake_diarizer: FakeDiarizationService,
) -> None:
    """Otro dia, otro proceso: asignaturas creadas, clases y papelera siguen ahi."""
    created = client.post("/api/v1/subjects", json={"name": "Sistemas de Comunicación"})
    assert created.status_code == 201
    entry = client.delete("/api/v1/transcriptions/newer1").json()

    app = create_app(settings)
    seed_container(app.state.container, hardware=rtx_gpu, diarizer=fake_diarizer)
    with TestClient(app) as fresh:
        ids = [s["id"] for s in fresh.get("/api/v1/subjects").json()["subjects"]]
        assert "sistemas_de_comunicacion" in ids
        entries = fresh.get("/api/v1/trash").json()["entries"]
        assert [e["entry_id"] for e in entries] == [entry["entry_id"]]
        assert fresh.post(f"/api/v1/trash/{entry['entry_id']}/restore").status_code == 200
        cards = fresh.get("/api/v1/transcriptions").json()["transcriptions"]
        assert [c["id"] for c in cards] == ["newer1", "older1"]
        assert fresh.get("/api/v1/transcriptions/newer1/audio").status_code == 200


# -- Transcribir y versiones ------------------------------------------------------


def _quiet_workflow(container: ServiceContainer) -> list[str]:
    """Los trabajos no corren de verdad; se apunta que se pidieron."""
    launched: list[str] = []
    container.transcription_workflow.run = lambda job_id, source_path=None: launched.append(job_id)  # type: ignore[method-assign]
    return launched


def test_transcribe_endpoint_queues_a_job_on_the_class(
    client: TestClient, library: ServiceContainer
) -> None:
    launched = _quiet_workflow(library)

    response = client.post(
        "/api/v1/transcriptions/newer1/transcribe", json={"model": "small", "professor_only": False}
    )

    assert response.status_code == 202
    job = response.json()
    assert job["kind"] == "transcribe"
    assert job["target_id"] == "newer1"
    assert job["model"] == "small"
    assert job["professor_only"] is False
    assert job["status"] == "queued"
    assert launched == [job["id"]]
    detail = client.get("/api/v1/transcriptions/newer1").json()
    assert detail["transcription_status"] == "processing"
    assert detail["job"]["id"] == job["id"]
    assert detail["transcription"]["title"] == "Clase 03 - Redes neuronales"  # la activa sigue


@pytest.mark.parametrize(("sent", "stored"), [("EN", "en"), ("auto", None), ("", None)])
def test_transcribe_endpoint_accepts_a_language(
    client: TestClient, library: ServiceContainer, sent: str, stored: str | None
) -> None:
    _quiet_workflow(library)

    response = client.post("/api/v1/transcriptions/newer1/transcribe", json={"language": sent})

    assert response.status_code == 202
    assert response.json()["language"] == stored


def test_transcribe_with_an_unknown_language_is_422(
    client: TestClient, library: ServiceContainer
) -> None:
    response = client.post("/api/v1/transcriptions/newer1/transcribe", json={"language": "xx"})

    assert response.status_code == 422
    assert response.json()["error"] == "UNKNOWN_LANGUAGE"


def test_transcribe_twice_is_409(client: TestClient, library: ServiceContainer) -> None:
    _quiet_workflow(library)
    assert client.post("/api/v1/transcriptions/newer1/transcribe", json={}).status_code == 202

    response = client.post("/api/v1/transcriptions/newer1/transcribe", json={})

    assert response.status_code == 409
    assert response.json()["error"] == "OPERATION_CONFLICT"


def test_transcribe_without_recording_is_404(client: TestClient, library: ServiceContainer) -> None:
    response = client.post("/api/v1/transcriptions/older1/transcribe", json={})

    assert response.status_code == 404
    assert response.json()["error"] == "TRANSCRIPTION_NOT_FOUND"


def test_transcribe_with_an_unknown_model_is_422(
    client: TestClient, library: ServiceContainer
) -> None:
    response = client.post("/api/v1/transcriptions/newer1/transcribe", json={"model": "nope"})

    assert response.status_code == 422
    assert response.json()["error"] == "UNKNOWN_MODEL"


def test_failed_transcription_is_visible_on_the_class(
    client: TestClient, library: ServiceContainer
) -> None:
    _quiet_workflow(library)
    library.transcription_repository.save_recording(
        Recording(id="nueva1", original_filename="nueva.mp3")
    )
    (library.storage_paths.for_job("nueva1").audio_dir / "original.mp3").write_bytes(b"x")
    job = client.post("/api/v1/transcriptions/nueva1/transcribe", json={}).json()
    library.job_registry.apply(job["id"], lambda j: j.mark_failed("TRANSCRIPTION_FAILED", "Fallo."))

    detail = client.get("/api/v1/transcriptions/nueva1").json()
    cards = client.get("/api/v1/transcriptions").json()["transcriptions"]

    assert detail["transcription_status"] == "failed"
    assert detail["job"] is None
    assert detail["last_error"] == {"code": "TRANSCRIPTION_FAILED", "message": "Fallo."}
    card = next(c for c in cards if c["id"] == "nueva1")
    assert card["transcription_status"] == "failed"
    assert card["last_error"]["code"] == "TRANSCRIPTION_FAILED"
    # Se puede reintentar sin volver a subir.
    assert client.post("/api/v1/transcriptions/nueva1/transcribe", json={}).status_code == 202


def test_versions_can_be_listed_and_activated(
    client: TestClient, library: ServiceContainer
) -> None:
    repository = library.transcription_repository
    first = repository.get("newer1")
    second = make_transcription("newer1", title="Segunda pasada")
    second.metadata.model = "small"
    repository.save_version(second)

    listed = client.get("/api/v1/transcriptions/newer1/versions").json()["versions"]

    assert [(v["active"], v["model"]) for v in listed] == [(True, "small"), (False, "large-v3")]
    assert listed[1]["version_id"] == first.version_id

    activated = client.post(f"/api/v1/transcriptions/newer1/versions/{first.version_id}/activate")

    assert activated.status_code == 200
    payload = activated.json()
    assert payload["transcription"]["version_id"] == first.version_id
    assert payload["transcription"]["processing"]["model"] == "large-v3"
    assert [v["active"] for v in payload["versions"]] == [True, False]
    export = client.get("/api/v1/transcriptions/newer1/export?format=md&view=full")
    assert "# Clase 03 - Redes neuronales" in export.text


def test_activating_an_unknown_version_is_404(
    client: TestClient, library: ServiceContainer
) -> None:
    response = client.post("/api/v1/transcriptions/newer1/versions/nope1/activate")

    assert response.status_code == 404
    assert response.json()["error"] == "VERSION_NOT_FOUND"


def test_versions_of_an_unknown_class_is_404(client: TestClient, library: ServiceContainer) -> None:
    assert client.get("/api/v1/transcriptions/nope1/versions").status_code == 404


def test_audio_can_be_downloaded_as_an_attachment(
    client: TestClient, library: ServiceContainer
) -> None:
    response = client.get("/api/v1/transcriptions/newer1/audio", params={"download": "1"})

    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    assert "clase03.m4a" in response.headers["content-disposition"]
