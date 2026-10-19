"""Tests de la deteccion del hablante dominante."""

from __future__ import annotations

import pytest

from app.models.diarization import DiarizationResult, SpeechTurn
from app.services.diarization.dominant import DominantSpeakerDetector


def _result(*turns: tuple[float, float, str]) -> DiarizationResult:
    return DiarizationResult(
        turns=[SpeechTurn(start=s, end=e, speaker=sp) for s, e, sp in turns],
        engine="fake",
        model="fake",
    )


@pytest.fixture
def detector() -> DominantSpeakerDetector:
    return DominantSpeakerDetector(min_share=0.5, min_margin=0.2)


# -- Agregacion --------------------------------------------------------------


def test_aggregates_speaking_time_not_number_of_turns(detector: DominantSpeakerDetector) -> None:
    """Muchas intervenciones cortas no ganan a una larga: cuenta el tiempo."""
    result = _result(
        (0, 600, "SPEAKER_00"),  # una intervencion de 10 min
        *[(700 + i * 10, 700 + i * 10 + 2, "SPEAKER_01") for i in range(20)],  # 20 x 2 s
    )

    analysis = detector.analyse(result)

    assert analysis.dominant_speaker == "SPEAKER_00"
    by_speaker = {s.speaker: s for s in analysis.speakers}
    assert by_speaker["SPEAKER_00"].speaking_seconds == 600.0
    assert by_speaker["SPEAKER_00"].turns == 1
    assert by_speaker["SPEAKER_01"].speaking_seconds == 40.0
    assert by_speaker["SPEAKER_01"].turns == 20


def test_speakers_are_sorted_by_speaking_time(detector: DominantSpeakerDetector) -> None:
    result = _result(
        (0, 100, "SPEAKER_02"),
        (100, 4180, "SPEAKER_00"),
        (4180, 4360, "SPEAKER_01"),
        (4360, 4402, "SPEAKER_03"),
    )

    analysis = detector.analyse(result)

    assert [s.speaker for s in analysis.speakers] == [
        "SPEAKER_00",
        "SPEAKER_01",
        "SPEAKER_02",
        "SPEAKER_03",
    ]
    assert analysis.speaker_count == 4


# -- Participacion y margen ---------------------------------------------------


def test_share_is_dominant_duration_over_total_speech(detector: DominantSpeakerDetector) -> None:
    result = _result((0, 820, "SPEAKER_00"), (820, 1000, "SPEAKER_01"))

    analysis = detector.analyse(result)

    assert analysis.total_speech_seconds == 1000.0
    assert analysis.dominant_speaker_share == pytest.approx(0.82)
    assert analysis.dominant_speaker_margin == pytest.approx(0.64)  # 0.82 - 0.18


def test_confident_when_share_and_margin_exceed_thresholds(
    detector: DominantSpeakerDetector,
) -> None:
    result = _result(
        (0, 4080, "SPEAKER_00"),  # 68 min
        (4080, 4260, "SPEAKER_01"),  # 3 min
        (4260, 4360, "SPEAKER_02"),  # 1 min 40 s
        (4360, 4402, "SPEAKER_03"),  # 42 s
    )

    analysis = detector.analyse(result)

    assert analysis.dominant_speaker == "SPEAKER_00"
    assert analysis.dominant_speaker_confident is True
    assert analysis.reason is None


def test_not_confident_when_two_speakers_are_balanced(detector: DominantSpeakerDetector) -> None:
    """Dos profesores o una clase muy participativa: no se filtra nada."""
    result = _result((0, 520, "SPEAKER_00"), (520, 1000, "SPEAKER_01"))

    analysis = detector.analyse(result)

    assert analysis.dominant_speaker == "SPEAKER_00"  # sigue habiendo un maximo
    assert analysis.dominant_speaker_share == pytest.approx(0.52)
    assert analysis.dominant_speaker_confident is False
    assert analysis.reason is not None
    assert "conserva la transcripcion completa" in analysis.reason


def test_not_confident_when_share_is_below_minimum() -> None:
    detector = DominantSpeakerDetector(min_share=0.6, min_margin=0.1)
    result = _result((0, 500, "SPEAKER_00"), (500, 800, "SPEAKER_01"), (800, 1000, "SPEAKER_02"))

    analysis = detector.analyse(result)

    assert analysis.dominant_speaker_share == pytest.approx(0.5)
    assert analysis.dominant_speaker_margin == pytest.approx(0.2)
    assert analysis.dominant_speaker_confident is False  # margen ok, share no


def test_thresholds_come_from_configuration() -> None:
    result = _result((0, 550, "SPEAKER_00"), (550, 1000, "SPEAKER_01"))

    strict = DominantSpeakerDetector(min_share=0.5, min_margin=0.2).analyse(result)
    lenient = DominantSpeakerDetector(min_share=0.5, min_margin=0.05).analyse(result)

    assert strict.dominant_speaker_confident is False
    assert lenient.dominant_speaker_confident is True
    assert lenient.min_margin == 0.05


# -- Casos limite ------------------------------------------------------------


def test_single_speaker_is_confident(detector: DominantSpeakerDetector) -> None:
    analysis = detector.analyse(_result((0, 3600, "SPEAKER_00")))

    assert analysis.speaker_count == 1
    assert analysis.dominant_speaker_share == 1.0
    assert analysis.dominant_speaker_margin == 1.0
    assert analysis.dominant_speaker_confident is True


def test_audio_without_speech(detector: DominantSpeakerDetector) -> None:
    analysis = detector.analyse(DiarizationResult(engine="fake", model="fake"))

    assert analysis.speaker_count == 0
    assert analysis.total_speech_seconds == 0.0
    assert analysis.dominant_speaker is None
    assert analysis.dominant_speaker_share is None
    assert analysis.dominant_speaker_confident is False
    assert "No se detecto habla" in (analysis.reason or "")


def test_ties_are_broken_deterministically(detector: DominantSpeakerDetector) -> None:
    result = _result((0, 100, "SPEAKER_01"), (100, 200, "SPEAKER_00"))

    analysis = detector.analyse(result)

    assert analysis.dominant_speaker == "SPEAKER_00"
    assert analysis.dominant_speaker_confident is False
