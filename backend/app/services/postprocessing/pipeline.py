"""Cadena de postprocesado."""

from __future__ import annotations

from collections.abc import Sequence

from app.core.logging import get_logger
from app.models.subject import SubjectProfile
from app.models.transcription import Transcription
from app.services.postprocessing.base import PostProcessor
from app.services.postprocessing.whitespace import WhitespaceNormalizer

logger = get_logger(__name__)


class PostProcessingPipeline:
    """Aplica en orden una lista de `PostProcessor`.

    Anadir correccion tecnica mediante vocabulario o LLM sera anadir un paso
    mas a esta lista, sin tocar API ni servicio de transcripcion.
    """

    def __init__(self, processors: Sequence[PostProcessor] | None = None) -> None:
        self._processors: list[PostProcessor] = list(
            processors if processors is not None else [WhitespaceNormalizer()]
        )

    @property
    def steps(self) -> list[str]:
        return [processor.name for processor in self._processors]

    def add(self, processor: PostProcessor) -> None:
        self._processors.append(processor)

    def run(
        self,
        transcription: Transcription,
        subject: SubjectProfile | None = None,
    ) -> Transcription:
        result = transcription
        for processor in self._processors:
            logger.debug("Postprocesado: %s", processor.name)
            result = processor.process(result, subject)
        return result
