"""Tests de la API de operaciones de audio, forma de onda y descarga convertida."""

from __future__ import annotations

import io
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.container import ServiceContainer
from app.models.job import JobStage
from tests.services.test_audio_edit_workflow import FakeAudio


@pytest.fixture
def fake_audio(library: ServiceContainer) -> FakeAudio:
    """Sustituye FFmpeg en el servicio de audio del contenedor."""
    fake = FakeAudio()
    audio = library.audio_service
    for name in (
        "inspect",
        "cut",
        "concat",
        "keep_ranges",
        "enhance",
        "compute_waveform",
        "store_waveform",
    ):
        setattr(audio, name, getattr(fake, name))
    # newer1 tiene bytes cualesquiera: el ffprobe falso le da 5362 s.
    return fake


def _split(client: TestClient, **overrides: Any):
    payload: dict[str, Any] = {"source": "newer1", "cuts": ["30:00"], **overrides}
    return client.post("/api/v1/operations/split", json=payload)


def test_split_creates_two_classes(
    client: TestClient,
    library: ServiceContainer,
    fake_audio: FakeAudio,
) -> None:
    response = _split(
        client,
        products=[{"title": "Primera", "subject": "test_subject"}, {"title": "Segunda"}],
    )

    assert response.status_code == 202
    job = response.json()
    assert job["kind"] == "audio_edit"
    assert job["operation"] == "split"
    assert job["source_ids"] == ["newer1"]
    assert len(job["product_ids"]) == 2
    assert job["options"]["products"][0] == {"title": "Primera", "subject": "test_subject"}
    # El TestClient ejecuta la tarea de fondo antes de devolver la respuesta.
    finished = client.get(f"/api/v1/jobs/{job['id']}").json()
    assert finished["status"] == "completed"
    first = client.get(f"/api/v1/transcriptions/{job['product_ids'][0]}").json()
    assert first["title"] == "Primera"
    assert first["subject"] == "test_subject"
    assert first["origin"]["operation"] == "split"
    assert first["origin"]["sources"] == ["newer1"]
    assert first["origin"]["job_id"] == job["id"]
    assert first["recorded_at_source"] == "derived"
    assert first["transcription_status"] == "transcribed"
    assert first["duration_seconds"] == 1800.0
    ids = [c["id"] for c in client.get("/api/v1/transcriptions").json()["transcriptions"]]
    assert set(job["product_ids"]) <= set(ids)
    assert "newer1" in ids
    # La fuente sigue igual.
    source = client.get("/api/v1/transcriptions/newer1").json()
    assert source["title"] == "Clase 03 - Redes neuronales"
    assert len(source["versions"]) == 1


def test_invalid_cuts_are_422(
    client: TestClient,
    library: ServiceContainer,
    fake_audio: FakeAudio,
) -> None:
    response = _split(client, cuts=["9:00:00"])

    assert response.status_code == 422
    assert response.json()["error"] == "INVALID_AUDIO_RANGE"
    assert client.get("/api/v1/jobs").json()["jobs"] == []


def test_unknown_source_is_404(
    client: TestClient,
    library: ServiceContainer,
    fake_audio: FakeAudio,
) -> None:
    assert _split(client, source="nope1").status_code == 404


def test_source_without_audio_is_404(
    client: TestClient,
    library: ServiceContainer,
    fake_audio: FakeAudio,
) -> None:
    response = _split(client, source="older1")

    assert response.status_code == 404
    assert response.json()["error"] == "TRANSCRIPTION_NOT_FOUND"


def test_source_in_use_is_409(
    client: TestClient,
    library: ServiceContainer,
    fake_audio: FakeAudio,
) -> None:
    running = library.transcription_workflow.create_job(filename="x.m4a", target_id="newer1")
    library.job_registry.advance(running.id, JobStage.TRANSCRIBING, ratio=0.5)

    response = _split(client)

    assert response.status_code == 409
    assert response.json()["error"] == "OPERATION_CONFLICT"


def test_full_queue_is_409_busy(
    client: TestClient,
    library: ServiceContainer,
    fake_audio: FakeAudio,
) -> None:
    workflow = library.audio_edit_workflow
    workflow._pending = (
        library.settings.audio_edit_max_queued + library.settings.audio_edit_max_concurrent
    )

    response = _split(client)

    assert response.status_code == 409
    assert response.json()["error"] == "AUDIO_EDIT_BUSY"


def test_unknown_model_is_422(
    client: TestClient,
    library: ServiceContainer,
    fake_audio: FakeAudio,
) -> None:
    response = _split(client, transcribe_after=True, model="nope")

    assert response.status_code == 422
    assert response.json()["error"] == "UNKNOWN_MODEL"


def test_bad_bodies_are_422(client: TestClient, library: ServiceContainer) -> None:
    assert (
        client.post("/api/v1/operations/split", json={"source": "newer1", "cuts": []}).status_code
        == 422
    )
    assert client.post("/api/v1/operations/merge", json={"sources": ["newer1"]}).status_code == 422
    assert (
        client.post(
            "/api/v1/operations/trim",
            json={"source": "newer1", "remove": [[1, 2]], "product": {"title": " "}},
        ).status_code
        == 422
    )


