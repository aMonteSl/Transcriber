"""Contrato del postprocesado de transcripciones.

Aqui vivira la correccion de terminologia tecnica (V2) y, mas adelante, la
generacion de apuntes. De momento solo se define la interfaz y una cadena de
pasos vacia para que la API ya llame al sitio correcto.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from app.models.subject import SubjectProfile
from app.models.transcription import Transcription


class PostProcessor(ABC):
    """Paso de postprocesado aplicable a una transcripcion."""

    name: str = "postprocessor"

    @abstractmethod
    def process(
        self,
        transcription: Transcription,
        subject: SubjectProfile | None = None,
    ) -> Transcription:
        """Devuelve la transcripcion transformada (puede ser la misma)."""


class NoOpPostProcessor(PostProcessor):
    """Paso neutro. Util como valor por defecto y en tests."""

    name = "noop"

    def process(
        self,
        transcription: Transcription,
        subject: SubjectProfile | None = None,
    ) -> Transcription:
        return transcription
