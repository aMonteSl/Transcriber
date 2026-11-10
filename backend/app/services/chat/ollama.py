"""Proveedor de chat sobre Ollama (modelo de lenguaje local).

Ollama es un proceso aparte que sirve una API HTTP en el propio equipo
(`http://127.0.0.1:11434`). Aqui solo se habla con esa API: el backend no carga
ningun modelo de lenguaje ni compite por la GPU dentro de su proceso.

    GET  /api/tags   modelos descargados
    POST /api/chat   respuesta en streaming (una linea JSON por fragmento)
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence

import httpx

from app.core.config import Settings
from app.core.exceptions import ChatError, ChatModelMissingError, ChatUnavailableError
from app.core.logging import get_logger
from app.services.chat.base import ChatProvider, PromptMessage, ProviderStatus

logger = get_logger(__name__)

_STATUS_TIMEOUT_SECONDS = 3.0
_CONNECT_TIMEOUT_SECONDS = 5.0


def normalise_model_name(name: str) -> str:
    """`gemma3` y `gemma3:latest` son el mismo modelo para Ollama."""
    cleaned = name.strip()
    return cleaned if ":" in cleaned else f"{cleaned}:latest"


class OllamaChatProvider(ChatProvider):
    """Cliente de la API de Ollama."""

    name = "ollama"

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        #: Solo para tests: sustituye la red por un transporte simulado.
        self._transport = transport

    @property
    def model(self) -> str:
        return self._settings.chat_model

    @property
    def base_url(self) -> str:
        return self._settings.ollama_base_url

    def _client(self, *, read_timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(
                read_timeout, connect=_CONNECT_TIMEOUT_SECONDS, write=60.0, pool=5.0
            ),
            transport=self._transport,
            # Ollama esta en este equipo: un proxy del sistema solo puede estorbar.
            trust_env=False,
        )

    # -- Estado -------------------------------------------------------------

    async def status(self) -> ProviderStatus:
        try:
            async with self._client(read_timeout=_STATUS_TIMEOUT_SECONDS) as client:
                response = await client.get("/api/tags")
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            return ProviderStatus(
                reachable=False,
                model=self.model,
                detail=f"Ollama no responde en {self.base_url} ({type(exc).__name__}).",
            )

        models = payload.get("models") if isinstance(payload, dict) else None
        installed = sorted(
            str(entry.get("name") or entry.get("model"))
            for entry in (models or [])
            if isinstance(entry, dict) and (entry.get("name") or entry.get("model"))
        )
        wanted = normalise_model_name(self.model)
        present = any(normalise_model_name(name) == wanted for name in installed)
        return ProviderStatus(
            reachable=True,
            model=self.model,
            model_installed=present,
            installed_models=installed,
            detail=None if present else f"El modelo '{self.model}' no esta descargado.",
        )

    # -- Generacion ---------------------------------------------------------

    async def stream(
        self,
        messages: Sequence[PromptMessage],
        *,
        max_tokens: int,
        context_tokens: int | None = None,
    ) -> AsyncIterator[str]:
        payload = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": True,
            "keep_alive": self._settings.chat_keep_alive,
            # Los modelos que «razonan» (qwen3.5...) lo hacen por defecto, y en
            # una clase larga gastan la respuesta entera en pensar. Medido:
            # 192 s sin llegar a contestar, frente a ~25 s sin razonar.
            "think": self._settings.chat_think,
            "options": {
                # Sin esto Ollama usa su ventana por defecto (pequena) y recorta
                # el principio del prompt en silencio: la clase desapareceria.
                "num_ctx": context_tokens or self._settings.chat_context_tokens,
                "num_predict": max_tokens,
                "temperature": self._settings.chat_temperature,
            },
        }
        timeout = self._settings.chat_request_timeout_seconds
        try:
            async with (
                self._client(read_timeout=timeout) as client,
                client.stream("POST", "/api/chat", json=payload) as response,
            ):
                if response.status_code != httpx.codes.OK:
                    body = (await response.aread()).decode("utf-8", errors="replace")
                    raise self._http_error(response.status_code, body)
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except ValueError:
                        logger.warning("Linea no JSON de Ollama ignorada: %.80s", line)
                        continue
                    if chunk.get("error"):
                        raise ChatError(
                            "El modelo de lenguaje fallo al responder.",
                            detail=str(chunk["error"]),
                        )
                    # `message.thinking` (modelos que razonan) no se muestra.
                    text = (chunk.get("message") or {}).get("content") or ""
                    if text:
                        yield text
                    if chunk.get("done"):
                        logger.info(
                            "Ollama (%s): %s tokens de prompt, %s generados, fin=%s",
                            self.model,
                            chunk.get("prompt_eval_count"),
                            chunk.get("eval_count"),
                            chunk.get("done_reason"),
                        )
                        break
        except httpx.ConnectError as exc:
            raise ChatUnavailableError(
                "No se puede contactar con Ollama. Comprueba que esta arrancado.",
                detail=f"{self.base_url}: {exc}",
            ) from exc
        except httpx.TimeoutException as exc:
            raise ChatError(
                "El modelo de lenguaje ha tardado demasiado en responder.",
                detail=f"Sin respuesta en {timeout:.0f} s ({type(exc).__name__}).",
            ) from exc
        except httpx.HTTPError as exc:
            raise ChatError(
                "Se ha cortado la comunicacion con el modelo de lenguaje.",
                detail=f"{type(exc).__name__}: {exc}",
            ) from exc

    def _http_error(self, status_code: int, body: str) -> ChatError:
        detail = body.strip()
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict) and parsed.get("error"):
                detail = str(parsed["error"])
        except ValueError:
            pass
        if status_code == httpx.codes.NOT_FOUND:
            return ChatModelMissingError(
                f"El modelo '{self.model}' no esta descargado en Ollama.",
                detail=detail or f"Ejecuta: ollama pull {self.model}",
            )
        return ChatError(
            "El modelo de lenguaje ha devuelto un error.",
            detail=f"HTTP {status_code}: {detail[:500]}",
        )
