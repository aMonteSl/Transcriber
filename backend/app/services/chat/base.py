"""Contrato de un proveedor de modelo de lenguaje para el chat.

El servicio de chat solo conoce esta interfaz: cambiar Ollama por otro motor
(local o no) es escribir otra implementacion, igual que con el motor de
transcripcion.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field


@dataclass(frozen=True)
class PromptMessage:
    """Mensaje tal y como se envia al modelo (`system`, `user` o `assistant`)."""

    role: str
    content: str


@dataclass(frozen=True)
class ProviderStatus:
    """Lo que el proveedor sabe de si mismo en este momento."""

    reachable: bool
    model: str
    model_installed: bool = False
    installed_models: list[str] = field(default_factory=list)
    detail: str | None = None


class ChatProvider(ABC):
    """Motor que genera texto a partir de una lista de mensajes."""

    #: Nombre estable del proveedor (`ollama`).
    name: str = "unknown"

    @property
    @abstractmethod
    def model(self) -> str:
        """Modelo con el que responde."""

    @abstractmethod
    async def status(self) -> ProviderStatus:
        """Comprueba, sin lanzar, si el motor responde y tiene el modelo."""

    @abstractmethod
    def stream(
        self,
        messages: Sequence[PromptMessage],
        *,
        max_tokens: int,
        context_tokens: int | None = None,
    ) -> AsyncIterator[str]:
        """Genera la respuesta fragmento a fragmento.

        `context_tokens` es la ventana de contexto que se pide para esta
        llamada (por defecto, la maxima configurada).

        Cerrar el iterador (cancelacion) debe detener la generacion en el motor.
        Lanza `ChatUnavailableError`, `ChatModelMissingError` o `ChatError`.
        """

    async def complete(
        self,
        messages: Sequence[PromptMessage],
        *,
        max_tokens: int,
        context_tokens: int | None = None,
    ) -> str:
        """Respuesta completa de una vez (para pasos internos, sin streaming a la UI)."""
        parts: list[str] = []
        async for fragment in self.stream(
            messages, max_tokens=max_tokens, context_tokens=context_tokens
        ):
            parts.append(fragment)
        return "".join(parts).strip()
