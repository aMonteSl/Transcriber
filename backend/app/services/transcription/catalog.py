"""Catalogo de modelos de Whisper que se pueden elegir al transcribir."""

from __future__ import annotations

from app.core.config import Settings
from app.core.exceptions import UnknownLanguageError, UnknownModelError
from app.services.transcription.base import TranscriptionService
from app.services.transcription.languages import known_languages, normalise_language


def available_models(settings: Settings, transcriber: TranscriptionService) -> list[str]:
    """Modelos ofrecidos por la interfaz: los del motor o, si no, los configurados."""
    described = transcriber.describe().get("available_models")
    models = [str(m) for m in described] if isinstance(described, list) else []
    if not models:
        models = list(settings.whisper_available_models)
    if settings.whisper_model not in models:
        models.insert(0, settings.whisper_model)
    return models


def ensure_known_model(
    model: str | None, settings: Settings, transcriber: TranscriptionService
) -> str | None:
    """Solo se aceptan modelos de la lista (evita descargas arbitrarias). None = por defecto."""
    if not model:
        return None
    allowed = available_models(settings, transcriber)
    if model not in allowed:
        raise UnknownModelError(
            f"El modelo '{model}' no esta disponible.",
            detail=f"Modelos permitidos: {', '.join(allowed)}.",
        )
    return model


def ensure_known_language(language: str | None) -> str | None:
    """Normaliza el idioma pedido. None / vacio / `auto` = deteccion automatica."""
    code = normalise_language(language)
    if code is None:
        return None
    if code not in known_languages():
        raise UnknownLanguageError(
            f"El idioma '{language}' no esta disponible.",
            detail="Usa un codigo ISO 639-1 como 'es' o 'en', o 'auto'.",
        )
    return code
