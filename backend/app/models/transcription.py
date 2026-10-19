"""Modelos de dominio de una transcripcion.

Una transcripcion completada es una entidad persistente de la biblioteca:
grabacion original + documento + exports + metadatos. Todos los instantes son
timezone-aware (UTC).

Vistas del texto:

- **full**: todos los segmentos, cada uno con su hablante (si hubo diarizacion).
- **professor**: solo los segmentos del hablante dominante; existe unicamente
  cuando la deteccion fue fiable (`diarization.professor_filter_active`).
- **primary**: la que usa la aplicacion por defecto (professor si existe, si
  no full). Es la base de los apuntes: los alumnos no deben contaminarlos.

Los segmentos de otros hablantes **nunca se borran** del documento; solo se
etiquetan. Asi se puede depurar una mala clasificacion.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.diarization import DiarizationSummary


def _new_id() -> str:
    return uuid.uuid4().hex


def _utcnow() -> datetime:
    return datetime.now(UTC)


def title_from_filename(filename: str | None) -> str:
    """Titulo por defecto: nombre del archivo sin extension."""
    stem = Path(filename).stem.strip() if filename else ""
    return stem or "Clase sin titulo"


class RecordedAtSource(StrEnum):
    """De donde salio la fecha de la clase (ver `services/audio/metadata.py`)."""

    AUDIO_METADATA = "audio_metadata"
    FILE_MODIFIED = "file_modified"
    UPLOAD = "upload"
    #: Producto de una operacion de audio: fecha de la fuente mas el desplazamiento.
    DERIVED = "derived"


class SpeakerRole(StrEnum):
    """Papel anonimo de un hablante en la clase."""

    PROFESSOR = "professor"
    OTHER = "other"


class TranscriptView(StrEnum):
    """Que segmentos se muestran o exportan."""

    PRIMARY = "primary"
    PROFESSOR = "professor"
    FULL = "full"


class LanguageShare(BaseModel):
    """Cuanto de la transcripcion esta en un idioma."""

    code: str
    seconds: float = Field(default=0.0, ge=0.0)
    #: Fraccion 0-1 del tiempo con idioma conocido.
    share: float = Field(default=0.0, ge=0.0, le=1.0)
    segments: int = Field(default=0, ge=0)


def summarise_languages(segments: list[TranscriptionSegment]) -> list[LanguageShare]:
    """Desglose por idioma a partir de los segmentos (mas hablado primero).

    Solo cuentan los segmentos con idioma: los documentos anteriores a la
    transcripcion multilingue no lo tienen y devuelven una lista vacia.
    """
    seconds: dict[str, float] = {}
    counts: dict[str, int] = {}
    for segment in segments:
        code = segment.detected_language
        if not code:
            continue
        seconds[code] = seconds.get(code, 0.0) + segment.duration
        counts[code] = counts.get(code, 0) + 1
    if not counts:
        return []
    total = sum(seconds.values())
    shares = [
        LanguageShare(
            code=code,
            seconds=round(seconds[code], 3),
            share=round(seconds[code] / total, 4) if total > 0 else round(1 / len(counts), 4),
            segments=counts[code],
        )
        for code in counts
    ]
    # Empate en segundos (segmentos de duracion 0): decide el numero de segmentos.
    return sorted(shares, key=lambda item: (item.seconds, item.segments), reverse=True)


class TranscriptionSegment(BaseModel):
    """Fragmento temporal de la transcripcion."""

    model_config = ConfigDict(populate_by_name=True)

    index: int = Field(default=0, ge=0)
    start: float = Field(ge=0.0, description="Inicio en segundos desde el comienzo.")
    end: float = Field(ge=0.0, description="Fin en segundos desde el comienzo.")
    text: str

    #: Identificador anonimo del hablante (`SPEAKER_00`), si hubo diarizacion.
    speaker: str | None = None
    #: `professor` solo cuando la deteccion del dominante fue fiable.
    speaker_role: SpeakerRole | None = None
    detected_language: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    no_speech_probability: float | None = Field(default=None, ge=0.0, le=1.0)

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)

    @property
    def is_professor(self) -> bool:
        return self.speaker_role is SpeakerRole.PROFESSOR


class TranscriptionMetadata(BaseModel):
    """Como se genero la transcripcion (motor, modelo, dispositivo...)."""

    engine: str = "faster-whisper"
    model: str
    #: Lo que pedia la configuracion (`auto`, `cuda`, `cpu`).
    requested_device: str | None = None
    #: Lo que se acabo usando de verdad.
    device: str
    compute_type: str
    gpu_name: str | None = None

    beam_size: int | None = None
    vad_filter: bool | None = None
    #: Idioma impuesto (None = deteccion automatica).
    language_hint: str | None = None
    #: True si el idioma se detecto en cada ventana de 30 s (audio con varios
    #: idiomas). None en documentos anteriores.
    multilingual: bool | None = None
    #: Idiomas entre los que se permitio elegir (vacio = cualquiera).
    allowed_languages: list[str] = Field(default_factory=list)
    #: Segundos de reloj empleados solo en transcribir.
    processing_seconds: float | None = Field(default=None, ge=0.0)
    extra: dict[str, Any] = Field(default_factory=dict)


class AudioInfo(BaseModel):
    """La grabacion original tal y como se conserva en la biblioteca."""

    #: Nombre del archivo almacenado (`original.m4a`), NO el nombre del usuario.
    filename: str
    media_type: str = "application/octet-stream"
    duration_seconds: float = Field(default=0.0, ge=0.0)
    size_bytes: int = Field(default=0, ge=0)


class ProcessingMetrics(BaseModel):
    """Tiempos de reloj de cada fase, para comparar modelos y ajustes."""

    preparation_seconds: float | None = Field(default=None, ge=0.0)
    diarization_seconds: float | None = Field(default=None, ge=0.0)
    transcription_seconds: float | None = Field(default=None, ge=0.0)
    postprocessing_seconds: float | None = Field(default=None, ge=0.0)
    total_processing_seconds: float | None = Field(default=None, ge=0.0)


class Transcription(BaseModel):
    """Resultado completo de transcribir una grabacion."""

    id: str = Field(default_factory=_new_id)
    #: Identificador de esta version de la transcripcion (una clase puede tener
    #: varias: distintos modelos o ajustes). None en documentos antiguos.
    version_id: str | None = None
    #: Titulo legible; si el usuario no lo dio, el nombre del archivo sin extension.
    title: str = ""
    #: Nombre original del archivo subido. Es metadato, nunca un identificador.
    filename: str
    original_filename: str | None = None
    duration_seconds: float = Field(default=0.0, ge=0.0)

    created_at: datetime = Field(default_factory=_utcnow)
    started_at: datetime | None = None
    completed_at: datetime | None = None

    #: Cuando se dio la clase: metadatos del audio > fecha del archivo en el
    #: equipo del usuario > fecha de subida. Es lo que ordena la biblioteca.
    #: Los documentos anteriores a este campo no lo tienen (se usa `created_at`).
    recorded_at: datetime | None = None
    recorded_at_source: RecordedAtSource | None = None

    # Idioma dominante. Las clases pueden mezclar idiomas (ES y luego EN): cada
    # segmento lleva su propio `detected_language` y `languages` resume cuanto
    # hay de cada uno. Ambos se recalculan desde los segmentos al construir el
    # documento, asi que un tramo recortado solo en ingles dice "en".
    detected_language: str | None = None
    language_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    languages: list[LanguageShare] = Field(default_factory=list)

    subject: str | None = None
    lecture: str | None = None

    segments: list[TranscriptionSegment] = Field(default_factory=list)
    metadata: TranscriptionMetadata
    audio: AudioInfo | None = None
    diarization: DiarizationSummary = Field(default_factory=DiarizationSummary)
    metrics: ProcessingMetrics | None = None

    @model_validator(mode="after")
    def _fill_defaults(self) -> Transcription:
        # Documentos anteriores a la biblioteca no tenian titulo ni nombre
        # original: se derivan del nombre de archivo sin tocar el archivo.
        if not self.original_filename:
            self.original_filename = self.filename
        if not self.title.strip():
            self.title = title_from_filename(self.original_filename)
        self.refresh_languages()
        return self

    def refresh_languages(self) -> None:
        """Recalcula `languages` y el idioma dominante desde los segmentos.

        Sin idioma por segmento (documentos antiguos) no se toca nada.
        """
        shares = summarise_languages(self.segments)
        if not shares:
            return
        self.languages = shares
        self.detected_language = shares[0].code

    # -- Vistas -------------------------------------------------------------

    @property
    def sort_timestamp(self) -> datetime:
        """Instante por el que se ordena la biblioteca (mas reciente primero)."""
        return self.recorded_at or self.created_at

    @property
    def model(self) -> str:
        return self.metadata.model

    @property
    def language_codes(self) -> list[str]:
        """Idiomas presentes, mas hablado primero (o el detectado si no hay desglose)."""
        if self.languages:
            return [share.code for share in self.languages]
        return [self.detected_language] if self.detected_language else []

    @property
    def is_multilingual(self) -> bool:
        return len(self.languages) > 1

    @property
    def device(self) -> str:
        return self.metadata.device

    @property
    def has_professor_view(self) -> bool:
        """Solo hay vista "profesor" si la deteccion del dominante fue fiable."""
        return self.diarization.professor_filter_active and any(
            segment.is_professor for segment in self.segments
        )

    @property
    def primary_view(self) -> TranscriptView:
        return TranscriptView.PROFESSOR if self.has_professor_view else TranscriptView.FULL

    @property
    def professor_segments(self) -> list[TranscriptionSegment]:
        return [segment for segment in self.segments if segment.is_professor]

    def segments_for(self, view: TranscriptView) -> list[TranscriptionSegment]:
        """Segmentos de la vista pedida; `primary` resuelve a la vista por defecto."""
        if view is TranscriptView.PRIMARY:
            view = self.primary_view
        if view is TranscriptView.PROFESSOR:
            return self.professor_segments if self.has_professor_view else list(self.segments)
        return list(self.segments)

    @property
    def text(self) -> str:
        """Texto plano de la vista principal, un parrafo por segmento."""
        return self.text_for(TranscriptView.PRIMARY)

    @property
    def full_text(self) -> str:
        return self.text_for(TranscriptView.FULL)

    def text_for(self, view: TranscriptView) -> str:
        return "\n".join(
            segment.text.strip() for segment in self.segments_for(view) if segment.text.strip()
        )


class TranscriptionSummary(BaseModel):
    """Ficha ligera de una transcripcion (sin segmentos): `summary.json`."""

    id: str
    #: Version de la transcripcion a la que corresponde (None en fichas antiguas).
    version_id: str | None = None
    title: str
    original_filename: str | None = None
    subject: str | None = None
    lecture: str | None = None
    created_at: datetime
    completed_at: datetime | None = None
    recorded_at: datetime | None = None
    recorded_at_source: RecordedAtSource | None = None
    duration_seconds: float = Field(default=0.0, ge=0.0)
    segment_count: int = Field(default=0, ge=0)
    model: str
    device: str
    detected_language: str | None = None
    #: Idiomas presentes, mas hablado primero. Vacio en fichas antiguas.
    languages: list[str] = Field(default_factory=list)
    diarization_status: str = "disabled"
    speaker_count: int = Field(default=0, ge=0)
    dominant_speaker: str | None = None
    dominant_speaker_share: float | None = None
    dominant_speaker_confident: bool = False
    status: str = "completed"

    @property
    def sort_timestamp(self) -> datetime:
        return self.recorded_at or self.created_at

    @classmethod
    def from_transcription(cls, transcription: Transcription) -> TranscriptionSummary:
        diarization = transcription.diarization
        return cls(
            id=transcription.id,
            version_id=transcription.version_id,
            title=transcription.title,
            original_filename=transcription.original_filename,
            subject=transcription.subject,
            lecture=transcription.lecture,
            created_at=transcription.created_at,
            completed_at=transcription.completed_at,
            recorded_at=transcription.recorded_at,
            recorded_at_source=transcription.recorded_at_source,
            duration_seconds=transcription.duration_seconds,
            segment_count=len(transcription.segments),
            model=transcription.metadata.model,
            device=transcription.metadata.device,
            detected_language=transcription.detected_language,
            languages=transcription.language_codes,
            diarization_status=diarization.status.value,
            speaker_count=diarization.speaker_count,
            dominant_speaker=diarization.dominant_speaker,
            dominant_speaker_share=diarization.dominant_speaker_share,
            dominant_speaker_confident=diarization.dominant_speaker_confident,
        )
