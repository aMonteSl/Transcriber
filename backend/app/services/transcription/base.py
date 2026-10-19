"""Contrato del motor de transcripcion.

La aplicacion depende de esta abstraccion, nunca de Faster-Whisper
directamente. Asi se pueden anadir mas adelante WhisperX, NVIDIA NeMo, la API
de OpenAI u otros motores sin tocar la API ni los servicios superiores.

El progreso viaja hacia arriba por callback, de modo que el motor no sabe nada
de trabajos ni de porcentajes globales:

    FasterWhisper -> TranscriptionService -> TranscriptionWorkflow -> JobRegistry -> API
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable

from pydantic import BaseModel, ConfigDict, Field

from app.models.media import PreparedAudio
from app.models.transcription import Transcription


class TranscriptionProgress(BaseModel):
    """Avance del motor dentro de una transcripcion concreta."""

    model_config = ConfigDict(frozen=True)

    #: Segundos de audio ya cubiertos por los segmentos emitidos.
    processed_seconds: float = Field(ge=0.0)
    #: Duracion total del audio, si se conoce.
    total_seconds: float | None = Field(default=None, ge=0.0)
    segments: int = Field(default=0, ge=0)

    @property
    def ratio(self) -> float:
        """Fraccion completada (0-1). 0 si no se conoce la duracion."""
        if not self.total_seconds:
            return 0.0
        return min(1.0, max(0.0, self.processed_seconds / self.total_seconds))


#: Callback opcional que el motor invoca a medida que avanza.
ProgressCallback = Callable[[TranscriptionProgress], None]


class TranscriptionOptions(BaseModel):
    """Parametros de una peticion concreta de transcripcion."""

    # None => deteccion automatica. Las clases mezclan espanol e ingles, por lo
    # que forzar un idioma solo tiene sentido si el usuario lo pide.
    language: str | None = None
    # Detectar el idioma en cada ventana de 30 s (None = `TRANSCRIPTION_MULTILINGUAL`).
    # Se ignora si hay un idioma impuesto.
    multilingual: bool | None = None
    # Idiomas entre los que puede elegir la deteccion (los de la asignatura).
    # Vacio = cualquiera de los de Whisper.
    allowed_languages: list[str] = Field(default_factory=list)
    # Contexto lexico (terminologia tecnica de la asignatura) para Whisper.
    initial_prompt: str | None = None
    beam_size: int | None = Field(default=None, ge=1)
    vad_filter: bool | None = None
    # Transcripcion literal: nunca traducir el contenido.
    task: str = "transcribe"
    subject: str | None = None
    lecture: str | None = None
    # Modelo de Whisper a usar en esta peticion (None => el de la configuracion).
    # Prioridad: peticion > perfil de la asignatura > `WHISPER_MODEL`.
    model: str | None = None


class TranscriptionService(ABC):
    """Interfaz que debe cumplir cualquier motor de transcripcion."""

    #: Identificador legible del motor (p. ej. `"faster-whisper"`).
    engine_name: str = "unknown"

    @abstractmethod
    def transcribe(
        self,
        audio: PreparedAudio,
        options: TranscriptionOptions | None = None,
        progress: ProgressCallback | None = None,
    ) -> Transcription:
        """Transcribe el audio normalizado y devuelve el resultado completo.

        Si se pasa `progress`, se invoca a medida que avanzan los segmentos. El
        motor no debe dejar que un fallo del callback interrumpa el trabajo.
        """

    @abstractmethod
    def is_available(self) -> bool:
        """True si el motor puede utilizarse en este equipo."""

    def runtime_issue(self) -> str | None:
        """Motivo legible por el que el motor no puede usarse ahora, o None.

        Es lo que muestran `/health` y el log de arranque; debe ser accionable
        (que instalar, que configurar), no un stack trace.
        """
        return None if self.is_available() else "El motor de transcripcion no esta disponible."

    def warmup(self) -> None:
        """Carga anticipada del modelo. Opcional; por defecto no hace nada."""
        return None

    def release(self) -> None:
        """Descarga el modelo y libera su memoria. Opcional e idempotente."""
        return None

    def describe(self) -> dict[str, object]:
        """Resumen del motor para el endpoint de health."""
        return {"engine": self.engine_name, "available": self.is_available()}
