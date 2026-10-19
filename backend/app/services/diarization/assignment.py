"""Asociacion de los segmentos de Whisper con los hablantes de la diarizacion.

Se diariza el audio completo y despues se cruzan marcas de tiempo: cada
segmento recibe el hablante con mayor solape temporal. Nunca se corta el
audio ni se descarta texto; solo se etiqueta.
"""

from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict

from app.models.diarization import DiarizationResult, DominantSpeakerAnalysis, SpeechTurn
from app.models.transcription import SpeakerRole, TranscriptionSegment


class SpeakerAssigner:
    """Etiqueta segmentos con `speaker` y `speaker_role`."""

    def __init__(self, *, tolerance_seconds: float) -> None:
        self._tolerance = max(0.0, tolerance_seconds)

    def assign(
        self,
        segments: list[TranscriptionSegment],
        result: DiarizationResult,
        analysis: DominantSpeakerAnalysis,
    ) -> list[TranscriptionSegment]:
        """Devuelve copias de los segmentos con hablante y papel asignados."""
        turns = sorted(result.turns_for_assignment, key=lambda t: (t.start, t.end))
        if not turns:
            return [
                seg.model_copy(update={"speaker": None, "speaker_role": None}) for seg in segments
            ]

        starts = [turn.start for turn in turns]
        max_duration = max(turn.duration for turn in turns)
        professor = analysis.dominant_speaker if analysis.dominant_speaker_confident else None

        labelled: list[TranscriptionSegment] = []
        for segment in segments:
            speaker = self._best_speaker(segment, turns, starts, max_duration)
            role: SpeakerRole | None = None
            if speaker is not None:
                role = SpeakerRole.PROFESSOR if speaker == professor else SpeakerRole.OTHER
            labelled.append(segment.model_copy(update={"speaker": speaker, "speaker_role": role}))
        return labelled

    # -- Internos -----------------------------------------------------------

    def _best_speaker(
        self,
        segment: TranscriptionSegment,
        turns: list[SpeechTurn],
        starts: list[float],
        max_duration: float,
    ) -> str | None:
        """Hablante con mas solape; si no hay solape, el turno mas cercano."""
        overlap: dict[str, float] = defaultdict(float)
        # Solo pueden solapar los turnos que empiezan antes del final del
        # segmento y no antes de (inicio - duracion maxima de un turno).
        first = bisect_left(starts, segment.start - max_duration)
        for turn in turns[first:]:
            if turn.start >= segment.end:
                break
            shared = turn.overlap_with(segment.start, segment.end)
            if shared > 0.0:
                overlap[turn.speaker] += shared

        if overlap:
            return max(overlap.items(), key=lambda item: (item[1], item[0]))[0]

        nearest, gap = self._nearest(segment, turns, starts)
        if nearest is not None and gap <= self._tolerance:
            return nearest.speaker
        return None

    @staticmethod
    def _nearest(
        segment: TranscriptionSegment, turns: list[SpeechTurn], starts: list[float]
    ) -> tuple[SpeechTurn | None, float]:
        position = bisect_left(starts, segment.start)
        candidates = [turns[i] for i in (position - 1, position) if 0 <= i < len(turns)]
        best: SpeechTurn | None = None
        best_gap = float("inf")
        for turn in candidates:
            gap = max(turn.start - segment.end, segment.start - turn.end, 0.0)
            if gap < best_gap:
                best, best_gap = turn, gap
        return best, best_gap
