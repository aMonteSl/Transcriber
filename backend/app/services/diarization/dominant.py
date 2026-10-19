"""Deteccion del hablante dominante.

Hipotesis: **el hablante con mayor tiempo acumulado de habla es el profesor**.
No es "quien mas veces interviene" sino quien mas segundos suma. Es una
heuristica, asi que ademas del ganador se calcula su participacion y el margen
sobre el segundo, y solo se declara *confianza* si ambos superan los umbrales
configurados. Sin confianza no se filtra nada: se conserva la clase completa.
"""

from __future__ import annotations

from collections import defaultdict

from app.core.logging import get_logger
from app.models.diarization import (
    DiarizationResult,
    DominantSpeakerAnalysis,
    SpeakerStats,
)

logger = get_logger(__name__)


class DominantSpeakerDetector:
    """Agrega tiempos de habla y decide si hay una voz claramente dominante."""

    def __init__(self, *, min_share: float, min_margin: float) -> None:
        self._min_share = min_share
        self._min_margin = min_margin

    def analyse(self, result: DiarizationResult) -> DominantSpeakerAnalysis:
        """Analiza los turnos (con solapes incluidos: es tiempo de habla real)."""
        seconds: dict[str, float] = defaultdict(float)
        turns: dict[str, int] = defaultdict(int)
        for turn in result.turns:
            seconds[turn.speaker] += turn.duration
            turns[turn.speaker] += 1

        total = sum(seconds.values())
        if total <= 0.0:
            return DominantSpeakerAnalysis(
                min_share=self._min_share,
                min_margin=self._min_margin,
                reason="No se detecto habla en la grabacion.",
            )

        stats = sorted(
            (
                SpeakerStats(
                    speaker=speaker,
                    speaking_seconds=round(duration, 3),
                    share=min(1.0, duration / total),
                    turns=turns[speaker],
                )
                for speaker, duration in seconds.items()
            ),
            key=lambda s: (-s.speaking_seconds, s.speaker),
        )

        dominant = stats[0]
        runner_up_share = stats[1].share if len(stats) > 1 else 0.0
        margin = max(0.0, dominant.share - runner_up_share)
        confident = dominant.share >= self._min_share and margin >= self._min_margin

        reason = None
        if not confident:
            reason = (
                f"No hay una voz claramente dominante: {dominant.speaker} habla el "
                f"{dominant.share:.0%} del tiempo (minimo {self._min_share:.0%}) con un "
                f"margen del {margin:.0%} sobre el siguiente (minimo {self._min_margin:.0%}). "
                "Se conserva la transcripcion completa."
            )

        logger.info(
            "Hablantes: %s | dominante %s (%.0f%%, margen %.0f%%) -> %s",
            ", ".join(f"{s.speaker}={s.speaking_seconds:.0f}s" for s in stats),
            dominant.speaker,
            dominant.share * 100,
            margin * 100,
            "profesor" if confident else "sin confianza",
        )

        return DominantSpeakerAnalysis(
            speakers=stats,
            total_speech_seconds=round(total, 3),
            dominant_speaker=dominant.speaker,
            dominant_speaker_share=round(dominant.share, 4),
            dominant_speaker_margin=round(margin, 4),
            dominant_speaker_confident=confident,
            min_share=self._min_share,
            min_margin=self._min_margin,
            reason=reason,
        )
