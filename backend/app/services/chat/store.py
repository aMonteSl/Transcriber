"""Persistencia de la conversacion de una clase.

    data/transcripts/<id>/chat.json

Vive dentro de la carpeta de la transcripcion a proposito: la papelera mueve
esa carpeta entera, asi que la conversacion se borra y se restaura con la
clase, y la limpieza de arranque no toca carpetas que tienen transcripcion.

Leer nunca escribe. Un `chat.json` ilegible no se borra: se aparta con otro
nombre y se empieza una conversacion nueva.
"""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import ValidationError

from app.core.logging import get_logger
from app.models.chat import ChatConversation
from app.services.storage.atomic import write_text_atomic
from app.services.storage.paths import StoragePaths

logger = get_logger(__name__)

CHAT_DOCUMENT = "chat.json"
_UNREADABLE_NAME = "chat.unreadable.json"


class ChatStore:
    """Lee y escribe `chat.json` por identificador de clase."""

    def __init__(self, paths: StoragePaths) -> None:
        self._paths = paths

    def _file(self, recording_id: str) -> Path:
        # `for_job` valida el identificador: nunca se acepta una ruta de fuera.
        return self._paths.for_job(recording_id).transcript_dir / CHAT_DOCUMENT

    def load(self, recording_id: str) -> ChatConversation:
        path = self._file(recording_id)
        if not path.is_file():
            return ChatConversation()
        try:
            return ChatConversation.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValidationError, ValueError) as exc:
            logger.warning("Conversacion ilegible en %s: %s", path, exc)
            return ChatConversation()

    def save(self, recording_id: str, conversation: ChatConversation) -> None:
        path = self._file(recording_id)
        if not path.parent.is_dir():
            # La clase se envio a la papelera mientras se respondia: no se
            # recrea su carpeta (la limpieza la tomaria por un trabajo roto).
            logger.info("Conversacion de %s no guardada: la clase ya no esta.", recording_id)
            return
        self._set_aside_if_unreadable(path)
        write_text_atomic(path, conversation.model_dump_json(indent=2))

    @staticmethod
    def _set_aside_if_unreadable(path: Path) -> None:
        if not path.is_file():
            return
        try:
            ChatConversation.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValidationError, ValueError):
            try:
                os.replace(path, path.with_name(_UNREADABLE_NAME))
            except OSError as exc:  # pragma: no cover - depende del SO
                logger.warning("No se pudo apartar %s: %s", path, exc)
