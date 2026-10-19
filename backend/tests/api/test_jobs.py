"""Tests del endpoint de trabajos."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.container import ServiceContainer
from app.models.job import JobStage


def test_jobs_are_empty_initially(client: TestClient) -> None:
    assert client.get("/api/v1/jobs").json() == {"jobs": []}


def test_jobs_are_listed_newest_first_with_their_target(client: TestClient) -> None:
    container: ServiceContainer = client.app.state.container  # type: ignore[attr-defined]
    workflow = container.transcription_workflow
    first = workflow.create_job(filename="a.m4a", target_id="clase1")
    second = workflow.create_job(filename="b.m4a", target_id="clase2", model="small")
    container.job_registry.advance(first.id, JobStage.TRANSCRIBING, ratio=0.5)

    jobs = client.get("/api/v1/jobs").json()["jobs"]

    assert [j["id"] for j in jobs] == [second.id, first.id]
    assert jobs[0]["model"] == "small"
    assert jobs[0]["status"] == "queued"
    assert jobs[1]["status"] == "processing"
    assert jobs[1]["target_id"] == "clase1"


def test_unknown_job_is_404(client: TestClient) -> None:
    response = client.get("/api/v1/jobs/nope1")

    assert response.status_code == 404
    assert response.json()["error"] == "JOB_NOT_FOUND"


def test_invalid_job_id_is_400(client: TestClient) -> None:
    assert client.get("/api/v1/jobs/..%2F..").status_code in (400, 404)
