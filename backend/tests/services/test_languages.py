"""Tests de los idiomas de una transcripcion (logica pura y modelo)."""

from __future__ import annotations

import pytest

from app.models.transcription import (
    Transcription,
    TranscriptionMetadata,
    TranscriptionSegment,
    summarise_languages,
)
from app.services.transcription.languages import (
    LanguageTracker,
    absorb_short_clips,
    clips_to_refine,
    constrain_ranking,
    dominant_language_by_clip,
    normalise_language,
    normalise_languages,
    plan_clips,
)

# -- Normalizacion ------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(None, None), ("", None), ("  ", None), ("auto", None), ("AUTO", None), (" ES ", "es")],
)
def test_normalise_language(raw: str | None, expected: str | None) -> None:
    assert normalise_language(raw) == expected


def test_normalise_languages_drops_unknown_blank_and_duplicates() -> None:
    assert normalise_languages(["es", "EN", "", "es", "klingon", "fr"]) == ["es", "en", "fr"]
    assert normalise_languages(None) == []


# -- Ranking de una ventana ---------------------------------------------------


def test_ranking_is_restricted_to_allowed_languages_and_renormalised() -> None:
    ranking = [("<|cy|>", 0.5), ("<|en|>", 0.3), ("<|es|>", 0.1), ("<|fr|>", 0.1)]

    result = constrain_ranking(ranking, allowed=["es", "en"], previous=None, min_probability=0.6)

    assert [token for token, _ in result] == ["<|en|>", "<|es|>"]
    assert result[0][1] == pytest.approx(0.75)
    assert result[1][1] == pytest.approx(0.25)


def test_ranking_without_any_allowed_language_is_left_untouched() -> None:
    ranking = [("<|cy|>", 0.7), ("<|fr|>", 0.3)]

    result = constrain_ranking(ranking, allowed=["es", "en"], previous=None, min_probability=0.6)

    assert result == ranking


def test_unsure_window_keeps_the_previous_language() -> None:
    # 55 % ingles no basta para abandonar el espanol de la ventana anterior.
    ranking = [("<|en|>", 0.55), ("<|es|>", 0.45)]

    result = constrain_ranking(ranking, allowed=["es", "en"], previous="es", min_probability=0.6)

    assert result[0][0] == "<|es|>"


def test_confident_window_switches_language() -> None:
    ranking = [("<|en|>", 0.9), ("<|es|>", 0.1)]

    result = constrain_ranking(ranking, allowed=["es", "en"], previous="es", min_probability=0.6)

    assert result[0][0] == "<|en|>"


def test_empty_ranking_is_harmless() -> None:
    assert constrain_ranking([], allowed=["es"], previous="es", min_probability=0.6) == []


# -- Proxy del modelo ---------------------------------------------------------


class FakeCt2Model:
    is_multilingual = True

    def __init__(self, rankings: list[list[tuple[str, float]]]) -> None:
        self._rankings = list(rankings)

    def detect_language(self, features: object) -> list[list[tuple[str, float]]]:
        return [self._rankings.pop(0)]

    def encode(self, features: object) -> str:
        return f"encoded:{features}"


def test_tracker_delegates_and_follows_the_current_language() -> None:
    inner = FakeCt2Model(
        [
            [("<|es|>", 0.95), ("<|en|>", 0.05)],
            [("<|nn|>", 0.6), ("<|en|>", 0.35), ("<|es|>", 0.05)],
        ]
    )
    tracker = LanguageTracker(inner)
    tracker.begin(allowed=["es", "en"], min_probability=0.6)

    assert tracker.encode("x") == "encoded:x"
    assert tracker.is_multilingual is True
    assert tracker.current is None

    first = tracker.detect_language("w0")
    assert first[0][0][0] == "<|es|>"
    assert tracker.current == "es"

    # "nn" no esta permitido; entre es/en gana en con 0.875.
    tracker.detect_language("w1")
    assert tracker.current == "en"
    assert [code for code, _ in tracker.detections] == ["es", "en"]

    tracker.begin(allowed=None)
    assert tracker.current is None
    assert tracker.allowed == []
    assert tracker.detections == []


# -- Desglose en el documento -------------------------------------------------