def test_trim_merge_and_enhance_endpoints(
    client: TestClient,
    library: ServiceContainer,
    fake_audio: FakeAudio,
) -> None:
    trimmed = client.post(
        "/api/v1/operations/trim",
        json={"source": "newer1", "remove": [["10:00", "20:00"]], "product": {"title": "Recorte"}},
    )
    assert trimmed.status_code == 202
    assert trimmed.json()["operation"] == "trim"
    trimmed_id = trimmed.json()["product_ids"][0]
    assert client.get(f"/api/v1/transcriptions/{trimmed_id}").json()["duration_seconds"] == 4762.0

    merged = client.post(
        "/api/v1/operations/merge",
        json={"sources": ["newer1", trimmed_id], "inbox": True},
    )
    assert merged.status_code == 202
    merged_id = merged.json()["product_ids"][0]
    detail = client.get(f"/api/v1/transcriptions/{merged_id}").json()
    assert detail["inbox"] is True
    assert detail["origin"]["sources"] == ["newer1", trimmed_id]
    assert detail["duration_seconds"] == 5362.0 + 4762.0

    enhanced = client.post(
        "/api/v1/operations/enhance",
        json={"source": "newer1", "remove_silence": True, "product": {"title": "Limpia"}},
    )
    assert enhanced.status_code == 202
    enhanced_id = enhanced.json()["product_ids"][0]
    detail = client.get(f"/api/v1/transcriptions/{enhanced_id}").json()
    assert detail["title"] == "Limpia"
    assert detail["transcription_status"] == "untranscribed"
    assert detail["audio"]["filename"] == "original.m4a"


# -- Forma de onda ----------------------------------------------------------------


def test_waveform_is_computed_once_and_cached(
    client: TestClient,
    library: ServiceContainer,
    fake_audio: FakeAudio,
) -> None:
    response = client.get("/api/v1/transcriptions/newer1/waveform")

    assert response.status_code == 200
    payload = response.json()
    assert payload["peaks"] == [0.1, 0.5, 0.5, 0.1]
    assert payload["duration"] == 5362.0
    cache = library.storage_paths.for_job("newer1").waveform_file
    assert cache.is_file()
    cache.write_text(
        json.dumps({"buckets": 1, "duration": 1.0, "sample_rate": 4000, "peaks": [0.9]})
    )
    assert client.get("/api/v1/transcriptions/newer1/waveform").json()["peaks"] == [0.9]


def test_waveform_of_unknown_or_audio_less_class(
    client: TestClient,
    library: ServiceContainer,
    fake_audio: FakeAudio,
) -> None:
    assert client.get("/api/v1/transcriptions/nope1/waveform").status_code == 404
    assert client.get("/api/v1/transcriptions/older1/waveform").status_code == 404


# -- Descarga convertida -------------------------------------------------------------


class _FakeProcess:
    def __init__(self, data: bytes) -> None:
        self.stdout = io.BytesIO(data)
        self.stderr = io.BytesIO(b"")
        self.stdin = None
        self.returncode: int | None = None

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        self.returncode = 0
        return 0

    def terminate(self) -> None:
        self.returncode = 0

    def kill(self) -> None:
        self.returncode = 0


def test_download_streams_the_converted_audio(
    client: TestClient,
    library: ServiceContainer,
) -> None:
    commands: list[list[str]] = []

    def _spawn(command: list[str], **kwargs: Any) -> _FakeProcess:
        commands.append(command)
        return _FakeProcess(b"ID3" + b"\x00" * 5000)

    runner = library.audio_service._ffmpeg
    runner._spawn = _spawn  # type: ignore[method-assign]
    runner.ensure_available = lambda: None  # type: ignore[method-assign]

    response = client.get(
        "/api/v1/transcriptions/newer1/download", params={"format": "mp3", "bitrate": "192k"}
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("audio/mpeg")
    assert response.headers["content-disposition"].startswith("attachment;")
    assert "Clase 03 - Redes neuronales.mp3" in response.headers["content-disposition"]
    assert response.headers["cache-control"] == "no-store"
    assert response.content == b"ID3" + b"\x00" * 5000
    assert commands[0][-1] == "pipe:1"
    assert "192k" in commands[0]
    # El hueco de descarga se ha liberado.
    assert library.audio_service._stream_slots.acquire(blocking=False) is True
    library.audio_service._stream_slots.release()


def test_download_rejects_unknown_formats_and_missing_audio(
    client: TestClient,
    library: ServiceContainer,
) -> None:
    assert client.get("/api/v1/transcriptions/newer1/download?format=flac").status_code == 422
    assert client.get("/api/v1/transcriptions/newer1/download?bitrate=fast").status_code == 422
    assert client.get("/api/v1/transcriptions/older1/download").status_code == 404
    assert client.get("/api/v1/transcriptions/nope1/download").status_code == 404


def test_download_failure_is_a_json_error(
    client: TestClient,
    library: ServiceContainer,
) -> None:
    class _Broken(_FakeProcess):
        def __init__(self) -> None:
            super().__init__(b"")
            self.stderr = io.BytesIO(b"Invalid data found when processing input\n")
            self.returncode = 1

    runner = library.audio_service._ffmpeg
    runner._spawn = lambda command, **kwargs: _Broken()  # type: ignore[method-assign]
    runner.ensure_available = lambda: None  # type: ignore[method-assign]

    response = client.get("/api/v1/transcriptions/newer1/download?format=wav")

    assert response.status_code == 422
    assert response.json()["error"] == "AUDIO_PROCESSING_FAILED"
    assert library.audio_service._stream_slots.acquire(blocking=False) is True
    library.audio_service._stream_slots.release()
