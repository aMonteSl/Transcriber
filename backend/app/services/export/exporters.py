"""Implementaciones concretas de exportadores."""

from __future__ import annotations

from app.models.transcription import (
    SpeakerRole,
    Transcription,
    TranscriptionSegment,
    TranscriptView,
)
from app.services.export.base import ExportFormat, TranscriptionExporter
from app.utils.timecode import (
    format_duration,
    format_hhmmss,
    format_srt_timestamp,
    format_vtt_timestamp,
)


def format_language_shares(transcription: Transcription) -> str:
    """`es 72 %, en 28 %` (mas hablado primero)."""
    return ", ".join(
        f"{share.code} {round(share.share * 100)} %" for share in transcription.languages
    )


def speaker_label(segment: TranscriptionSegment) -> str | None:
    """Etiqueta anonima del hablante para la vista completa, si se conoce."""
    if segment.speaker_role is SpeakerRole.PROFESSOR:
        return "Profesor"
    return segment.speaker


class TxtExporter(TranscriptionExporter):
    """Texto plano continuo, sin marcas de tiempo."""

    format = ExportFormat.TXT
    media_type = "text/plain; charset=utf-8"

    def render(
        self, transcription: Transcription, view: TranscriptView = TranscriptView.PRIMARY
    ) -> str:
        return transcription.text_for(view) + "\n"


class MarkdownExporter(TranscriptionExporter):
    """Markdown con una seccion por marca de tiempo."""

    format = ExportFormat.MD
    media_type = "text/markdown; charset=utf-8"

    def render(
        self, transcription: Transcription, view: TranscriptView = TranscriptView.PRIMARY
    ) -> str:
        resolved = self.resolve_view(transcription, view)
        lines = [f"# {transcription.title}", ""]

        meta = [
            f"- **Archivo:** {transcription.original_filename or transcription.filename}",
            f"- **Duracion:** {format_duration(transcription.duration_seconds)}",
            f"- **Modelo:** {transcription.metadata.model} ({transcription.metadata.device})",
        ]
        if transcription.subject:
            meta.append(f"- **Asignatura:** {transcription.subject}")
        if transcription.is_multilingual:
            meta.append(f"- **Idiomas:** {format_language_shares(transcription)}")
        elif transcription.detected_language:
            meta.append(f"- **Idioma detectado:** {transcription.detected_language}")
        diarization = transcription.diarization
        if diarization.applied:
            meta.append(
                f"- **Hablantes:** {diarization.speaker_count}"
                + (
                    f" (voz principal {diarization.dominant_speaker}, "
                    f"{diarization.dominant_speaker_share:.0%} del tiempo)"
                    if diarization.dominant_speaker and diarization.dominant_speaker_share
                    else ""
                )
            )
        meta.append(
            "- **Vista:** solo profesor"
            if resolved is TranscriptView.PROFESSOR
            else "- **Vista:** completa"
        )
        lines.extend([*meta, ""])

        show_speakers = resolved is TranscriptView.FULL and diarization.applied
        show_languages = transcription.is_multilingual
        current_language: str | None = None
        for segment in transcription.segments_for(resolved):
            heading = f"## {format_hhmmss(segment.start)}"
            label = speaker_label(segment) if show_speakers else None
            if label:
                heading += f" · {label}"
            language = segment.detected_language
            if show_languages and language and language != current_language:
                # Solo donde cambia el idioma: marca el tramo sin ensuciar cada seccion.
                heading += f" · [{language.upper()}]"
                current_language = language
            lines.extend([heading, "", segment.text.strip(), ""])

        return "\n".join(lines)


class JsonExporter(TranscriptionExporter):
    """JSON completo: el documento canonico, con todos los segmentos etiquetados."""

    format = ExportFormat.JSON
    media_type = "application/json"

    def render(
        self, transcription: Transcription, view: TranscriptView = TranscriptView.PRIMARY
    ) -> str:
        resolved = self.resolve_view(transcription, view)
        if resolved is TranscriptView.PROFESSOR:
            filtered = transcription.model_copy(
                update={"segments": transcription.segments_for(resolved)}
            )
            return filtered.model_dump_json(indent=2)
        return transcription.model_dump_json(indent=2)

    def filename_for(
        self, transcription: Transcription, view: TranscriptView = TranscriptView.PRIMARY
    ) -> str:
        return super().filename_for(transcription, view)


class SrtExporter(TranscriptionExporter):
    """Subtitulos SubRip."""

    format = ExportFormat.SRT
    media_type = "application/x-subrip"

    def render(
        self, transcription: Transcription, view: TranscriptView = TranscriptView.PRIMARY
    ) -> str:
        resolved = self.resolve_view(transcription, view)
        show_speakers = resolved is TranscriptView.FULL and transcription.diarization.applied
        blocks = []
        for number, segment in enumerate(transcription.segments_for(resolved), start=1):
            label = speaker_label(segment) if show_speakers else None
            text = f"[{label}] {segment.text.strip()}" if label else segment.text.strip()
            blocks.append(
                f"{number}\n"
                f"{format_srt_timestamp(segment.start)} --> {format_srt_timestamp(segment.end)}\n"
                f"{text}\n"
            )
        return "\n".join(blocks)


class VttExporter(TranscriptionExporter):
    """Subtitulos WebVTT."""

    format = ExportFormat.VTT
    media_type = "text/vtt; charset=utf-8"

    def render(
        self, transcription: Transcription, view: TranscriptView = TranscriptView.PRIMARY
    ) -> str:
        resolved = self.resolve_view(transcription, view)
        show_speakers = resolved is TranscriptView.FULL and transcription.diarization.applied
        blocks = ["WEBVTT", ""]
        for segment in transcription.segments_for(resolved):
            label = speaker_label(segment) if show_speakers else None
            text = f"<v {label}>{segment.text.strip()}" if label else segment.text.strip()
            blocks.append(
                f"{format_vtt_timestamp(segment.start)} --> {format_vtt_timestamp(segment.end)}\n"
                f"{text}\n"
            )
        return "\n".join(blocks)
