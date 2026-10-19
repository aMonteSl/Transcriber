"""Postprocesado de transcripciones (correccion tecnica, limpieza...)."""

from app.services.postprocessing.base import NoOpPostProcessor, PostProcessor
from app.services.postprocessing.pipeline import PostProcessingPipeline
from app.services.postprocessing.whitespace import WhitespaceNormalizer

__all__ = [
    "NoOpPostProcessor",
    "PostProcessingPipeline",
    "PostProcessor",
    "WhitespaceNormalizer",
]
