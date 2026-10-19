"""Esquemas de las operaciones de audio (dividir, recortar, unir, mejorar) y de la forma de onda."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from app.models.media import Waveform

#: Un tiempo: segundos (numero) o `[[HH:]MM:]SS[.fff]`.
Time = str | float | int


class ProductRequest(BaseModel):
    """Como guardar un producto: nombre y asignatura (una clase nueva)."""

    title: str = Field(min_length=1, max_length=200)
    subject: str | None = Field(default=None, max_length=64)

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("El titulo no puede estar vacio.")
        return cleaned

    @field_validator("subject")
    @classmethod
    def _blank_is_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class _OperationRequest(BaseModel):
    #: Dejar los productos en la bandeja «Grabaciones sin clasificar».
    inbox: bool = False
    #: Encolar la transcripcion de cada producto al terminar (en serie).
    transcribe_after: bool = False
    #: Modelo de Whisper para `transcribe_after`.
    model: str | None = Field(default=None, max_length=64)

    @field_validator("model")
    @classmethod
    def _model_blank_is_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class SplitRequest(_OperationRequest):
    """`POST /operations/split`: N cortes -> N+1 grabaciones nuevas."""

    source: str
    cuts: list[Time] = Field(min_length=1, max_length=50)
    #: Un producto por parte (cortes + 1); si falta, nombres automaticos.
    products: list[ProductRequest] | None = None
    #: Reutilizar la transcripcion de la fuente (si la tiene) en cada parte.
    reuse_transcription: bool = True
    #: Corte exacto recodificando a AAC (por defecto: sin recodificar, al frame).
    exact: bool = False


class TrimRequest(_OperationRequest):
    """`POST /operations/trim`: quitar tramos -> una grabacion nueva."""

    source: str
    remove: list[list[Time]] = Field(min_length=1, max_length=50)
    product: ProductRequest | None = None
    reuse_transcription: bool = True
    exact: bool = False


class MergeRequest(_OperationRequest):
    """`POST /operations/merge`: varias grabaciones -> una."""

    sources: list[str] = Field(min_length=2, max_length=50)
    product: ProductRequest | None = None
    #: Unir tambien las transcripciones (si todas las fuentes la tienen).
    reuse_transcription: bool = False


class EnhanceRequest(_OperationRequest):
    """`POST /operations/enhance`: mejorar el sonido -> una grabacion nueva."""

    source: str
    normalize: bool = True
    denoise: bool = True
    highpass: bool = True
    remove_silence: bool = False
    product: ProductRequest | None = None
    #: Copiar la transcripcion (solo posible si no se quitan silencios).
    reuse_transcription: bool = True


class WaveformResponse(BaseModel):
    """Forma de onda resumida: picos 0-1 por cubo."""

    buckets: int
    duration: float
    sample_rate: int
    peaks: list[float]

    @classmethod
    def from_domain(cls, waveform: Waveform) -> WaveformResponse:
        return cls(
            buckets=waveform.buckets,
            duration=waveform.duration,
            sample_rate=waveform.sample_rate,
            peaks=list(waveform.peaks),
        )
