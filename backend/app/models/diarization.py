"""Modelos de dominio de la diarizacion de hablantes.

Los hablantes son **identificadores anonimos** (`SPEAKER_00`, `SPEAKER_01`...)
que asigna el motor por sesion. No se identifica biometricamente a nadie ni se
guardan nombres reales.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class SpeechTurn(BaseModel):
    """Intervalo continuo en el que habla un hablante."""

    model_config = ConfigDict(frozen=True)

    start: float = Field(ge=0.0)
    end: float = Field(ge=0.0)
    speaker: str

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)

    def overlap_with(self, start: float, end: float) -> float:
        """Segundos de solape con el intervalo `[start, end]`."""
        return max(0.0, min(self.end, end) - max(self.start, start))


def has_overlap(turns: list[SpeechTurn]) -> bool:
    """True si algun turno empieza antes de que termine el anterior.

    Una grabacion mono no permite separar dos voces simultaneas; solo se deja
    constancia de que ocurrio.
    """
    latest_end = -1.0
    for turn in sorted(turns, key=lambda t: (t.start, t.end)):
        if turn.start < latest_end - 1e-6:
            return True
        latest_end = max(latest_end, turn.end)
    return False


class DiarizationResult(BaseModel):
    """Salida cruda del motor de diarizacion para una grabacion."""

    turns: list[SpeechTurn] = Field(default_factory=list)
    #: Version sin solapes (un hablante por instante) si el motor la ofrece;
    #: es la mas comoda para asignar texto a hablantes.
    exclusive_turns: list[SpeechTurn] | None = None
    engine: str
    model: str
    device: str | None = None
    processing_seconds: float | None = Field(default=None, ge=0.0)
    overlap_detected: bool = False

    @property
    def speakers(self) -> list[str]:
        return sorted({turn.speaker for turn in self.turns})

    @property
    def turns_for_assignment(self) -> list[SpeechTurn]:
        """Turnos exclusivos si existen; si no, los normales."""
        return self.exclusive_turns if self.exclusive_turns is not None else self.turns


class SpeakerStats(BaseModel):
    """Tiempo de habla acumulado de un hablante."""

    speaker: str
    speaking_seconds: float = Field(ge=0.0)
    #: Fraccion del tiempo total de habla (0-1).
    share: float = Field(ge=0.0, le=1.0)
    turns: int = Field(ge=0)


class DominantSpeakerAnalysis(BaseModel):
    """Quien habla mas y con cuanta seguridad podemos llamarle "profesor".

    La regla es una heuristica: el hablante con mayor tiempo **acumulado** de
    habla. Funciona en una clase magistral y puede fallar en una clase muy
    participativa o con dos profesores, por eso se guarda la participacion,
    el margen sobre el segundo y un veredicto de confianza.
    """

    speakers: list[SpeakerStats] = Field(default_factory=list)
    total_speech_seconds: float = Field(default=0.0, ge=0.0)
    dominant_speaker: str | None = None
    dominant_speaker_share: float | None = Field(default=None, ge=0.0, le=1.0)
    #: Diferencia de participacion respecto al segundo hablante (0-1).
    dominant_speaker_margin: float | None = Field(default=None, ge=0.0, le=1.0)
    dominant_speaker_confident: bool = False
    min_share: float
    min_margin: float
    reason: str | None = None

    @property
    def speaker_count(self) -> int:
        return len(self.speakers)


class DiarizationStatus(StrEnum):
    """Que paso con la diarizacion en un trabajo concreto."""

    DISABLED = "disabled"  # desactivada por configuracion o por el usuario
    UNAVAILABLE = "unavailable"  # no instalada / sin token / sin modelo
    APPLIED = "applied"
    NO_SPEECH = "no_speech"  # el motor no encontro habla
    FAILED = "failed"  # fallo en tiempo de ejecucion; se continuo sin ella


class DiarizationSummary(BaseModel):
    """Resumen persistido junto a la transcripcion y expuesto a la interfaz."""

    status: DiarizationStatus = DiarizationStatus.DISABLED
    enabled: bool = False
    #: El usuario pidio quedarse solo con la voz principal.
    professor_only_requested: bool = False
    engine: str | None = None
    model: str | None = None
    device: str | None = None

    speaker_count: int = Field(default=0, ge=0)
    total_speech_seconds: float = Field(default=0.0, ge=0.0)
    speakers: list[SpeakerStats] = Field(default_factory=list)
    dominant_speaker: str | None = None
    dominant_speaker_share: float | None = Field(default=None, ge=0.0, le=1.0)
    dominant_speaker_margin: float | None = Field(default=None, ge=0.0, le=1.0)
    dominant_speaker_confident: bool = False
    overlap_detected: bool = False

    processing_seconds: float | None = Field(default=None, ge=0.0)
    #: Explicacion legible (por que se omitio o fallo). Nunca un stack trace.
    detail: str | None = None

    @property
    def applied(self) -> bool:
        return self.status is DiarizationStatus.APPLIED

    @property
    def professor_filter_active(self) -> bool:
        """Solo se filtra cuando se pidio y hay una voz claramente dominante."""
        return self.applied and self.professor_only_requested and self.dominant_speaker_confident

    @classmethod
    def from_analysis(
        cls,
        result: DiarizationResult,
        analysis: DominantSpeakerAnalysis,
        *,
        professor_only_requested: bool,
    ) -> DiarizationSummary:
        status = (
            DiarizationStatus.APPLIED if analysis.speaker_count else DiarizationStatus.NO_SPEECH
        )
        return cls(
            status=status,
            enabled=True,
            professor_only_requested=professor_only_requested,
            engine=result.engine,
            model=result.model,
            device=result.device,
            speaker_count=analysis.speaker_count,
            total_speech_seconds=analysis.total_speech_seconds,
            speakers=analysis.speakers,
            dominant_speaker=analysis.dominant_speaker,
            dominant_speaker_share=analysis.dominant_speaker_share,
            dominant_speaker_margin=analysis.dominant_speaker_margin,
            dominant_speaker_confident=analysis.dominant_speaker_confident,
            overlap_detected=result.overlap_detected,
            processing_seconds=result.processing_seconds,
            detail=analysis.reason,
        )
