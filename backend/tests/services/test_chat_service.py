"""Chat sobre la transcripcion: contexto, notas de clases largas y persistencia."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence

import pytest

from app.core.config import Settings
from app.core.container import ServiceContainer, build_container
from app.core.exceptions import (
    ChatBusyError,
    ChatError,
    ChatModelMissingError,
    ChatUnavailableError,
    TranscriptionMissingError,
    TranscriptionNotFoundError,
)
from app.models.chat import ChatIssue, ChatRole
from app.models.transcription import SpeakerRole, Transcription, TranscriptionSegment
from app.services.chat.base import ChatProvider, PromptMessage, ProviderStatus
from app.services.chat.context import (
    PassageIndex,
    build_passages,
    estimate_tokens,
    format_timestamp,
    split_sections,
    tail_passages,
    tokenize,
)
from app.services.chat.service import ChatService
from app.services.chat.store import CHAT_DOCUMENT
from tests.conftest import FakeHardwareDetector, seed_container
from tests.services.test_library_repository import make_transcription


class FakeChatProvider(ChatProvider):
    """Modelo de lenguaje falso: responde lo que se le diga y recuerda los prompts."""

    name = "fake"

    def __init__(
        self,
        answer: Sequence[str] = ("Se acordo ", "entregar la practica ", "el viernes [12:04]."),
        *,
        reachable: bool = True,
        installed: bool = True,
        fail_after: int | None = None,
    ) -> None:
        self.answer = list(answer)
        self.reachable = reachable
        self.installed = installed
        self.fail_after = fail_after
        self.calls: list[list[PromptMessage]] = []
        #: Ventana de contexto pedida en cada llamada.
        self.contexts: list[int | None] = []

    @property
    def model(self) -> str:
        return "fake-model"

    async def status(self) -> ProviderStatus:
        return ProviderStatus(
            reachable=self.reachable,
            model=self.model,
            model_installed=self.reachable and self.installed,
            installed_models=[self.model] if self.reachable and self.installed else [],
            detail=None if self.reachable else "Ollama no responde.",
        )

    async def stream(
        self,
        messages: Sequence[PromptMessage],
        *,
        max_tokens: int,
        context_tokens: int | None = None,
    ) -> AsyncIterator[str]:
        self.calls.append(list(messages))
        self.contexts.append(context_tokens)
        if messages[0].content.startswith("Tomas notas"):
            yield "Aqui tienes las notas:\n"
            yield f"- [00:00] notas del tramo {len(self.note_calls)}"
            return
        for position, fragment in enumerate(self.answer):
            if self.fail_after is not None and position >= self.fail_after:
                raise ChatError("El modelo de lenguaje fallo al responder.", detail="simulado")
            yield fragment

    @property
    def note_calls(self) -> list[list[PromptMessage]]:
        return [call for call in self.calls if call[0].content.startswith("Tomas notas")]

    @property
    def answer_calls(self) -> list[list[PromptMessage]]:
        return [call for call in self.calls if not call[0].content.startswith("Tomas notas")]


def long_transcription(transcription_id: str, *, minutes: int = 120) -> Transcription:
    """Clase larga: un segmento cada 10 s, con un acuerdo al final."""
    base = make_transcription(transcription_id)
    segments = [
        TranscriptionSegment(
            index=index,
            start=index * 10.0,
            end=index * 10.0 + 9.0,
            text=f"Frase numero {index} sobre el tema general de la asignatura y sus detalles.",
            speaker="SPEAKER_00",
            speaker_role=SpeakerRole.PROFESSOR,
        )
        for index in range(minutes * 6)
    ]
    if len(segments) > 300:
        segments[300] = segments[300].model_copy(
            update={"text": "El protocolo OSPF calcula rutas con el algoritmo de Dijkstra."}
        )
    segments[-1] = segments[-1].model_copy(
        update={"text": "Quedamos en que la practica se entrega el viernes."}
    )
    return base.model_copy(update={"segments": segments, "duration_seconds": minutes * 60.0})


def install_provider(container: ServiceContainer, provider: ChatProvider) -> ChatService:
    container.__dict__["chat_provider"] = provider
    return container.chat_service


@pytest.fixture
def chat_container(settings: Settings, rtx_gpu: FakeHardwareDetector) -> ServiceContainer:
    settings.ensure_directories()
    return seed_container(build_container(settings), hardware=rtx_gpu)


async def ask(service: ChatService, recording_id: str, question: str) -> list[dict]:
    prepared = await service.prepare(recording_id, question)
    return [event async for event in service.answer(prepared)]


# -- Contexto ----------------------------------------------------------------


def test_format_timestamp() -> None:
    assert format_timestamp(0) == "00:00"
    assert format_timestamp(754.9) == "12:34"
    assert format_timestamp(3751.2) == "1:02:31"


def test_passages_carry_timestamp_and_speaker() -> None:
    passages = build_passages(make_transcription("abc"))

    assert [passage.text for passage in passages] == [
        "[00:04] Profesor: Buenos dias. Hoy vamos a continuar.",
        "[12:04] Profesor: Ahora vamos a estudiar gradient descent.",
        "[12:14] Otra voz: Esto entra en el examen?",
    ]


def test_passages_without_reliable_professor_have_no_labels() -> None:
    passages = build_passages(make_transcription("abc", confident=False))

    assert passages[0].text == "[00:04] Buenos dias. Hoy vamos a continuar."


def test_repeated_filler_segments_are_skipped() -> None:
    base = make_transcription("abc", confident=False)
    filler = [
        TranscriptionSegment(index=i, start=float(i), end=i + 0.5, text="Gracias.")
        for i in range(30)
    ]
    real = TranscriptionSegment(index=30, start=40.0, end=45.0, text="Empezamos con OSPF.")

    passages = build_passages(base.model_copy(update={"segments": [*filler, real]}))

    assert [passage.text for passage in passages] == ["[00:00] Gracias. Empezamos con OSPF."]


def test_passages_group_about_a_minute() -> None:
    passages = build_passages(long_transcription("abc", minutes=10))

    assert len(passages) == 10
    assert passages[1].text.startswith("[01:00] Profesor: Frase numero 6 ")
    assert passages[-1].end == pytest.approx(599.0)


def test_sections_and_tail_respect_the_budget() -> None:
    passages = build_passages(long_transcription("abc", minutes=30))

    sections = split_sections(passages, max_tokens=1000)
    assert [p.index for section in sections for p in section] == list(range(30))
    assert all(sum(p.tokens for p in section) <= 1000 for section in sections)

    tail = tail_passages(passages, max_tokens=400)
    assert tail and tail[-1].index == 29
    assert sum(p.tokens for p in tail) <= 400


def test_tokenize_folds_accents_and_drops_stopwords() -> None:
    assert tokenize("¿Qué se acordó sobre la PRÁCTICA?") == ["acordo", "practica"]


def test_search_finds_the_related_passage_in_order() -> None:
    passages = build_passages(long_transcription("abc", minutes=120))
    index = PassageIndex(passages)

    found = index.search("¿Qué algoritmo usa OSPF?", max_tokens=300)

    assert found and found[0].index == 50  # segmento 300 -> minuto 50
    assert "Dijkstra" in found[0].text
    assert index.search("hazme un resumen de la clase", max_tokens=300) == []
    assert index.search("OSPF", max_tokens=300, exclude=[50]) == []


# -- Estado ------------------------------------------------------------------


async def test_status_reports_each_problem(chat_container: ServiceContainer) -> None:
    provider = FakeChatProvider()
    service = install_provider(chat_container, provider)

    ready = await service.status()
    assert ready.available and ready.model_installed and ready.issue is None

    provider.installed = False
    assert (await service.status()).issue is ChatIssue.MODEL_MISSING

    provider.reachable = False
    down = await service.status()
    assert not down.available and down.issue is ChatIssue.UNREACHABLE


async def test_status_disabled_does_not_touch_the_provider(settings: Settings) -> None:
    disabled = settings.model_copy(update={"chat_enabled": False})
    container = build_container(disabled)
    provider = FakeChatProvider(reachable=False)
    service = install_provider(container, provider)

    status = await service.status()

    assert status.issue is ChatIssue.DISABLED and not status.available
    with pytest.raises(ChatUnavailableError):
        await service.prepare("abc", "hola")


# -- Preguntar ---------------------------------------------------------------


async def test_short_class_goes_whole_into_the_prompt(chat_container: ServiceContainer) -> None:
    chat_container.transcription_repository.save(make_transcription("abc"))
    provider = FakeChatProvider()
    service = install_provider(chat_container, provider)

    events = await ask(service, "abc", "¿Qué se acordó al final?")

    assert [event["type"] for event in events] == ["start", "delta", "delta", "delta", "done"]
    assert events[0]["mode"] == "full"
    done = events[-1]
    assert done["message"]["content"] == "Se acordo entregar la practica el viernes [12:04]."
    assert done["message"]["interrupted"] is False

    (prompt,) = provider.answer_calls
    assert prompt[0].role == "system"
    assert "[12:04] Profesor: Ahora vamos a estudiar gradient descent." in prompt[0].content
    assert "Título: Clase 03 - Redes neuronales" in prompt[0].content
    # La pregunta va sola: con material pegado, un modelo pequeno lo copia.
    assert prompt[-1] == PromptMessage("user", "¿Qué se acordó al final?")
    # Una clase corta pide la ventana mas pequena, no la maxima.
    assert provider.contexts == [8192]


async def test_context_window_grows_with_the_class(settings: Settings) -> None:
    settings.ensure_directories()
    container = build_container(settings)
    repository = container.transcription_repository
    repository.save(long_transcription("dos-horas"))
    repository.save(long_transcription("seis-horas", minutes=360))
    provider = FakeChatProvider()
    service = install_provider(container, provider)

    two_hours = await ask(service, "dos-horas", "Resumen")
    six_hours = await ask(service, "seis-horas", "Resumen")

    # Dos horas caben enteras en 32k: el modelo lee toda la transcripcion.
    assert next(e for e in two_hours if e["type"] == "start")["mode"] == "full"
    assert provider.contexts[0] == 32_768
    assert "la practica se entrega el viernes" in provider.answer_calls[0][0].content
    assert sum(estimate_tokens(m.content) for m in provider.answer_calls[0]) < 32_768
    # Seis horas necesitan 64k y siguen leyendose enteras, sin notas.
    assert next(e for e in six_hours if e["type"] == "start")["mode"] == "full"
    assert provider.contexts[-1] == 65_536
    assert provider.note_calls == []


async def test_conversation_is_saved_next_to_the_transcription(
    chat_container: ServiceContainer,
) -> None:
    chat_container.transcription_repository.save(make_transcription("abc"))
    provider = FakeChatProvider()
    service = install_provider(chat_container, provider)

    await ask(service, "abc", "Primera pregunta")
    await ask(service, "abc", "Segunda pregunta")

    messages = service.conversation("abc")
    assert [m.role for m in messages] == [
        ChatRole.USER,
        ChatRole.ASSISTANT,
        ChatRole.USER,
        ChatRole.ASSISTANT,
    ]
    assert messages[1].model == "fake-model"
    stored = chat_container.storage_paths.for_job("abc").transcript_dir / CHAT_DOCUMENT
    assert json.loads(stored.read_text(encoding="utf-8"))["messages"][0]["content"] == (
        "Primera pregunta"
    )

    # La segunda pregunta lleva la primera como historial.
    second = provider.answer_calls[1]
    assert [m.role for m in second] == ["system", "user", "assistant", "user"]
    assert second[1].content == "Primera pregunta"


async def test_clear_keeps_the_class_and_empties_the_conversation(
    chat_container: ServiceContainer,
) -> None:
    repository = chat_container.transcription_repository
    repository.save(make_transcription("abc"))
    service = install_provider(chat_container, FakeChatProvider())
    await ask(service, "abc", "Pregunta")

    service.clear("abc")

    assert service.conversation("abc") == []
    assert repository.get("abc").segments  # la transcripcion sigue intacta


async def test_long_class_is_digested_once_and_reused(settings: Settings) -> None:
    small = settings.model_copy(update={"chat_context_tokens": 4096})
    small.ensure_directories()
    container = build_container(small)
    container.transcription_repository.save(long_transcription("abc"))
    provider = FakeChatProvider()
    service = install_provider(container, provider)

    events = await ask(service, "abc", "¿Qué algoritmo usa OSPF?")

    statuses = [event for event in events if event["type"] == "status"]
    assert statuses and statuses[0]["current"] == 1
    assert statuses[-1]["current"] == statuses[-1]["total"] == len(provider.note_calls)
    start = next(event for event in events if event["type"] == "start")
    assert start["mode"] == "digest"

    (prompt,) = provider.answer_calls
    assert "notas del tramo" in prompt[0].content
    assert "Aqui tienes las notas" not in prompt[0].content  # sin la frase de cortesia
    assert "palabras como máximo" in provider.note_calls[0][-1].content
    material = prompt[0].content
    assert "Dijkstra" in material  # fragmento encontrado por la pregunta
    assert "la practica se entrega el viernes" in material  # final de la grabacion
    assert prompt[-1] == PromptMessage("user", "¿Qué algoritmo usa OSPF?")
    assert set(provider.contexts) == {4096}  # misma ventana en notas y respuesta
    # Nada de lo enviado desborda la ventana de contexto.
    assert sum(estimate_tokens(m.content) for m in prompt) < 4096

    # La segunda pregunta no vuelve a resumir la clase.
    notes_before = len(provider.note_calls)
    events = await ask(service, "abc", "¿Y cuándo se entrega la práctica?")
    assert not [event for event in events if event["type"] == "status"]
    assert len(provider.note_calls) == notes_before
    # Y en el historial va la pregunta tal cual, sin los fragmentos.
    assert provider.answer_calls[1][1].content == "¿Qué algoritmo usa OSPF?"


async def test_failure_midway_keeps_the_partial_answer(chat_container: ServiceContainer) -> None:
    chat_container.transcription_repository.save(make_transcription("abc"))
    service = install_provider(chat_container, FakeChatProvider(fail_after=1))

    events = await ask(service, "abc", "Pregunta")

    assert [event["type"] for event in events] == ["start", "delta", "error"]
    assert events[-1]["error"] == "CHAT_FAILED" and events[-1]["saved"] is True
    saved = service.conversation("abc")
    assert saved[-1].content == "Se acordo" and saved[-1].interrupted is True


async def test_failure_before_any_text_saves_nothing(chat_container: ServiceContainer) -> None:
    chat_container.transcription_repository.save(make_transcription("abc"))
    service = install_provider(chat_container, FakeChatProvider(fail_after=0))

    events = await ask(service, "abc", "Pregunta")

    assert events[-1]["type"] == "error" and events[-1]["saved"] is False
    assert service.conversation("abc") == []


async def test_stopping_the_stream_saves_what_was_generated(
    chat_container: ServiceContainer,
) -> None:
    chat_container.transcription_repository.save(make_transcription("abc"))
    service = install_provider(chat_container, FakeChatProvider())
    prepared = await service.prepare("abc", "Pregunta")

    stream = service.answer(prepared)
    async for event in stream:
        if event["type"] == "delta":
            break
    await stream.aclose()  # el navegador corta la conexion

    saved = service.conversation("abc")
    assert saved[-1].content == "Se acordo" and saved[-1].interrupted is True
    # El modelo queda libre para la siguiente pregunta.
    assert (await ask(service, "abc", "Otra"))[-1]["type"] == "done"


class _FakeWhisper:
    def __init__(self) -> None:
        self.released = 0

    def release(self) -> None:
        self.released += 1


async def test_answering_frees_whisper_unless_a_job_is_running(
    chat_container: ServiceContainer,
) -> None:
    whisper = _FakeWhisper()
    chat_container.__dict__["transcription_service"] = whisper
    chat_container.transcription_repository.save(make_transcription("abc"))
    service = install_provider(chat_container, FakeChatProvider())

    await ask(service, "abc", "Pregunta")
    assert whisper.released == 1  # el modelo del chat no cabe en la GPU junto a Whisper

    chat_container.transcription_workflow.create_job(
        target_id="abc", filename="clase03.m4a", title="Clase", subject=None, lecture=None
    )
    await ask(service, "abc", "Otra pregunta")
    assert whisper.released == 1  # hay una transcripcion en cola: Whisper se queda


async def test_only_one_answer_at_a_time(chat_container: ServiceContainer) -> None:
    chat_container.transcription_repository.save(make_transcription("abc"))
    service = install_provider(chat_container, FakeChatProvider())
    prepared = await service.prepare("abc", "Pregunta")
    stream = service.answer(prepared)
    await anext(stream)

    with pytest.raises(ChatBusyError):
        await service.prepare("abc", "Otra")
    with pytest.raises(ChatBusyError):
        service.clear("abc")
    await stream.aclose()


async def test_prepare_rejects_what_cannot_be_answered(chat_container: ServiceContainer) -> None:
    provider = FakeChatProvider()
    service = install_provider(chat_container, provider)

    with pytest.raises(TranscriptionNotFoundError):
        await service.prepare("nope", "Pregunta")
    with pytest.raises(TranscriptionNotFoundError):
        service.conversation("nope")

    chat_container.transcription_repository.save(make_transcription("abc"))
    provider.installed = False
    with pytest.raises(ChatModelMissingError):
        await service.prepare("abc", "Pregunta")
    provider.reachable = False
    with pytest.raises(ChatUnavailableError):
        await service.prepare("abc", "Pregunta")


def test_missing_error_is_exported() -> None:
    # La ruta depende de que una clase sin transcribir responda 404 con este codigo.
    assert TranscriptionMissingError.code == "TRANSCRIPTION_MISSING"