def _segment(index: int, start: float, end: float, language: str | None) -> TranscriptionSegment:
    return TranscriptionSegment(
        index=index, start=start, end=end, text=f"s{index}", detected_language=language
    )


def _document(segments: list[TranscriptionSegment], **extra: object) -> Transcription:
    return Transcription(
        filename="clase.m4a",
        segments=segments,
        metadata=TranscriptionMetadata(model="large-v3", device="cuda", compute_type="float16"),
        **extra,
    )


def test_summarise_languages_orders_by_speech_time() -> None:
    shares = summarise_languages(
        [_segment(0, 0, 10, "es"), _segment(1, 10, 40, "en"), _segment(2, 40, 50, "es")]
    )

    assert [(s.code, s.seconds, s.segments) for s in shares] == [("en", 30, 1), ("es", 20, 2)]
    assert [s.share for s in shares] == [0.6, 0.4]


def test_document_derives_dominant_language_and_breakdown_from_segments() -> None:
    document = _document(
        [_segment(0, 0, 60, "es"), _segment(1, 60, 180, "en")],
        detected_language="es",  # lo que dijo la deteccion inicial
    )

    assert document.detected_language == "en"
    assert document.is_multilingual
    assert document.language_codes == ["en", "es"]


def test_legacy_document_without_segment_languages_is_untouched() -> None:
    document = _document([_segment(0, 0, 60, None)], detected_language="es")

    assert document.detected_language == "es"
    assert document.languages == []
    assert not document.is_multilingual
    assert document.language_codes == ["es"]


def test_breakdown_survives_a_json_round_trip() -> None:
    document = _document([_segment(0, 0, 60, "es"), _segment(1, 60, 90, "en")])

    reloaded = Transcription.model_validate_json(document.model_dump_json())

    assert reloaded.languages == document.languages
    assert reloaded.detected_language == "es"


# -- Ventanas a partir de los tramos de voz -----------------------------------


def test_plan_clips_groups_speech_up_to_the_limit() -> None:
    speech = [(0.0, 4.0), (4.6, 9.0), (9.5, 14.0), (20.0, 26.0)]

    assert plan_clips(speech, max_seconds=15) == [(0.0, 14.0), (20.0, 26.0)]
    assert plan_clips(speech, max_seconds=30) == [(0.0, 26.0)]


def test_plan_clips_without_grouping_keeps_every_stretch() -> None:
    speech = [(4.6, 9.0), (0.0, 4.0), (8.0, 10.0), (3.0, 3.0)]

    # Desordenados, uno solapado y uno vacio.
    assert plan_clips(speech, max_seconds=0) == [(0.0, 4.0), (4.6, 10.0)]


def test_plan_clips_never_exceeds_the_limit_when_grouping() -> None:
    speech = [(float(i), float(i) + 0.8) for i in range(0, 100)]

    clips = plan_clips(speech, max_seconds=20)

    assert all(end - start <= 20 for start, end in clips)
    assert clips[0][0] == 0.0 and clips[-1][1] == 99.8


def test_absorb_short_clips_joins_the_closest_neighbour() -> None:
    clips = [(0.0, 8.0), (8.4, 9.4), (12.0, 20.0), (20.2, 21.0)]

    assert absorb_short_clips(clips, min_seconds=2.0) == [(0.0, 9.4), (12.0, 21.0)]
    assert absorb_short_clips([(0.0, 1.0)], min_seconds=2.0) == [(0.0, 1.0)]


def test_dominant_language_by_clip_uses_segment_midpoints() -> None:
    clips = [(0.0, 30.0), (31.0, 60.0), (61.0, 90.0)]
    segments = [
        (0.0, 20.0, "es"),
        (20.0, 29.0, "en"),
        (29.0, 33.0, "en"),  # punto medio en 31: segunda ventana
        (40.0, 50.0, "es"),
    ]

    assert dominant_language_by_clip(segments, clips) == ["es", "es", None]


def test_clips_to_refine_marks_both_sides_of_a_change() -> None:
    assert clips_to_refine(["es", "es", "en", "en", None, "es"]) == [1, 2, 3, 5]
    assert clips_to_refine(["es", None, "es"]) == []
    assert clips_to_refine([]) == []
