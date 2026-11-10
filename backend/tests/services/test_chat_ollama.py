"""Cliente de Ollama contra un transporte simulado (sin red)."""

from __future__ import annotations

import json

import httpx
import pytest

from app.core.config import Settings
from app.core.exceptions import ChatError, ChatModelMissingError, ChatUnavailableError
from app.services.chat.base import PromptMessage
from app.services.chat.ollama import OllamaChatProvider, normalise_model_name

MESSAGES = [PromptMessage("system", "reglas"), PromptMessage("user", "hola")]


def provider_with(settings: Settings, handler: httpx.MockTransport) -> OllamaChatProvider:
    return OllamaChatProvider(settings, transport=handler)


def ndjson(*chunks: dict) -> bytes:
    return "".join(json.dumps(chunk) + "\n" for chunk in chunks).encode("utf-8")


def test_normalise_model_name() -> None:
    assert normalise_model_name("gemma3") == "gemma3:latest"
    assert normalise_model_name(" gemma3:4b ") == "gemma3:4b"


async def test_status_lists_models_and_finds_the_configured_one(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": [{"name": "qwen3.5:9b"}, {"name": "qwen3:8b"}]})

    status = await provider_with(settings, httpx.MockTransport(handler)).status()

    assert status.reachable and status.model_installed
    assert status.installed_models == ["qwen3.5:9b", "qwen3:8b"]


async def test_status_model_not_downloaded(settings: Settings) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"models": []}))

    status = await provider_with(settings, transport).status()

    assert status.reachable and not status.model_installed
    assert "qwen3.5:9b" in (status.detail or "")


async def test_status_unreachable_never_raises(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    status = await provider_with(settings, httpx.MockTransport(handler)).status()

    assert not status.reachable and not status.model_installed


async def test_stream_yields_content_and_sends_the_context_window(settings: Settings) -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(
            200,
            content=ndjson(
                {"message": {"role": "assistant", "content": "", "thinking": "mmm"}},
                {"message": {"role": "assistant", "content": "Hola"}, "done": False},
                {"message": {"role": "assistant", "content": " mundo"}, "done": False},
                {"message": {"content": ""}, "done": True, "done_reason": "stop"},
                {"message": {"content": "esto ya no se lee"}},
            ),
        )

    provider = provider_with(settings, httpx.MockTransport(handler))
    fragments = [text async for text in provider.stream(MESSAGES, max_tokens=256)]

    assert fragments == ["Hola", " mundo"]
    assert seen["model"] == "qwen3.5:9b" and seen["stream"] is True
    assert seen["options"]["num_ctx"] == settings.chat_context_tokens
    assert seen["options"]["num_predict"] == 256
    # Sin esto un modelo que razona gasta la respuesta entera en pensar.
    assert seen["think"] is False
    assert seen["messages"] == [
        {"role": "system", "content": "reglas"},
        {"role": "user", "content": "hola"},
    ]
    assert await provider.complete(MESSAGES, max_tokens=256) == "Hola mundo"


async def test_stream_uses_the_requested_context_window(settings: Settings) -> None:
    seen: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content)["options"]["num_ctx"])
        return httpx.Response(200, content=ndjson({"message": {"content": "ok"}, "done": True}))

    provider = provider_with(settings, httpx.MockTransport(handler))
    await provider.complete(MESSAGES, max_tokens=8, context_tokens=8192)

    assert seen == [8192]


async def test_stream_model_missing(settings: Settings) -> None:
    transport = httpx.MockTransport(
        lambda _: httpx.Response(404, json={"error": "model 'qwen3.5:9b' not found"})
    )

    with pytest.raises(ChatModelMissingError) as caught:
        [text async for text in provider_with(settings, transport).stream(MESSAGES, max_tokens=8)]

    assert "not found" in (caught.value.detail or "")


async def test_stream_error_line_and_server_error(settings: Settings) -> None:
    broken = httpx.MockTransport(
        lambda _: httpx.Response(200, content=ndjson({"error": "out of memory"}))
    )
    with pytest.raises(ChatError) as caught:
        [text async for text in provider_with(settings, broken).stream(MESSAGES, max_tokens=8)]
    assert caught.value.detail == "out of memory"

    failing = httpx.MockTransport(lambda _: httpx.Response(500, text="boom"))
    with pytest.raises(ChatError) as caught:
        [text async for text in provider_with(settings, failing).stream(MESSAGES, max_tokens=8)]
    assert "HTTP 500" in (caught.value.detail or "")


async def test_stream_unreachable(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    provider = provider_with(settings, httpx.MockTransport(handler))
    with pytest.raises(ChatUnavailableError):
        [text async for text in provider.stream(MESSAGES, max_tokens=8)]
