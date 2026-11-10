"""Chat sobre la transcripcion de una clase.

El modelo lee la transcripcion **entera** siempre que quepa: es lo que da
respuestas utiles. Para cada pregunta se pide a Ollama la ventana de contexto
mas pequena en la que cabe la clase (8k, 16k, 32k, 64k... hasta
`CHAT_CONTEXT_TOKENS`), porque el contexto cuesta VRAM.

- **Cabe** (`full`, lo normal): la transcripcion entera va en el mensaje de
  sistema. El prefijo es identico en cada pregunta, asi que Ollama reutiliza
  lo ya leido y las preguntas siguientes responden en segundos.
- **No cabe ni en la ventana maxima** (`digest`, grabaciones de muchas horas o
  ventanas pequenas): la primera vez se trocea la clase en tramos y el modelo
  toma notas de cada uno; las notas se guardan en `chat.json` y no se repiten.
  Cada pregunta lleva esas notas, los fragmentos literales mas relacionados
  (BM25) y el final de la grabacion. Es claramente peor que leerla entera.

La respuesta se emite como eventos (`status`, `start`, `delta`, `done`,
`error`) que la ruta convierte en NDJSON. Si el cliente corta, se guarda lo
generado hasta ese momento marcado como interrumpido.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from app.core.config import Settings
from app.core.exceptions import (
    ChatBusyError,
    ChatError,
    ChatModelMissingError,
    ChatUnavailableError,
    ClassTranscriberError,
    TranscriptionNotFoundError,
)
from app.core.logging import get_logger
from app.models.chat import (
    ChatConversation,
    ChatDigest,
    ChatIssue,
    ChatMessage,
    ChatRole,
    ChatStatus,
    DigestSection,
)
from app.models.transcription import Transcription
from app.services.chat import prompts
from app.services.chat.base import ChatProvider, PromptMessage
from app.services.chat.context import (
    Passage,
    PassageIndex,
    build_passages,
    estimate_tokens,
    format_timestamp,
    render,
    split_sections,
    tail_passages,
    tokenize,
    total_tokens,
)
from app.services.chat.store import ChatStore
from app.services.library.repository import TranscriptionRepository
from app.services.library.service import LibraryService

logger = get_logger(__name__)

ChatEvent = dict[str, Any]

#: Tokens reservados para las reglas, la cabecera y los envoltorios del prompt.
_PROMPT_OVERHEAD_TOKENS = 700
_HISTORY_MAX_TOKENS = 3000
#: Ventanas de contexto que se prueban, de menor a mayor, hasta
#: `CHAT_CONTEXT_TOKENS`. Medido con gemma3:4b: 16k ~4,0 GB de VRAM, 32k ~4,3 GB,
#: 64k ~5,0 GB.
_CONTEXT_STEPS = (8192, 16_384, 32_768, 65_536, 131_072)
#: ~15 minutos de clase por tramo: mas largo y las notas pierden detalle.
_SECTION_MAX_TOKENS = 4000
_NOTES_MAX_TOKENS = 500
_NOTES_MIN_TOKENS = 150
_TAIL_MAX_TOKENS = 1500
#: Parte del presupuesto de transcripcion que pueden ocupar las notas.
_NOTES_SHARE_PERCENT = 40
_DIGEST_FORMAT = "v2"


@dataclass(frozen=True)
class PreparedQuestion:
    """Pregunta ya validada: todo lo que puede dar un error HTTP ya se comprobo."""

    recording_id: str
    question: str
    transcription: Transcription


@dataclass(frozen=True)
class _Budget:
    #: Ventana de contexto que se pide a Ollama para esta pregunta.
    context: int
    answer: int
    history: int
    transcript: int


class ChatService:
    """Responde preguntas sobre una clase con un modelo de lenguaje local."""

    def __init__(
        self,
        settings: Settings,
        *,
        provider: ChatProvider,
        store: ChatStore,
        library: LibraryService,
        repository: TranscriptionRepository,
        make_room: Callable[[], None] | None = None,
    ) -> None:
        self._settings = settings
        self._provider = provider
        self._store = store
        self._library = library
        self._repository = repository
        #: Libera la GPU de otros modelos (Whisper residente) antes de responder.
        self._make_room = make_room
        # Un unico modelo en una unica GPU: las respuestas van de una en una.
        self._lock = asyncio.Lock()

    # -- Estado -------------------------------------------------------------

    async def status(self) -> ChatStatus:
        base = {
            "enabled": self._settings.chat_enabled,
            "provider": self._provider.name,
            "base_url": self._settings.ollama_base_url,
            "model": self._provider.model,
            "context_tokens": self._settings.chat_context_tokens,
        }
        if not self._settings.chat_enabled:
            return ChatStatus(
                **base,
                available=False,
                issue=ChatIssue.DISABLED,
                detail="El chat esta desactivado (CHAT_ENABLED=false).",
            )
        provider = await self._provider.status()
        issue: ChatIssue | None = None
        if not provider.reachable:
            issue = ChatIssue.UNREACHABLE
        elif not provider.model_installed:
            issue = ChatIssue.MODEL_MISSING
        return ChatStatus(
            **base,
            available=issue is None,
            model_installed=provider.model_installed,
            installed_models=provider.installed_models,
            issue=issue,
            detail=provider.detail,
        )

    # -- Conversacion -------------------------------------------------------

    def conversation(self, recording_id: str) -> list[ChatMessage]:
        self._ensure_exists(recording_id)
        return self._store.load(recording_id).messages

    def clear(self, recording_id: str) -> None:
        """Empieza una conversacion nueva. Las notas de la clase se conservan."""
        self._ensure_exists(recording_id)
        if self._lock.locked():
            raise ChatBusyError("Se esta generando una respuesta. Detenla o espera a que termine.")
        conversation = self._store.load(recording_id)
        if not conversation.messages:
            return
        conversation.messages = []
        self._store.save(recording_id, conversation)

    def _ensure_exists(self, recording_id: str) -> None:
        if not self._repository.exists(recording_id):
            raise TranscriptionNotFoundError(f"No existe la clase '{recording_id}'.")

    # -- Preguntar ----------------------------------------------------------

    async def prepare(self, recording_id: str, question: str) -> PreparedQuestion:
        """Valida la pregunta antes de abrir el streaming (errores con su codigo HTTP)."""
        if not self._settings.chat_enabled:
            raise ChatUnavailableError("El chat esta desactivado (CHAT_ENABLED=false).")
        transcription = self._library.get_active_transcription(recording_id)
        if self._lock.locked():
            raise ChatBusyError("Ya se esta generando otra respuesta. Espera a que termine.")
        provider = await self._provider.status()
        if not provider.reachable:
            raise ChatUnavailableError(
                "No se puede contactar con Ollama. Comprueba que esta arrancado.",
                detail=provider.detail,
            )
        if not provider.model_installed:
            raise ChatModelMissingError(
                f"El modelo '{self._provider.model}' no esta descargado en Ollama.",
                detail=f"Ejecuta: ollama pull {self._provider.model}",
            )
        return PreparedQuestion(
            recording_id=recording_id, question=question.strip(), transcription=transcription
        )

    async def answer(self, prepared: PreparedQuestion) -> AsyncIterator[ChatEvent]:
        """Eventos de la respuesta. Siempre termina en `done` o en `error`."""
        async with self._lock:
            user = ChatMessage(role=ChatRole.USER, content=prepared.question)
            parts: list[str] = []
            completed = False
            failure: ClassTranscriberError | None = None
            saved: ChatMessage | None = None
            if self._make_room is not None:
                self._make_room()
            try:
                async for event in self._generate(prepared, parts):
                    yield event
                if not "".join(parts).strip():
                    raise ChatError("El modelo no ha devuelto ninguna respuesta.")
                completed = True
            except ClassTranscriberError as exc:
                failure = exc
                logger.warning(
                    "Chat de %s fallido (%s): %s [%s]",
                    prepared.recording_id,
                    exc.code,
                    exc.message,
                    exc.detail,
                )
            finally:
                # Tambien si el cliente corto (cancelacion): lo generado no se pierde.
                saved = self._persist(prepared.recording_id, user, parts, completed=completed)

            if failure is not None:
                yield {
                    "type": "error",
                    "error": failure.code,
                    "message": failure.message,
                    "detail": failure.detail,
                    "saved": saved is not None,
                }
                return
            yield {
                "type": "done",
                "user_message": user.model_dump(mode="json"),
                "message": saved.model_dump(mode="json") if saved else None,
            }

    def _persist(
        self, recording_id: str, user: ChatMessage, parts: Sequence[str], *, completed: bool
    ) -> ChatMessage | None:
        text = "".join(parts).strip()
        if not text:
            return None  # una pregunta sin respuesta no se guarda
        assistant = ChatMessage(
            role=ChatRole.ASSISTANT,
            content=text,
            model=self._provider.model,
            interrupted=not completed,
        )
        try:
            conversation = self._store.load(recording_id)
            conversation.messages.extend([user, assistant])
            self._store.save(recording_id, conversation)
        except ClassTranscriberError as exc:
            logger.warning("No se pudo guardar la conversacion de %s: %s", recording_id, exc)
            return None
        return assistant

    # -- Construccion del prompt --------------------------------------------

    def _budget(self, context: int) -> _Budget:
        answer = min(self._settings.chat_max_response_tokens, context // 4)
        history = min(context * 15 // 100, _HISTORY_MAX_TOKENS)
        transcript = max(512, context - answer - history - _PROMPT_OVERHEAD_TOKENS)
        return _Budget(context=context, answer=answer, history=history, transcript=transcript)

    def _context_sizes(self) -> list[int]:
        """Ventanas que se pueden pedir a Ollama, de menor a mayor."""
        limit = self._settings.chat_context_tokens
        return [*(size for size in _CONTEXT_STEPS if size < limit), limit]

    def _plan(self, transcript_tokens: int) -> tuple[str, _Budget]:
        """Modo y presupuesto: la ventana mas pequena en la que la clase cabe entera.

        Se pide solo el contexto que hace falta porque cuesta VRAM y tiempo de
        carga. Si no cabe ni en la mayor, se trabaja con notas (`digest`).
        """
        budget = self._budget(self._settings.chat_context_tokens)
        for size in self._context_sizes():
            budget = self._budget(size)
            if transcript_tokens <= budget.transcript:
                return "full", budget
        return "digest", budget

    async def _generate(
        self, prepared: PreparedQuestion, parts: list[str]
    ) -> AsyncIterator[ChatEvent]:
        transcription = prepared.transcription
        passages = build_passages(transcription)
        if not passages:
            raise ChatError("La transcripcion de esta clase esta vacia.")

        mode, budget = self._plan(total_tokens(passages))
        conversation = self._store.load(prepared.recording_id)
        history = self._history(conversation.messages, budget.history)

        if mode == "full":
            system = prompts.system_with_transcript(transcription, render(passages))
        else:
            digest: ChatDigest | None = None
            async for item in self._ensure_digest(prepared, conversation, passages, budget):
                if isinstance(item, ChatDigest):
                    digest = item
                else:
                    yield item
            assert digest is not None
            notes = _render_notes(digest)
            fragments = self._fragments(
                passages,
                prepared.question,
                history,
                max_tokens=budget.transcript - estimate_tokens(notes),
            )
            system = prompts.system_with_notes(transcription, notes, fragments)

        # La pregunta va sola: con material pegado, un modelo pequeno lo copia.
        messages = [
            PromptMessage("system", system),
            *history,
            PromptMessage("user", prepared.question),
        ]
        logger.info(
            "Chat de %s: modo=%s, contexto=%d, ~%d tokens de prompt, %d mensajes previos",
            prepared.recording_id,
            mode,
            budget.context,
            sum(estimate_tokens(m.content) for m in messages),
            len(history),
        )
        yield {"type": "start", "mode": mode, "model": self._provider.model}
        async for fragment in self._provider.stream(
            messages, max_tokens=budget.answer, context_tokens=budget.context
        ):
            parts.append(fragment)
            yield {"type": "delta", "text": fragment}

    def _history(self, messages: Sequence[ChatMessage], max_tokens: int) -> list[PromptMessage]:
        """Ultimos turnos que caben, empezando siempre por una pregunta."""
        limit = self._settings.chat_history_messages
        recent = [m for m in messages if m.content.strip()][-limit:] if limit else []
        while recent and (
            recent[0].role is not ChatRole.USER
            or sum(estimate_tokens(m.content) for m in recent) > max_tokens
        ):
            recent = recent[1:]
        return [PromptMessage(m.role.value, m.content) for m in recent]

    @staticmethod
    def _fragments(
        passages: Sequence[Passage],
        question: str,
        history: Sequence[PromptMessage],
        *,
        max_tokens: int,
    ) -> str:
        """Final de la grabacion + parrafos mas relacionados con la pregunta."""
        if max_tokens <= 0:
            return ""
        tail = tail_passages(passages, min(_TAIL_MAX_TOKENS, max_tokens * 4 // 10))
        query = question
        if len(set(tokenize(question))) < 2:
            # «¿Y que mas dijo sobre eso?» solo se entiende con la pregunta anterior.
            previous = next((m.content for m in reversed(history) if m.role == "user"), "")
            query = f"{previous} {question}"
        related = PassageIndex(passages).search(
            query,
            max_tokens=max_tokens - total_tokens(tail),
            exclude=[passage.index for passage in tail],
        )
        lines: list[str] = []
        previous_index: int | None = None
        for passage in sorted([*related, *tail], key=lambda item: item.index):
            if previous_index is not None and passage.index != previous_index + 1:
                lines.append("[…]")
            lines.append(passage.text)
            previous_index = passage.index
        return "\n".join(lines)

    # -- Notas de una clase larga -------------------------------------------

    async def _ensure_digest(
        self,
        prepared: PreparedQuestion,
        conversation: ChatConversation,
        passages: Sequence[Passage],
        budget: _Budget,
    ) -> AsyncIterator[ChatEvent | ChatDigest]:
        """Emite eventos de progreso y, al final, las notas completas.

        Cada tramo se guarda en cuanto esta listo: si se interrumpe, la
        siguiente pregunta continua donde se quedo.
        """
        section_tokens = max(1000, min(_SECTION_MAX_TOKENS, budget.transcript * 6 // 10))
        sections = split_sections(passages, section_tokens)
        note_tokens = max(
            _NOTES_MIN_TOKENS,
            min(
                _NOTES_MAX_TOKENS,
                budget.transcript * _NOTES_SHARE_PERCENT // 100 // len(sections),
            ),
        )
        signature = _digest_signature(
            prepared.transcription, passages, self._provider.model, section_tokens, note_tokens
        )

        digest = conversation.digest
        if digest is None or digest.signature != signature:
            digest = ChatDigest(
                signature=signature, model=self._provider.model, total_sections=len(sections)
            )

        for position in range(len(digest.sections), len(sections)):
            section = sections[position]
            yield {
                "type": "status",
                "stage": "digest",
                "current": position + 1,
                "total": len(sections),
                "message": (
                    "La clase es larga: preparando notas del tramo "
                    f"{position + 1} de {len(sections)} (solo la primera vez)."
                ),
            }
            notes = await self._provider.complete(
                [
                    PromptMessage("system", prompts.SECTION_NOTES_SYSTEM),
                    PromptMessage(
                        "user",
                        prompts.section_notes_request(
                            render(section),
                            position=position + 1,
                            total=len(sections),
                            # Al modelo se le pide menos de lo que se le deja
                            # generar: asi termina la ultima viñeta en vez de
                            # quedarse cortado a mitad del tramo.
                            max_words=note_tokens // 2,
                        ),
                    ),
                ],
                max_tokens=note_tokens * 5 // 4,
                # La misma ventana que la respuesta final: cambiarla obliga a
                # Ollama a recargar el modelo.
                context_tokens=budget.context,
            )
            notes = prompts.clean_notes(notes)
            if not notes:
                raise ChatError("El modelo no ha podido resumir un tramo de la clase.")
            digest.sections.append(
                DigestSection(start=section[0].start, end=section[-1].end, notes=notes)
            )
            fresh = self._store.load(prepared.recording_id)
            fresh.digest = digest
            self._store.save(prepared.recording_id, fresh)

        yield digest


def _render_notes(digest: ChatDigest) -> str:
    blocks = [
        f"Tramo {position} [{format_timestamp(section.start)} - "
        f"{format_timestamp(section.end)}]:\n{section.notes}"
        for position, section in enumerate(digest.sections, start=1)
    ]
    return "\n\n".join(blocks)


def _digest_signature(
    transcription: Transcription,
    passages: Sequence[Passage],
    model: str,
    section_tokens: int,
    note_tokens: int,
) -> str:
    """Cambia si cambia la transcripcion activa, el modelo o el troceado."""
    content = hashlib.sha1(usedforsecurity=False)
    for passage in passages:
        content.update(passage.text.encode("utf-8"))
    raw = "|".join(
        [
            _DIGEST_FORMAT,
            transcription.version_id or "",
            content.hexdigest(),
            model,
            str(section_tokens),
            str(note_tokens),
        ]
    )
    return hashlib.sha1(raw.encode("utf-8"), usedforsecurity=False).hexdigest()
