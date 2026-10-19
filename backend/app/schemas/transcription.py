"""Esquemas de la API de transcripciones y de la biblioteca."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.models.diarization import DiarizationSummary, SpeakerStats
from app.models.job import JobError
from app.models.transcription import Transcription, TranscriptionSegment


class SegmentResponse(BaseModel):
    """Segmento devuelto por la API."""

    index: int
    start: float
    end: float
    text: str
    speaker: str | None = None
    speaker_role: str | None = Field(default=None, description="professor | other | null")
    detected_language: str | None = None
    confidence: float | None = None

    @classmethod
    def from_segment(cls, segment: TranscriptionSegment) -> SegmentResponse:
        return cls(
            index=segment.index,
            start=segment.start,
            end=segment.end,
            text=segment.text,
            speaker=segment.speaker,
            speaker_role=segment.speaker_role.value if segment.speaker_role else None,
            detected_language=segment.detected_language,
            confidence=segment.confidence,
        )


class SpeakerStatsResponse(BaseModel):
    speaker: str
    speaking_seconds: float
    share: float
    turns: int

    @classmethod
    def from_domain(cls, stats: SpeakerStats) -> SpeakerStatsResponse:
        return cls(
            speaker=stats.speaker,
            speaking_seconds=stats.speaking_seconds,
            share=stats.share,
            turns=stats.turns,
        )


class DiarizationSummaryResponse(BaseModel):
    """Analisis de hablantes: identificadores anonimos, nunca nombres."""

    status: str = Field(description="disabled | unavailable | applied | no_speech | failed")
    enabled: bool
    professor_only_requested: bool
    engine: str | None = None
    model: str | None = None
    device: str | None = None
    speaker_count: int
    total_speech_seconds: float
    speakers: list[SpeakerStatsResponse]
    dominant_speaker: str | None = None
    dominant_speaker_share: float | None = None
    dominant_speaker_margin: float | None = None
    dominant_speaker_confident: bool
    overlap_detected: bool
    professor_filter_active: bool
    processing_seconds: float | None = None
    detail: str | None = None

    @classmethod
    def from_domain(cls, summary: DiarizationSummary) -> DiarizationSummaryResponse:
        return cls(
            status=summary.status.value,
            enabled=summary.enabled,
            professor_only_requested=summary.professor_only_requested,
            engine=summary.engine,
            model=summary.model,
            device=summary.device,
            speaker_count=summary.speaker_count,
            total_speech_seconds=summary.total_speech_seconds,
            speakers=[SpeakerStatsResponse.from_domain(s) for s in summary.speakers],
            dominant_speaker=summary.dominant_speaker,
            dominant_speaker_share=summary.dominant_speaker_share,
            dominant_speaker_margin=summary.dominant_speaker_margin,
            dominant_speaker_confident=summary.dominant_speaker_confident,
            overlap_detected=summary.overlap_detected,
            professor_filter_active=summary.professor_filter_active,
            processing_seconds=summary.processing_seconds,
            detail=summary.detail,
        )


class LanguageShareResponse(BaseModel):
    """Cuanto de la transcripcion esta en un idioma."""

    code: str
    seconds: float
    share: float = Field(description="Fraccion 0-1 del tiempo con idioma conocido.")
    segments: int


class ProcessingMetadataResponse(BaseModel):
    """Con que se genero la transcripcion (para comparar modelos luego)."""

    engine: str
    model: str
    requested_device: str | None = None
    resolved_device: str
    compute_type: str
    gpu_name: str | None = None
    processing_seconds: float | None = None
    language_hint: str | None = Field(
        default=None, description="Idioma impuesto; null = deteccion automatica."
    )
    multilingual: bool | None = Field(
        default=None, description="El idioma se detecto en cada ventana de 30 s."
    )
    allowed_languages: list[str] = Field(default_factory=list)


class ProcessingMetricsResponse(BaseModel):
    preparation_seconds: float | None = None
    diarization_seconds: float | None = None
    transcription_seconds: float | None = None
    postprocessing_seconds: float | None = None
    total_processing_seconds: float | None = None


class AudioInfoResponse(BaseModel):
    filename: str
    media_type: str
    duration_seconds: float
    size_bytes: int


class TranscriptionResponse(BaseModel):
    """Transcripcion completa (documento de la biblioteca)."""

    id: str
    version_id: str | None = Field(default=None, description="Version de la transcripcion.")
    title: str
    filename: str
    original_filename: str | None = None
    duration_seconds: float
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    recorded_at: datetime | None = Field(
        default=None, description="Cuando se dio la clase (ordena la biblioteca)."
    )
    recorded_at_source: str | None = Field(
        default=None, description="audio_metadata | file_modified | upload | derived | null"
    )
    detected_language: str | None = Field(default=None, description="Idioma dominante.")
    languages: list[LanguageShareResponse] = Field(
        default_factory=list,
        description="Desglose por idioma (mas hablado primero). Vacio en documentos antiguos.",
    )
    subject: str | None = None
    lecture: str | None = None
    processing: ProcessingMetadataResponse
    metrics: ProcessingMetricsResponse | None = None
    audio: AudioInfoResponse | None = None
    diarization: DiarizationSummaryResponse
    has_professor_view: bool = Field(description="Existe la vista 'solo profesor'.")
    primary_view: str = Field(description="Vista por defecto: professor | full.")
    segments: list[SegmentResponse]

    @classmethod
    def from_domain(cls, transcription: Transcription) -> TranscriptionResponse:
        meta = transcription.metadata
        metrics = transcription.metrics
        audio = transcription.audio
        return cls(
            id=transcription.id,
            version_id=transcription.version_id,
            title=transcription.title,
            filename=transcription.filename,
            original_filename=transcription.original_filename,
            duration_seconds=transcription.duration_seconds,
            created_at=transcription.created_at,
            started_at=transcription.started_at,
            completed_at=transcription.completed_at,
            recorded_at=transcription.recorded_at,
            recorded_at_source=(
                transcription.recorded_at_source.value if transcription.recorded_at_source else None
            ),
            detected_language=transcription.detected_language,
            languages=[
                LanguageShareResponse(
                    code=share.code,
                    seconds=share.seconds,
                    share=share.share,
                    segments=share.segments,
                )
                for share in transcription.languages
            ],
            subject=transcription.subject,
            lecture=transcription.lecture,
            processing=ProcessingMetadataResponse(
                engine=meta.engine,
                model=meta.model,
                requested_device=meta.requested_device,
                resolved_device=meta.device,
                compute_type=meta.compute_type,
                gpu_name=meta.gpu_name,
                processing_seconds=meta.processing_seconds,
                language_hint=meta.language_hint,
                multilingual=meta.multilingual,
                allowed_languages=list(meta.allowed_languages),
            ),
            metrics=(
                ProcessingMetricsResponse(
                    preparation_seconds=metrics.preparation_seconds,
                    diarization_seconds=metrics.diarization_seconds,
                    transcription_seconds=metrics.transcription_seconds,
                    postprocessing_seconds=metrics.postprocessing_seconds,
                    total_processing_seconds=metrics.total_processing_seconds,
                )
                if metrics
                else None
            ),
            audio=(
                AudioInfoResponse(
                    filename=audio.filename,
                    media_type=audio.media_type,
                    duration_seconds=audio.duration_seconds,
                    size_bytes=audio.size_bytes,
                )
                if audio
                else None
            ),
            diarization=DiarizationSummaryResponse.from_domain(transcription.diarization),
            has_professor_view=transcription.has_professor_view,
            primary_view=transcription.primary_view.value,
            segments=[SegmentResponse.from_segment(s) for s in transcription.segments],
        )


class JobErrorResponse(BaseModel):
    """Error de un trabajo: codigo estable + mensaje legible, sin stack trace."""

    code: str
    message: str

    @classmethod
    def from_domain(cls, error: JobError) -> JobErrorResponse:
        return cls(code=error.code, message=error.message)


class TranscriptionUpdateRequest(BaseModel):
    """Cuerpo de `PATCH /api/v1/transcriptions/{id}`: solo se aplica lo que se envia.

    `subject: null` o `lecture: ""` los vacian; un titulo en blanco se rechaza.
    `inbox: false` saca la grabacion de la bandeja (clasificarla); `true` la
    devuelve a ella.
    """

    title: str | None = Field(default=None, max_length=200)
    subject: str | None = Field(default=None, max_length=64)
    lecture: str | None = Field(default=None, max_length=120)
    inbox: bool | None = None

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str | None) -> str:
        cleaned = (value or "").strip()
        if not cleaned:
            raise ValueError("El titulo no puede estar vacio.")
        return cleaned

    @field_validator("subject", "lecture")
    @classmethod
    def _blank_is_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None

    def changes(self) -> dict[str, object]:
        """Solo los campos presentes en la peticion (aunque valgan null)."""
        return {name: getattr(self, name) for name in self.model_fields_set}
