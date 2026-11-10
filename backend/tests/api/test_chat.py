"""Endpoints del chat sobre la transcripcion."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.core.container import ServiceContainer
from app.services.chat.store import CHAT_DOCUMENT
from tests.services.test_chat_service import FakeChatProvider

API = "/api/v1"


@pytest.fixture
def provider(library: ServiceContainer) -> FakeChatProvider:
    """Modelo falso instalado sobre la biblioteca de dos clases."""
    fake = FakeChatProvider()
    library.__dict__["chat_provider"] = fake
    return fake


def events_of(response) -> list[dict]:  # type: ignore[no-untyped-def]
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


def test_status(client: TestClient, provider: FakeChatProvider) -> None:
    body = client.get(f"{API}/chat/status").json()

    assert body["available"] is True and body["model"] == "fake-model"
    assert body["provider"] == "fake" and body["issue"] is None

    provider.reachable = False
    body = client.get(f"{API}/chat/status").json()
    assert body["available"] is False and body["issue"] == "unreachable"


def test_ask_streams_ndjson_and_saves_the_conversation(
    client: TestClient, provider: FakeChatProvider, library: ServiceContainer
) -> None:
    response = client.post(
        f"{API}/transcriptions/older1/chat", json={"message": "  ¿Qué se acordó?  "}
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    events = events_of(response)
    assert [event["type"] for event in events] == ["start", "delta", "delta", "delta", "done"]
    assert "".join(e["text"] for e in events if e["type"] == "delta") == (
        "Se acordo entregar la practica el viernes [12:04]."
    )
    assert events[-1]["user_message"]["content"] == "¿Qué se acordó?"

    saved = client.get(f"{API}/transcriptions/older1/chat").json()["messages"]
    assert [message["role"] for message in saved] == ["user", "assistant"]
    assert saved[1]["content"] == events[-1]["message"]["content"]
    # La otra clase no ve esta conversacion.
    assert client.get(f"{API}/transcriptions/newer1/chat").json() == {"messages": []}
    assert "OSPF y BGP" in provider.answer_calls[0][0].content


def test_clear_conversation(client: TestClient, provider: FakeChatProvider) -> None:
    client.post(f"{API}/transcriptions/older1/chat", json={"message": "Pregunta"})

    assert client.delete(f"{API}/transcriptions/older1/chat").status_code == 204
    assert client.get(f"{API}/transcriptions/older1/chat").json() == {"messages": []}
    # La clase sigue en la biblioteca con su transcripcion.
    assert client.get(f"{API}/transcriptions/older1").json()["transcription"] is not None


def test_errors_before_streaming_use_http_codes(
    client: TestClient, provider: FakeChatProvider
) -> None:
    missing = client.post(f"{API}/transcriptions/nope/chat", json={"message": "Pregunta"})
    assert missing.status_code == 404 and missing.json()["error"] == "TRANSCRIPTION_NOT_FOUND"
    assert client.get(f"{API}/transcriptions/nope/chat").status_code == 404

    blank = client.post(f"{API}/transcriptions/older1/chat", json={"message": "   "})
    assert blank.status_code == 422

    provider.installed = False
    no_model = client.post(f"{API}/transcriptions/older1/chat", json={"message": "Pregunta"})
    assert no_model.status_code == 503 and no_model.json()["error"] == "CHAT_MODEL_MISSING"
    assert "ollama pull" in no_model.json()["detail"]

    provider.reachable = False
    down = client.post(f"{API}/transcriptions/older1/chat", json={"message": "Pregunta"})
    assert down.status_code == 503 and down.json()["error"] == "CHAT_UNAVAILABLE"


def test_untranscribed_class_cannot_be_asked(
    client: TestClient, provider: FakeChatProvider, library: ServiceContainer
) -> None:
    job = library.storage_paths.create_audio_dir("solo-audio")
    (job.audio_dir / "original.m4a").write_bytes(b"\x00" * 64)

    response = client.post(f"{API}/transcriptions/solo-audio/chat", json={"message": "Pregunta"})

    assert response.status_code == 404
    assert response.json()["error"] in {"TRANSCRIPTION_MISSING", "TRANSCRIPTION_NOT_FOUND"}
    assert provider.calls == []


def test_error_midway_arrives_inside_the_stream(
    client: TestClient, provider: FakeChatProvider
) -> None:
    provider.fail_after = 1

    response = client.post(f"{API}/transcriptions/older1/chat", json={"message": "Pregunta"})

    assert response.status_code == 200
    events = events_of(response)
    assert events[-1]["type"] == "error" and events[-1]["error"] == "CHAT_FAILED"


def test_conversation_travels_with_the_class_to_the_trash(
    client: TestClient, provider: FakeChatProvider, library: ServiceContainer
) -> None:
    client.post(f"{API}/transcriptions/older1/chat", json={"message": "Pregunta"})
    chat_file = library.storage_paths.for_job("older1").transcript_dir / CHAT_DOCUMENT
    assert chat_file.is_file()

    entry = client.delete(f"{API}/transcriptions/older1").json()
    assert not chat_file.exists()
    assert client.get(f"{API}/transcriptions/older1/chat").status_code == 404

    restored = client.post(f"{API}/trash/{entry['entry_id']}/restore")
    assert restored.status_code == 200
    saved = client.get(f"{API}/transcriptions/older1/chat").json()["messages"]
    assert [message["role"] for message in saved] == ["user", "assistant"]


def test_startup_cleanup_leaves_the_conversation_alone(
    client: TestClient, provider: FakeChatProvider, library: ServiceContainer
) -> None:
    client.post(f"{API}/transcriptions/older1/chat", json={"message": "Pregunta"})
    chat_file = library.storage_paths.for_job("older1").transcript_dir / CHAT_DOCUMENT
    before = chat_file.read_bytes()

    library.cleanup_service.cleanup_orphans()

    assert chat_file.read_bytes() == before
