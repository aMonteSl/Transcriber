"""Tests de la asignacion de segmentos de Whisper a hablantes."""

from __future__ import annotations

import pytest

from app.models.diarization import DiarizationResult, DominantSpeakerAnalysis, SpeechTurn
from app.models.transcription import SpeakerRole, TranscriptionSegment
from app.services.diarization.assignment import SpeakerAssigner


def _segments(*spans: tuple[float, float]) -> list[TranscriptionSegment]:
    return [
        TranscriptionSegment(index=i, start=s, end=e, text=f"segmento {i}")
        for i, (s, e) in enumerate(spans)
    ]


def _result(
    *turns: tuple[float, float, str], exclusive: list[tuple[float, float, str]] | None = None
) -> DiarizationResult:
    return DiarizationResult(
        turns=[SpeechTurn(start=s, end=e, speaker=sp) for s, e, sp in turns],
        exclusive_turns=(
            [SpeechTurn(start=s, end=e, speaker=sp) for s, e, sp in exclusive]
            if exclusive is not None
            else None
        ),
        engine="fake",
        model="fake",
    )


def _analysis(dominant: str | None, confident: bool) -> DominantSpeakerAnalysis:
    return DominantSpeakerAnalysis(
        dominant_speaker=dominant,
        dominant_speaker_confident=confident,
        min_share=0.5,
        min_margin=0.2,
    )


@pytest.fixture
def assigner() -> SpeakerAssigner:
    return SpeakerAssigner(tolerance_seconds=0.5)


def test_segment_gets_the_speaker_with_most_overlap(assigner: SpeakerAssigner) -> None:
    result = _result((0, 10, "SPEAKER_00"), (10, 20, "SPEAKER_01"))

    labelled = assigner.assign(
        _segments((2, 6), (8, 18), (12, 19)), result, _analysis("SPEAKER_00", True)
    )

    assert [s.speaker for s in labelled] == ["SPEAKER_00", "SPEAKER_01", "SPEAKER_01"]


def test_roles_follow_the_confident_dominant_speaker(assigner: SpeakerAssigner) -> None:
    result = _result((724, 733, "SPEAKER_00"), (734, 737, "SPEAKER_02"))

    labelled = assigner.assign(
        _segments((724.2, 732.8), (734.1, 736.4)), result, _analysis("SPEAKER_00", True)
    )

    assert labelled[0].speaker == "SPEAKER_00"
    assert labelled[0].speaker_role is SpeakerRole.PROFESSOR
    assert labelled[1].speaker == "SPEAKER_02"
    assert labelled[1].speaker_role is SpeakerRole.OTHER


def test_without_confidence_nobody_is_labelled_professor(assigner: SpeakerAssigner) -> None:
    """Sin una voz claramente dominante se etiqueta el hablante pero no el papel."""
    result = _result((0, 10, "SPEAKER_00"), (10, 20, "SPEAKER_01"))

    labelled = assigner.assign(_segments((1, 5), (11, 15)), result, _analysis("SPEAKER_00", False))

    assert [s.speaker for s in labelled] == ["SPEAKER_00", "SPEAKER_01"]
    assert all(s.speaker_role is SpeakerRole.OTHER for s in labelled)


def test_segment_without_overlap_uses_nearest_turn_within_tolerance(
    assigner: SpeakerAssigner,
) -> None:
    result = _result((0, 10, "SPEAKER_00"), (30, 40, "SPEAKER_01"))

    labelled = assigner.assign(
        _segments((10.2, 10.9), (20, 22)), result, _analysis("SPEAKER_00", True)
    )

    assert labelled[0].speaker == "SPEAKER_00"  # a 0.2 s del turno
    assert labelled[1].speaker is None  # en mitad del silencio
    assert labelled[1].speaker_role is None


def test_prefers_exclusive_turns_when_available(assigner: SpeakerAssigner) -> None:
    """Con solapes, la version exclusiva de pyannote decide quien "posee" el instante."""
    result = _result(
        (0, 10, "SPEAKER_00"),
        (5, 10, "SPEAKER_01"),  # se solapa con el profesor
        exclusive=[(0, 7, "SPEAKER_00"), (7, 10, "SPEAKER_01")],
    )

    labelled = assigner.assign(_segments((6, 9.5)), result, _analysis("SPEAKER_00", True))

    assert labelled[0].speaker == "SPEAKER_01"


def test_all_segments_are_kept(assigner: SpeakerAssigner) -> None:
    """Etiquetar nunca elimina texto: el documento completo se conserva."""
    result = _result((0, 10, "SPEAKER_00"), (10, 20, "SPEAKER_01"))
    segments = _segments((0, 4), (4, 8), (10, 14), (14, 18), (40, 44))

    labelled = assigner.assign(segments, result, _analysis("SPEAKER_00", True))

    assert len(labelled) == len(segments)
    assert [s.text for s in labelled] == [s.text for s in segments]


def test_no_turns_means_no_speakers(assigner: SpeakerAssigner) -> None:
    labelled = assigner.assign(
        _segments((0, 4)), DiarizationResult(engine="f", model="f"), _analysis(None, False)
    )

    assert labelled[0].speaker is None
    assert labelled[0].speaker_role is None
