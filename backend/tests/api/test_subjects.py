"""Tests de los endpoints de asignaturas."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.container import ServiceContainer
from app.models.job import JobStage
from tests.services.test_library_repository import make_transcription


def _container(client: TestClient) -> ServiceContainer:
    return client.app.state.container  # type: ignore[attr-defined]


def test_lists_subjects_from_disk(client: TestClient) -> None:
    payload = client.get("/api/v1/subjects").json()

    assert [subject["id"] for subject in payload["subjects"]] == ["test_subject"]
    subject = payload["subjects"][0]
    assert subject["name"] == "Asignatura de test"
    # El comentario del vocabulary.txt no cuenta como termino.
    assert subject["vocabulary_size"] == 3


def test_unknown_subject_returns_404(client: TestClient) -> None:
    response = client.get("/api/v1/subjects/inexistente")

    assert response.status_code == 404
    assert response.json()["error"] == "SUBJECT_NOT_FOUND"


# -- Crear -----------------------------------------------------------------------


def test_create_subject(client: TestClient) -> None:
    response = client.post(
        "/api/v1/subjects",
        json={
            "name": "Sistemas de Comunicación",
            "description": " Señales ",
            "vocabulary": ["OFDM", "ofdm", "", "QAM"],
        },
    )

    assert response.status_code == 201
    assert response.json() == {
        "id": "sistemas_de_comunicacion",
        "name": "Sistemas de Comunicación",
        "description": "Señales",
        "languages": ["es", "en"],
        "vocabulary_size": 2,
        "vocabulary": ["OFDM", "QAM"],
        "transcription_count": 0,
    }
    directory = _container(client).settings.subjects_dir / "sistemas_de_comunicacion"
    assert (directory / "config.yaml").is_file()
    assert (directory / "vocabulary.txt").is_file()
    ids = [s["id"] for s in client.get("/api/v1/subjects").json()["subjects"]]
    assert ids == ["sistemas_de_comunicacion", "test_subject"]


def test_create_equivalent_name_is_409(client: TestClient) -> None:
    assert client.post("/api/v1/subjects", json={"name": "Redes"}).status_code == 201

    response = client.post("/api/v1/subjects", json={"name": "  redés "})

    assert response.status_code == 409
    assert response.json()["error"] == "SUBJECT_ALREADY_EXISTS"


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"name": ""},
        {"name": "   "},
        {"name": "x", "vocabulary": "no es lista"},
        {"name": "y" * 121},
    ],
)
def test_create_validation_errors_are_422(client: TestClient, payload: dict) -> None:
    assert client.post("/api/v1/subjects", json=payload).status_code == 422


# -- Editar ---------------------------------------------------------------------------


def test_update_subject(client: TestClient) -> None:
    response = client.patch(
        "/api/v1/subjects/test_subject", json={"name": "Renombrada", "vocabulary": ["TCP", "UDP"]}
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Renombrada"
    assert response.json()["vocabulary_size"] == 2
    assert client.get("/api/v1/subjects/test_subject").json()["name"] == "Renombrada"

    # Omitir un campo lo deja como esta; enviarlo a null borra la descripcion.
    with_description = client.patch("/api/v1/subjects/test_subject", json={"description": "Temp"})
    assert with_description.json()["description"] == "Temp"
    assert with_description.json()["vocabulary_size"] == 2
    cleared = client.patch("/api/v1/subjects/test_subject", json={"description": None})
    assert cleared.json()["description"] is None
    assert cleared.json()["name"] == "Renombrada"


def test_update_rejects_a_null_or_blank_name(client: TestClient) -> None:
    assert client.patch("/api/v1/subjects/test_subject", json={"name": None}).status_code == 422
    assert client.patch("/api/v1/subjects/test_subject", json={"name": " "}).status_code == 422


def test_update_unknown_subject_is_404(client: TestClient) -> None:
    assert client.patch("/api/v1/subjects/no_existe", json={"name": "x"}).status_code == 404


# -- Contador de clases ------------------------------------------------------------------


def test_transcription_count(client: TestClient) -> None:
    repository = _container(client).transcription_repository
    repository.save(make_transcription("one1", subject="test_subject"))
    repository.save(make_transcription("two2", subject="test_subject"))
    repository.save(make_transcription("three3", subject="otra"))

    listed = client.get("/api/v1/subjects").json()["subjects"]

    assert listed[0]["transcription_count"] == 2
    assert client.get("/api/v1/subjects/test_subject").json()["transcription_count"] == 2


# -- Borrar ----------------------------------------------------------------------------


def test_delete_subject_sends_it_and_its_classes_to_the_trash(client: TestClient) -> None:
    container = _container(client)
    repository = container.transcription_repository
    repository.save(make_transcription("one1", subject="test_subject"))
    repository.save(make_transcription("two2", subject="test_subject"))
    repository.save(make_transcription("other1", subject="otra"))
    job = container.storage_paths.create_job_dirs("one1")
    (job.audio_dir / "original.m4a").write_bytes(b"audio")

    response = client.delete("/api/v1/subjects/test_subject")

    assert response.status_code == 200
    trashed = response.json()["trashed"]
    assert [e["kind"] for e in trashed] == ["subject", "transcription", "transcription"]
    assert len({e["batch_id"] for e in trashed}) == 1
    assert trashed[0]["id"] == "test_subject"
    assert {e["id"] for e in trashed[1:]} == {"one1", "two2"}
    assert client.get("/api/v1/subjects/test_subject").status_code == 404
    assert client.get("/api/v1/subjects").json()["subjects"] == []
    ids = [t["id"] for t in client.get("/api/v1/transcriptions").json()["transcriptions"]]
    assert ids == ["other1"]
    assert len(client.get("/api/v1/trash").json()["entries"]) == 3
    assert not (container.settings.subjects_dir / "test_subject").exists()
    assert not job.audio_dir.exists()


def test_delete_unknown_subject_is_404(client: TestClient) -> None:
    response = client.delete("/api/v1/subjects/no_existe")

    assert response.status_code == 404
    assert response.json()["error"] == "SUBJECT_NOT_FOUND"


def test_delete_subject_with_a_running_job_is_409(client: TestClient) -> None:
    container = _container(client)
    job = container.transcription_workflow.create_job(filename="x.m4a", subject="test_subject")
    container.job_registry.advance(job.id, JobStage.TRANSCRIBING, ratio=0.3)

    response = client.delete("/api/v1/subjects/test_subject")

    assert response.status_code == 409
    assert response.json()["error"] == "SUBJECT_IN_USE"
    assert client.get("/api/v1/subjects/test_subject").status_code == 200


@pytest.mark.parametrize("bad_id", ["..%2F..%2Fetc", "a%20b", "%2E%2E"])
def test_manipulated_ids_are_404(client: TestClient, bad_id: str) -> None:
    assert client.get(f"/api/v1/subjects/{bad_id}").status_code == 404
    assert client.delete(f"/api/v1/subjects/{bad_id}").status_code == 404
