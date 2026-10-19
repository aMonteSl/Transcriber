"""Reaprovechar una transcripcion al operar con su audio (funciones puras).

Dividir, recortar o unir grabaciones ya transcritas no obliga a volver a pasar
por Whisper: el texto y sus tiempos se pueden recalcular. Nada de aqui toca el
disco, FFmpeg ni la GPU; recibe documentos y las duraciones reales de los
productos (medidas por ffprobe) y devuelve documentos nuevos sin sellar del
todo (el flujo de trabajo les pone despues `audio` y la ficha).

Reglas:

- Un segmento pertenece al tramo donde cae su **punto medio**: cada segmento
  acaba en exactamente un producto (ni texto duplicado ni perdido). El ultimo
  tramo absorbe el segmento final, que a veces excede la duracion.
- Los tiempos se recortan al tramo y se rebasan al origen del producto.
- La diarizacion se **reconstruye** a partir de los segmentos del tramo, pero
  el veredicto de «voz principal» se **hereda**: los `speaker_role` se
  decidieron con la clase entera y un tramo de diez minutos de preguntas no
  debe hacer desaparecer la vista «profesor».
- Al unir, los hablantes se reetiquetan `P{i}:SPEAKER_xx` (los ids no son
  comparables entre grabaciones) y los desplazamientos usan la duracion real
  de cada audio, no el fin del ultimo segmento.
- `recorded_at` del producto = fecha de la fuente + desplazamiento
  (`RecordedAtSource.DERIVED`), asi la biblioteca lo ordena junto a su clase.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.models.diarization import (
    DiarizationResult,
    DiarizationStatus,
    DiarizationSummary,
    SpeechTurn,
)
from app.models.transcription import (
    RecordedAtSource,
    Transcription,
    TranscriptionSegment,
)
from app.services.audio.ranges import Range, complement
from app.services.diarization.dominant import DominantSpeakerDetector

_EPS = 1e-6


@dataclass(frozen=True)
class DerivedContext:
    """Lo que las derivaciones necesitan del exterior: el reloj y los umbrales."""

    now: datetime
    detector: DominantSpeakerDetector


@dataclass(frozen=True)
class ProductIdentity:
    """Identidad del documento derivado (la ficha del producto manda)."""

    product_id: str
    title: str
    original_filename: str
    subject: str | None = None
    lecture: str | None = None
    job_id: str | None = None


# -- Operaciones ---------------------------------------------------------------


def slice_transcription(
    source: Transcription,
    *,
    start: float,
    end: float,
    duration: float,
    identity: ProductIdentity,
    context: DerivedContext,
    operation: str = "split",
) -> Transcription:
    """Parte `[start, end]` de la fuente, rebasada a 0 y con `duration` real."""
    kept = [(float(start), float(end))]
    segments = _remap_segments(source.segments, kept, source_duration=_source_duration(source))
    diarization = _rebuild_diarization(source.diarization, segments, context=context)
    return _seal(
        source,
        segments,
        diarization,
        identity=identity,
        duration=duration,
        recorded_at=_derived_recorded_at(source, start),
        context=context,
        derived={
            "operation": operation,
            "source": {"id": source.id, "title": source.title},
            "range": [round(start, 3), round(end, 3)],
        },
    )


def split_transcription(
    source: Transcription,
    parts: Sequence[Range],
    *,
    durations: Sequence[float],
    identities: Sequence[ProductIdentity],
    context: DerivedContext,
) -> list[Transcription]:
    """Una transcripcion por parte; entre todas cubren cada segmento una sola vez."""
    if not (len(parts) == len(durations) == len(identities)):
        raise ValueError("parts, durations e identities deben tener la misma longitud.")
    source_duration = _source_duration(source)
    documents: list[Transcription] = []
    for index, ((start, end), duration, identity) in enumerate(
        zip(parts, durations, identities, strict=True)
    ):
        # La ultima parte es la cola de la grabacion: absorbe lo que quede
        # aunque la interfaz haya redondeado `end` por debajo de la duracion.
        segments = _remap_segments(
            source.segments,
            [(start, end)],
            source_duration=source_duration,
            final_absorbs=index == len(parts) - 1,
        )
        diarization = _rebuild_diarization(source.diarization, segments, context=context)
        documents.append(
            _seal(
                source,
                segments,
                diarization,
                identity=identity,
                duration=duration,
                recorded_at=_derived_recorded_at(source, start),
                context=context,
                derived={
                    "operation": "split",
                    "source": {"id": source.id, "title": source.title},
                    "range": [round(start, 3), round(end, 3)],
                    "part": index + 1,
                    "parts": len(parts),
                },
            )
        )
    return documents


def cut_out_ranges(
    source: Transcription,
    remove: Sequence[Range],
    *,
    duration: float,
    identity: ProductIdentity,
    context: DerivedContext,
) -> Transcription:
    """Elimina `remove` de la fuente; lo demas se junta con desplazamiento acumulado."""
    source_duration = _source_duration(source)
    kept = complement(remove, max(source_duration, max(end for _, end in remove)), min_length=0.0)
    segments = _remap_segments(source.segments, kept, source_duration=source_duration)
    diarization = _rebuild_diarization(source.diarization, segments, context=context)
    return _seal(
        source,
        segments,
        diarization,
        identity=identity,
        duration=duration,
        recorded_at=_derived_recorded_at(source, kept[0][0]),
        context=context,
        derived={
            "operation": "trim",
            "source": {"id": source.id, "title": source.title},
            "removed": [[round(s, 3), round(e, 3)] for s, e in remove],
            "kept": [[round(s, 3), round(e, 3)] for s, e in kept],
        },
    )


def concatenate_transcriptions(
    parts: Sequence[tuple[Transcription, float]],
    *,
    duration: float,
    identity: ProductIdentity,
    context: DerivedContext,
) -> Transcription:
    """Une varias transcripciones; `parts` son `(documento, duracion real del audio)`."""
    if not parts:
        raise ValueError("Hace falta al menos una parte.")
    segments: list[TranscriptionSegment] = []
    languages: Counter[str] = Counter()
    offset = 0.0
    for index, (document, audio_duration) in enumerate(parts):
        # Documentos anteriores al idioma por segmento: todo el documento estaba
        # en su idioma detectado (se imponia uno solo a toda la grabacion).
        fallback_language = None if document.languages else document.detected_language
        for segment in document.segments:
            speaker = f"P{index}:{segment.speaker}" if segment.speaker else None
            segments.append(
                segment.model_copy(
                    update={
                        "index": len(segments),
                        "start": round(segment.start + offset, 3),
                        "end": round(segment.end + offset, 3),
                        "speaker": speaker,
                        "detected_language": segment.detected_language or fallback_language,
                    }
                )
            )
        if document.detected_language:
            languages[document.detected_language] += max(0.0, audio_duration)
        offset += max(0.0, audio_duration)

    diarization = _merged_diarization([d for d, _ in parts], segments, context=context)
    base = parts[0][0]
    language = languages.most_common(1)[0][0] if languages else base.detected_language
    return _seal(
        base,
        segments,
        diarization,
        identity=identity,
        duration=duration,
        recorded_at=base.sort_timestamp,
        context=context,
        derived={
            "operation": "merge",
            "sources": [{"id": d.id, "title": d.title} for d, _ in parts],
            "offsets": [round(v, 3) for v in _offsets([a for _, a in parts])],
        },
        detected_language=language,
    )


def copy_for_enhanced(
    source: Transcription,
    *,
    duration: float,
    identity: ProductIdentity,
    context: DerivedContext,
    detail: str | None = None,
) -> Transcription:
    """Mejorar sin quitar silencios conserva la linea temporal: copia exacta."""
    segments = [
        segment.model_copy(update={"index": index}) for index, segment in enumerate(source.segments)
    ]
    diarization = source.diarization.model_copy(update={"processing_seconds": None})
    return _seal(
        source,
        segments,
        diarization,
        identity=identity,
        duration=duration,
        recorded_at=source.sort_timestamp,
        context=context,
        derived={
            "operation": "enhance",
            "source": {"id": source.id, "title": source.title},
            "detail": detail,
        },
    )


# -- Internos ----------------------------------------------------------------


def _source_duration(source: Transcription) -> float:
    """Duracion declarada de la fuente (o el fin del ultimo segmento si no la hay)."""
    if source.duration_seconds:
        return float(source.duration_seconds)
    return max((segment.end for segment in source.segments), default=0.0)


def _offsets(durations: Sequence[float]) -> list[float]:
    offsets: list[float] = []
    total = 0.0
    for duration in durations:
        offsets.append(total)
        total += max(0.0, duration)
    return offsets


def _derived_recorded_at(source: Transcription, offset_seconds: float) -> datetime:
    return source.sort_timestamp + timedelta(seconds=max(0.0, offset_seconds))


def _remap_segments(
    segments: Sequence[TranscriptionSegment],
    kept: Sequence[Range],
    *,
    source_duration: float,
    final_absorbs: bool = False,
) -> list[TranscriptionSegment]:
    """Segmentos de los tramos `kept`, recortados, rebasados y reindexados.

    Un segmento cuyo punto medio cae justo en un limite pertenece al tramo
    siguiente. El ultimo tramo, si llega al final de la grabacion (o si
    `final_absorbs`), conserva los segmentos que exceden la duracion.
    """
    result: list[TranscriptionSegment] = []
    offset = 0.0
    for index, (start, end) in enumerate(kept):
        is_last = index == len(kept) - 1
        is_final = is_last and (final_absorbs or end >= source_duration - _EPS)
        for segment in segments:
            midpoint = (segment.start + segment.end) / 2.0
            if midpoint < start - _EPS:
                continue
            if midpoint >= end - _EPS and not is_final:
                continue
            new_start = max(segment.start, start) - start + offset
            new_end = (segment.end if is_final else min(segment.end, end)) - start + offset
            result.append(
                segment.model_copy(
                    update={
                        "index": len(result),
                        "start": round(max(0.0, new_start), 3),
                        "end": round(max(new_start, new_end), 3),
                    }
                )
            )
        offset += max(0.0, end - start)
    return result


def _turns(segments: Sequence[TranscriptionSegment]) -> list[SpeechTurn]:
    return [
        SpeechTurn(start=s.start, end=s.end, speaker=s.speaker)
        for s in segments
        if s.speaker and s.end > s.start
    ]


def _rebuild_diarization(
    source: DiarizationSummary,
    segments: Sequence[TranscriptionSegment],
    *,
    context: DerivedContext,
) -> DiarizationSummary:
    """Estadisticas del tramo con el veredicto de «profesor» heredado de la fuente."""
    if source.status is not DiarizationStatus.APPLIED:
        return source.model_copy(update={"processing_seconds": None})
    turns = _turns(segments)
    result = DiarizationResult(
        turns=turns,
        engine=source.engine or "derived",
        model=source.model or "derived",
        device=source.device,
        overlap_detected=source.overlap_detected,
    )
    analysis = context.detector.analyse(result)
    summary = DiarizationSummary.from_analysis(
        result, analysis, professor_only_requested=source.professor_only_requested
    )
    present = {turn.speaker for turn in turns}
    inherited = (
        source.professor_only_requested
        and source.dominant_speaker_confident
        and source.dominant_speaker in present
    )
    if inherited:
        share = next(
            (s.share for s in summary.speakers if s.speaker == source.dominant_speaker), None
        )
        return summary.model_copy(
            update={
                "dominant_speaker": source.dominant_speaker,
                "dominant_speaker_share": share,
                "dominant_speaker_confident": True,
                "processing_seconds": None,
                "detail": (
                    "Voz principal heredada de la clase de origen; "
                    "participacion recalculada sobre este tramo."
                ),
            }
        )
    return summary.model_copy(
        update={
            "dominant_speaker_confident": False,
            "processing_seconds": None,
            "detail": (
                "La voz principal de la clase de origen no interviene en este tramo."
                if source.dominant_speaker_confident and turns
                else source.detail
            ),
        }
    )


def _merged_diarization(
    documents: Sequence[Transcription],
    segments: Sequence[TranscriptionSegment],
    *,
    context: DerivedContext,
) -> DiarizationSummary:
    """Diarizacion de una union: estadisticas globales, profesor por parte."""
    summaries = [d.diarization for d in documents]
    if not all(s.status is DiarizationStatus.APPLIED for s in summaries):
        return DiarizationSummary(
            status=DiarizationStatus.DISABLED,
            enabled=any(s.enabled for s in summaries),
            professor_only_requested=any(s.professor_only_requested for s in summaries),
            detail=(
                "No todas las partes tenian analisis de hablantes; se conserva el texto completo."
            ),
        )
    turns = _turns(segments)
    first = summaries[0]
    result = DiarizationResult(
        turns=turns,
        engine=first.engine or "derived",
        model=first.model or "derived",
        device=first.device,
        overlap_detected=any(s.overlap_detected for s in summaries),
    )
    analysis = context.detector.analyse(result)
    requested = all(s.professor_only_requested for s in summaries)
    summary = DiarizationSummary.from_analysis(result, analysis, professor_only_requested=requested)
    confident = requested and all(s.dominant_speaker_confident for s in summaries)
    professor_seconds: Counter[str] = Counter()
    for segment in segments:
        if segment.is_professor and segment.speaker:
            professor_seconds[segment.speaker] += segment.duration
    if confident and professor_seconds:
        dominant = professor_seconds.most_common(1)[0][0]
        total = analysis.total_speech_seconds or 1.0
        return summary.model_copy(
            update={
                "dominant_speaker": dominant,
                "dominant_speaker_share": min(1.0, sum(professor_seconds.values()) / total),
                "dominant_speaker_confident": True,
                "processing_seconds": None,
                "detail": (
                    f"Voz principal heredada de cada parte ({len(documents)} grabaciones); "
                    "los hablantes se reetiquetan P<parte>:<hablante>."
                ),
            }
        )
    return summary.model_copy(
        update={
            "dominant_speaker_confident": False,
            "processing_seconds": None,
            "detail": (
                "Alguna parte no tenia una voz principal fiable; se conserva el texto completo."
            ),
        }
    )


def _seal(
    source: Transcription,
    segments: list[TranscriptionSegment],
    diarization: DiarizationSummary,
    *,
    identity: ProductIdentity,
    duration: float,
    recorded_at: datetime,
    context: DerivedContext,
    derived: dict[str, Any],
    detected_language: str | None = None,
) -> Transcription:
    """Documento nuevo: nada de id, titulo, fechas, audio ni metricas se hereda."""
    metadata = source.metadata.model_copy(
        update={
            "processing_seconds": None,
            "extra": {
                **source.metadata.extra,
                "derived": {**derived, "job_id": identity.job_id},
            },
        }
    )
    return Transcription(
        id=identity.product_id,
        version_id=None,
        title=identity.title,
        filename=identity.original_filename,
        original_filename=identity.original_filename,
        duration_seconds=max(0.0, float(duration)),
        created_at=context.now,
        started_at=None,
        completed_at=context.now,
        recorded_at=recorded_at,
        recorded_at_source=RecordedAtSource.DERIVED,
        detected_language=detected_language or source.detected_language,
        language_probability=source.language_probability,
        subject=identity.subject,
        lecture=identity.lecture,
        segments=segments,
        metadata=metadata,
        audio=None,
        diarization=diarization,
        metrics=None,
    )
