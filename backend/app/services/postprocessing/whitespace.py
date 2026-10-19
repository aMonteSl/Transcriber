"""Limpieza basica del texto transcrito.

No corrige terminologia (eso llegara en V2 con el vocabulario de asignatura):
solo normaliza espacios y descarta segmentos vacios que Whisper genera a veces.
"""

from __future__ import annotations

import re

from app.models.subject import SubjectProfile
from app.models.transcription import Transcription
from app.services.postprocessing.base import PostProcessor

_MULTIPLE_SPACES = re.compile(r"[ \t]{2,}")


class WhitespaceNormalizer(PostProcessor):
    """Colapsa espacios repetidos y elimina segmentos sin contenido."""

    name = "whitespace"

    def process(
        self,
        transcription: Transcription,
        subject: SubjectProfile | None = None,
    ) -> Transcription:
        cleaned = []
        for segment in transcription.segments:
            text = _MULTIPLE_SPACES.sub(" ", segment.text).strip()
            if not text:
                continue
            cleaned.append(segment.model_copy(update={"text": text, "index": len(cleaned)}))
        return transcription.model_copy(update={"segments": cleaned})
