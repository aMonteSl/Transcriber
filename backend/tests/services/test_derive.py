"""Tests de la derivacion de transcripciones (funciones puras)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.models.diarization import DiarizationStatus, DiarizationSummary, SpeakerStats
from app.models.transcription import (
    RecordedAtSource,
    SpeakerRole,
    Transcription,
    TranscriptionMetadata,
    TranscriptionSegment,
)
from app.services.diarization.dominant import DominantSpeakerDetector
from app.services.export.service import ExportService
from app.services.library.derive import (
    DerivedContext,
    ProductIdentity,
    concatenate_transcriptions,
    copy_for_enhanced,
    cut_out_ranges,
    slice_transcription,
    split_transcription,
)

NOW = datetime(2026, 9, 15, 12, 0, tzinfo=UTC)
RECORDED = datetime(2026, 9, 1, 8, 0, tzinfo=UTC)
PROF, OTHER = SpeakerRole.PROFESSOR, SpeakerRole.OTHER


def _segment(
    index: int,
    start: float,
    end: float,
    speaker: str | None,
    role: SpeakerRole | None,
    language: str | None = "es",
):
    return TranscriptionSegment(
        index=index,
        start=start,
        end=end,
        text=f"segmento {index}",
        speaker=speaker,
        speaker_role=role,
        detected_language=language,
    )


def lecture(
    transcription_id: str = "src1",
    *,
    confident: bool = True,
    diarized: bool = True,
    language: str = "es",
) -> Transcription:
    """Clase de 100 s: el profesor (S0) domina; S1 pregunta entre 40 y 50 s."""
    role = PROF if confident else OTHER
    segments = [
        _segment(0, 0.0, 10.0, "S0", role, language),
        _segment(1, 10.0, 20.0, "S0", role, language),
        _segment(2, 20.0, 30.0, "S0", role, language),
        _segment(3, 30.0, 42.0, "S0", role, language),  # cruza el corte en 40
        _segment(4, 42.0, 50.0, "S1", OTHER, language),
        _segment(5, 50.0, 70.0, "S0", role, language),
        _segment(6, 70.0, 90.0, "S0", role, language),
        _segment(7, 90.0, 101.5, "S0", role, language),  # excede la duracion (100 s)
    ]
    if not diarized:
        segments = [s.model_copy(update={"speaker": None, "speaker_role": None}) for s in segments]
    diarization = (
        DiarizationSummary(
            status=DiarizationStatus.APPLIED,
            enabled=True,
            professor_only_requested=True,
            engine="pyannote",
            model="community-1",
            device="cuda",
            speaker_count=2,
            total_speech_seconds=101.5,
            speakers=[
                SpeakerStats(speaker="S0", speaking_seconds=93.5, share=0.92, turns=7),
                SpeakerStats(speaker="S1", speaking_seconds=8.0, share=0.08, turns=1),
            ],
            dominant_speaker="S0",
            dominant_speaker_share=0.92,
            dominant_speaker_margin=0.84,
            dominant_speaker_confident=confident,
            processing_seconds=12.0,
            detail="ok",
        )
        if diarized
        else DiarizationSummary(status=DiarizationStatus.UNAVAILABLE, detail="sin pyannote")
    )
    return Transcription(
        id=transcription_id,
        version_id="v-src",
        title="Clase completa",
        filename="clase.m4a",
        original_filename="clase.m4a",
        duration_seconds=100.0,
        created_at=NOW - timedelta(days=3),
        completed_at=NOW - timedelta(days=3),
        recorded_at=RECORDED,
        recorded_at_source=RecordedAtSource.AUDIO_METADATA,
        detected_language=language,
        language_probability=0.97,
        subject="redes",
        lecture="Tema 2",
        segments=segments,
        metadata=TranscriptionMetadata(
            model="large-v3", device="cuda", compute_type="float16", processing_seconds=300.0
        ),
        diarization=diarization,
    )


@pytest.fixture
def context() -> DerivedContext:
    return DerivedContext(now=NOW, detector=DominantSpeakerDetector(min_share=0.5, min_margin=0.2))


def identity(product_id: str = "prod1", title: str = "Parte") -> ProductIdentity:
    return ProductIdentity(
        product_id=product_id,
        title=title,
        original_filename=f"{title}.m4a",
        subject="redes",
        lecture="Tema 2",
        job_id="job1",
    )


# -- slice / split -------------------------------------------------------------------


def test_slice_uses_the_midpoint_rule_and_rebases_times(context: DerivedContext) -> None:
    part = slice_transcription(
        lecture(), start=40.0, end=100.0, duration=60.0, identity=identity(), context=context
    )

    # El segmento 3 (30-42) tiene el punto medio en 36: se queda en la primera parte.
    assert [s.text for s in part.segments] == [f"segmento {i}" for i in (4, 5, 6, 7)]
    assert [s.index for s in part.segments] == [0, 1, 2, 3]
    assert part.segments[0].start == 2.0 and part.segments[0].end == 10.0
    assert part.segments[-1].end == 61.5  # el ultimo tramo absorbe el segmento que excede
    assert part.duration_seconds == 60.0
    assert part.id == "prod1"
    assert part.version_id is None
    assert part.title == "Parte"
    assert part.original_filename == "Parte.m4a"


def test_slice_crops_a_segment_that_crosses_the_boundary(context: DerivedContext) -> None:
    part = slice_transcription(
        lecture(), start=0.0, end=40.0, duration=40.0, identity=identity(), context=context
    )

    assert [s.text for s in part.segments] == [f"segmento {i}" for i in range(4)]
    assert part.segments[-1].start == 30.0
    assert part.segments[-1].end == 40.0  # recortado al tramo (era 42)


def test_split_parts_cover_every_segment_exactly_once(context: DerivedContext) -> None:
    source = lecture()
    parts = split_transcription(
        source,
        [(0.0, 25.0), (25.0, 60.0), (60.0, 100.0)],
        durations=[25.0, 35.0, 40.0],
        identities=[identity(f"p{i}", f"Parte {i}") for i in range(3)],
        context=context,
    )

    texts = [s.text for part in parts for s in part.segments]
    assert sorted(texts) == sorted(s.text for s in source.segments)
    assert len(texts) == len(source.segments)
    # El segmento 2 (20-30) tiene el punto medio justo en 25: va a la segunda parte.
    assert [len(p.segments) for p in parts] == [2, 3, 3]
    assert [p.recorded_at for p in parts] == [
        RECORDED,
        RECORDED + timedelta(seconds=25),
        RECORDED + timedelta(seconds=60),
    ]
    assert all(p.recorded_at_source is RecordedAtSource.DERIVED for p in parts)
    assert parts[1].metadata.extra["derived"]["part"] == 2
    assert parts[1].metadata.extra["derived"]["parts"] == 3
    assert parts[1].metadata.extra["derived"]["job_id"] == "job1"


def test_split_last_part_reaches_the_real_end(context: DerivedContext) -> None:
    parts = split_transcription(
        lecture(),
        [(0.0, 50.0), (50.0, 99.0)],  # la interfaz redondeo el final
        durations=[50.0, 50.0],
        identities=[identity("a"), identity("b")],
        context=context,
    )

    assert [s.text for s in parts[1].segments][-1] == "segmento 7"


def test_inherited_professor_verdict_and_recomputed_stats(context: DerivedContext) -> None:
    part = slice_transcription(
        lecture(), start=40.0, end=100.0, duration=60.0, identity=identity(), context=context
    )

    diarization = part.diarization
    assert diarization.status is DiarizationStatus.APPLIED
    assert diarization.dominant_speaker == "S0"
    assert diarization.dominant_speaker_confident is True
    assert diarization.speaker_count == 2
    assert diarization.total_speech_seconds == pytest.approx(59.5)
    assert diarization.dominant_speaker_share == pytest.approx(51.5 / 59.5, abs=0.01)
    assert diarization.processing_seconds is None
    assert "heredada" in (diarization.detail or "")
    assert part.has_professor_view is True
    assert part.primary_view.value == "professor"


def test_verdict_is_inherited_even_when_the_slice_is_mostly_questions(
    context: DerivedContext,
) -> None:
    source = lecture()
    source.segments[4] = _segment(4, 42.0, 50.0, "S1", OTHER).model_copy(update={"end": 58.0})
    source.segments[5] = _segment(5, 58.0, 70.0, "S0", PROF).model_copy(update={"end": 60.0})

    part = slice_transcription(
        source, start=40.0, end=60.0, duration=20.0, identity=identity(), context=context
    )

    # S1 domina el tramo (16 s frente a 2 s) pero el profesor sigue siendo S0.
    assert part.diarization.dominant_speaker == "S0"
    assert part.diarization.dominant_speaker_confident is True
    assert part.diarization.dominant_speaker_share == pytest.approx(2 / 18, abs=0.01)
    assert part.has_professor_view is True


def test_slice_without_the_professor_has_no_professor_view(context: DerivedContext) -> None:
    part = slice_transcription(
        lecture(), start=42.0, end=50.0, duration=8.0, identity=identity(), context=context
    )

    assert [s.speaker for s in part.segments] == ["S1"]
    assert part.diarization.dominant_speaker_confident is False
    assert part.has_professor_view is False
    assert "no interviene" in (part.diarization.detail or "")


def test_source_without_confident_speaker_stays_unconfident(context: DerivedContext) -> None:
    part = slice_transcription(
        lecture(confident=False),
        start=0.0,
        end=40.0,
        duration=40.0,
        identity=identity(),
        context=context,
    )

    assert part.diarization.dominant_speaker_confident is False
    assert part.has_professor_view is False


def test_source_without_diarization_keeps_its_status(context: DerivedContext) -> None:
    part = slice_transcription(
        lecture(diarized=False),
        start=0.0,
        end=40.0,
        duration=40.0,
        identity=identity(),
        context=context,
    )

    assert part.diarization.status is DiarizationStatus.UNAVAILABLE
    assert part.diarization.detail == "sin pyannote"
    assert all(s.speaker is None for s in part.segments)


def test_derived_documents_do_not_inherit_identity_or_metrics(context: DerivedContext) -> None:
    source = lecture()
    part = slice_transcription(
        source, start=0.0, end=40.0, duration=40.0, identity=identity(), context=context
    )

    assert part.id != source.id
    assert part.created_at == NOW
    assert part.completed_at == NOW
    assert part.started_at is None
    assert part.audio is None
    assert part.metrics is None
    assert part.metadata.processing_seconds is None
    assert part.metadata.model == "large-v3"
    assert part.metadata.extra["derived"]["source"] == {"id": "src1", "title": "Clase completa"}
    assert part.detected_language == "es"
    assert part.language_probability == 0.97
    assert part.subject == "redes"
    assert part.lecture == "Tema 2"


def test_srt_of_a_part_starts_near_zero(context: DerivedContext) -> None:
    part = slice_transcription(
        lecture(), start=40.0, end=100.0, duration=60.0, identity=identity(), context=context
    )

    content, _, _ = ExportService().render(part, "srt", "full")

    assert "00:00:02,000 --> 00:00:10,000" in content


# -- trim --------------------------------------------------------------------------


def test_cut_out_ranges_drops_removed_segments_and_shifts_the_rest(
    context: DerivedContext,
) -> None:
    trimmed = cut_out_ranges(
        lecture(),
        [(40.0, 50.0)],  # fuera la pregunta
        duration=90.0,
        identity=identity(),
        context=context,
    )

    texts = [s.text for s in trimmed.segments]
    assert "segmento 4" not in texts
    assert texts == [f"segmento {i}" for i in (0, 1, 2, 3, 5, 6, 7)]
    by_text = {s.text: s for s in trimmed.segments}
    assert by_text["segmento 3"].end == 40.0  # recortado al limite del tramo
    assert by_text["segmento 5"].start == 40.0  # desplazado 10 s
    assert by_text["segmento 7"].end == 91.5
    assert trimmed.recorded_at == RECORDED
    assert trimmed.metadata.extra["derived"]["kept"] == [[0.0, 40.0], [50.0, 100.0]]
    assert trimmed.diarization.dominant_speaker == "S0"
    assert trimmed.diarization.dominant_speaker_confident is True


def test_cut_out_the_beginning_shifts_the_class_date(context: DerivedContext) -> None:
    trimmed = cut_out_ranges(
        lecture(), [(0.0, 30.0)], duration=70.0, identity=identity(), context=context
    )

    assert trimmed.recorded_at == RECORDED + timedelta(seconds=30)
    assert trimmed.segments[0].text == "segmento 3"
    assert trimmed.segments[0].start == 0.0


# -- merge --------------------------------------------------------------------------


def test_concat_offsets_by_audio_duration_and_relabels_speakers(
    context: DerivedContext,
) -> None:
    a = lecture("a1")
    b = lecture("b1", language="en")

    merged = concatenate_transcriptions(
        [(a, 100.0), (b, 120.0)],  # la segunda tiene 20 s de audio sin habla al final
        duration=220.0,
        identity=identity("m1", "Union"),
        context=context,
    )

    assert len(merged.segments) == 16
    assert merged.segments[8].start == 100.0  # desplazamiento por duracion, no por ultimo fin
    assert merged.segments[8].speaker == "P1:S0"
    assert merged.segments[0].speaker == "P0:S0"
    assert merged.segments[8].speaker_role is PROF
    assert [s.index for s in merged.segments] == list(range(16))
    # Documentos anteriores al idioma por segmento: cada parte aporta el suyo.
    assert merged.segments[0].detected_language == "es"
    assert merged.segments[8].detected_language == "en"
    assert merged.is_multilingual
    assert [share.code for share in merged.languages] == ["es", "en"]  # empate: la primera
    assert [share.share for share in merged.languages] == [0.5, 0.5]
    assert merged.duration_seconds == 220.0
    assert merged.recorded_at == RECORDED
    assert merged.recorded_at_source is RecordedAtSource.DERIVED
    assert merged.metadata.extra["derived"]["sources"] == [
        {"id": "a1", "title": "Clase completa"},
        {"id": "b1", "title": "Clase completa"},
    ]
    assert merged.metadata.extra["derived"]["offsets"] == [0.0, 100.0]


def test_concat_dominant_language_follows_speech_time(context: DerivedContext) -> None:
    a = lecture("a1")
    b = lecture("b1", language="en")
    # La parte inglesa habla mas: un segmento extra de 30 s.
    extra = b.segments[-1].model_copy(update={"index": 8, "start": 101.5, "end": 131.5})
    b = b.model_copy(update={"segments": [*b.segments, extra], "duration_seconds": 132.0})

    merged = concatenate_transcriptions(
        [(a, 100.0), (b, 132.0)],
        duration=232.0,
        identity=identity("m2", "Union"),
        context=context,
    )

    assert merged.detected_language == "en"
    assert [share.code for share in merged.languages] == ["en", "es"]


def test_slice_of_a_multilingual_class_keeps_only_its_languages(
    context: DerivedContext,
) -> None:
    source = lecture("src9")
    tagged = [
        segment.model_copy(update={"detected_language": "es" if segment.start < 50 else "en"})
        for segment in source.segments
    ]
    source = Transcription.model_validate(
        {**source.model_dump(), "segments": [t.model_dump() for t in tagged]}
    )
    assert source.is_multilingual

    english = slice_transcription(
        source,
        start=60.0,
        end=100.0,
        duration=40.0,
        identity=identity("p9", "Parte en ingles"),
        context=context,
    )

    assert english.detected_language == "en"
    assert not english.is_multilingual
    assert [share.code for share in english.languages] == ["en"]


def test_concat_gives_legacy_segments_their_document_language(
    context: DerivedContext,
) -> None:
    # Documentos anteriores al idioma por segmento: todo estaba en un idioma.
    legacy = lecture("old1", language="en")
    legacy = legacy.model_copy(
        update={
            "segments": [s.model_copy(update={"detected_language": None}) for s in legacy.segments],
            "languages": [],
        }
    )
    assert legacy.detected_language == "en"

    merged = concatenate_transcriptions(
        [(lecture("a1"), 100.0), (legacy, 100.0)],
        duration=200.0,
        identity=identity("m3", "Union"),
        context=context,
    )

    assert {s.detected_language for s in merged.segments[8:]} == {"en"}
    assert [share.code for share in merged.languages] == ["es", "en"]


def test_concat_is_confident_only_when_every_part_is(context: DerivedContext) -> None:
    both = concatenate_transcriptions(
        [(lecture("a1"), 100.0), (lecture("b1"), 100.0)],
        duration=200.0,
        identity=identity("m1"),
        context=context,
    )
    assert both.diarization.status is DiarizationStatus.APPLIED
    assert both.diarization.dominant_speaker_confident is True
    assert both.diarization.dominant_speaker in {"P0:S0", "P1:S0"}
    assert both.diarization.speaker_count == 4
    assert both.diarization.dominant_speaker_share == pytest.approx(187 / 203, abs=0.01)
    assert both.has_professor_view is True
    assert len(both.professor_segments) == 14

    mixed = concatenate_transcriptions(
        [(lecture("a1"), 100.0), (lecture("b1", confident=False), 100.0)],
        duration=200.0,
        identity=identity("m2"),
        context=context,
    )
    assert mixed.diarization.dominant_speaker_confident is False
    assert mixed.has_professor_view is False


def test_concat_without_diarization_in_a_part_disables_it(context: DerivedContext) -> None:
    merged = concatenate_transcriptions(
        [(lecture("a1"), 100.0), (lecture("b1", diarized=False), 100.0)],
        duration=200.0,
        identity=identity("m1"),
        context=context,
    )

    assert merged.diarization.status is DiarizationStatus.DISABLED
    assert merged.segments[0].speaker == "P0:S0"
    assert merged.segments[8].speaker is None


# -- enhance ------------------------------------------------------------------------


def test_copy_for_enhanced_keeps_segments_and_diarization(context: DerivedContext) -> None:
    source = lecture()

    copied = copy_for_enhanced(
        source,
        duration=100.2,
        identity=identity("e1", "Mejorada"),
        context=context,
        detail="loudnorm",
    )

    assert [(s.start, s.end, s.speaker) for s in copied.segments] == [
        (s.start, s.end, s.speaker) for s in source.segments
    ]
    assert copied.diarization.dominant_speaker == "S0"
    assert copied.diarization.dominant_speaker_confident is True
    assert copied.diarization.processing_seconds is None
    assert copied.duration_seconds == 100.2
    assert copied.recorded_at == RECORDED
    assert copied.metadata.extra["derived"] == {
        "operation": "enhance",
        "source": {"id": "src1", "title": "Clase completa"},
        "detail": "loudnorm",
        "job_id": "job1",
    }
