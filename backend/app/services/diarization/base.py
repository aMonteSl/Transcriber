"""Contrato del motor de diarizacion (quien habla y cuando).

La aplicacion depende de esta abstraccion, nunca de pyannote directamente. La
diarizacion es **opcional**: sin sus dependencias instaladas la aplicacion
arranca, transcribe y `/health` explica que falta.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable

from pydantic import BaseModel, ConfigDict, Field

from app.models.diarization import DiarizationResult
from app.models.media import PreparedAudio


class DiarizationProgress(BaseModel):
    """Avance del motor de diarizacion (fraccion 0-1 y paso en curso)."""

    model_config = ConfigDict(frozen=True)

    ratio: float = Field(ge=0.0, le=1.0)
    step: str | None = None


#: Callback opcional que el motor invoca a medida que avanza.
DiarizationProgressCallback = Callable[[DiarizationProgress], None]


class DiarizationService(ABC):
    """Interfaz que debe cumplir cualquier motor de diarizacion."""

    #: Identificador legible del motor (p. ej. `"pyannote"`).
    engine_name: str = "unknown"

    @abstractmethod
    def diarize(
        self,
        audio: PreparedAudio,
        progress: DiarizationProgressCallback | None = None,
    ) -> DiarizationResult:
        """Devuelve los turnos de habla del audio normalizado.

        El audio **no se modifica**: solo se anotan intervalos y hablantes.
        """

    @abstractmethod
    def is_available(self) -> bool:
        """True si el motor puede utilizarse ahora mismo en este equipo."""

    def runtime_issue(self) -> str | None:
        """Motivo legible y accionable por el que no esta disponible, o None."""
        return None if self.is_available() else "El motor de diarizacion no esta disponible."

    def release(self) -> None:
        """Libera el modelo y su memoria (GPU o RAM). Idempotente."""
        return None

    def describe(self) -> dict[str, object]:
        """Resumen del motor para `/health`."""
        return {"engine": self.engine_name, "available": self.is_available()}


class DisabledDiarizationService(DiarizationService):
    """Motor nulo: la diarizacion esta desactivada por configuracion."""

    engine_name = "disabled"

    def diarize(
        self,
        audio: PreparedAudio,
        progress: DiarizationProgressCallback | None = None,
    ) -> DiarizationResult:
        return DiarizationResult(engine=self.engine_name, model="none")

    def is_available(self) -> bool:
        return False

    def runtime_issue(self) -> str | None:
        return "La diarizacion esta desactivada (DIARIZATION_ENABLED=false)."
