"""Endpoints del chat sobre la transcripcion de una clase.

La respuesta a una pregunta llega en streaming como NDJSON (un objeto JSON por
linea): `status` (preparando una clase larga), `start`, `delta` (fragmentos de
texto), y al final `done` o `error`. Lo que puede fallar antes de empezar
(clase inexistente, sin transcribir, Ollama parado) responde con el error HTTP
habitual, no dentro del stream.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, status
from fastapi.responses import Response, StreamingResponse

from app.api.dependencies.services import ChatServiceDep
from app.schemas.chat import ChatConversationResponse, ChatRequest, ChatStatusResponse
from app.services.chat.service import ChatService, PreparedQuestion

router = APIRouter(tags=["chat"])


@router.get(
    "/chat/status",
    response_model=ChatStatusResponse,
    summary="Estado del modelo de lenguaje local",
)
async def chat_status(chat: ChatServiceDep) -> ChatStatusResponse:
    """Si Ollama responde y tiene descargado el modelo configurado."""
    return ChatStatusResponse(**(await chat.status()).model_dump())


@router.get(
    "/transcriptions/{transcription_id}/chat",
    response_model=ChatConversationResponse,
    summary="Conversacion guardada de una clase",
)
def get_conversation(transcription_id: str, chat: ChatServiceDep) -> ChatConversationResponse:
    return ChatConversationResponse(messages=chat.conversation(transcription_id))


@router.post(
    "/transcriptions/{transcription_id}/chat",
    summary="Preguntar sobre la clase (respuesta en streaming NDJSON)",
    response_class=StreamingResponse,
)
async def ask(transcription_id: str, body: ChatRequest, chat: ChatServiceDep) -> StreamingResponse:
    prepared = await chat.prepare(transcription_id, body.message)
    return StreamingResponse(
        _ndjson(chat, prepared),
        media_type="application/x-ndjson",
        # Sin buffers intermedios: cada fragmento debe llegar en cuanto existe.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.delete(
    "/transcriptions/{transcription_id}/chat",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Empezar una conversacion nueva",
)
def clear_conversation(transcription_id: str, chat: ChatServiceDep) -> Response:
    """Borra los mensajes. Las notas ya preparadas de una clase larga se conservan."""
    chat.clear(transcription_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _ndjson(chat: ChatService, prepared: PreparedQuestion) -> AsyncIterator[str]:
    async for event in chat.answer(prepared):
        yield json.dumps(event, ensure_ascii=False) + "\n"
