"""Tests de los exportadores de transcripciones."""

from __future__ import annotations

import json

import pytest

from app.core.exceptions import ExportFormatError
from app.models.transcription import (
    Transcription,
    TranscriptionMetadata,
    TranscriptionSegment,
)
from app.services.export.service import ExportService


@pytest.fixture
def transcription() -> Transcription:
    return Transcription(
        filename="clase_01.m4a",
        duration_seconds=5423.0,
        detected_language="es",
        subject="machine_learning",
        segments=[
            TranscriptionSegment(
                index=0, start=751.0, end=760.0, text="El problema es overfitting."
            ),
            TranscriptionSegment(index=1, start=768.0, end=775.0, text="Usamos regularization."),
        ],
        metadata=TranscriptionMetadata(model="large-v3", device="cuda", compute_type="float16"),
    )


@pytest.fixture
def service() -> ExportService:
    return ExportService()


def test_txt_export_contains_plain_text(
    service: ExportService, transcription: Transcription
) -> None:
    content, media_type, filename = service.render(transcription, "txt")

    assert "El problema es overfitting." in content
    assert "00:12:31" not in content
    assert media_type.startswith("text/plain")
    assert filename == "clase_01_completa.txt"


def test_markdown_export_has_timestamp_sections(
    service: ExportService, transcription: Transcription
) -> None:
    content, _, filename = service.render(transcription, "md")

    assert content.startswith("# clase_01")
    assert "## 00:12:31" in content
    assert "## 00:12:48" in content
    assert filename == "clase_01_completa.md"


def test_json_export_is_valid_json(service: ExportService, transcription: Transcription) -> None:
    content, media_type, _ = service.render(transcription, "json")
    payload = json.loads(content)

    assert media_type == "application/json"
    assert payload["filename"] == "clase_01.m4a"
    assert payload["metadata"]["model"] == "large-v3"
    assert len(payload["segments"]) == 2


def test_srt_export_uses_subrip_timestamps(
    service: ExportService, transcription: Transcription
) -> None:
    content, _, _ = service.render(transcription, "srt")

    assert content.startswith("1\n")
    assert "00:12:31,000 --> 00:12:40,000" in content


def test_unknown_format_raises(service: ExportService, transcription: Transcription) -> None:
    with pytest.raises(ExportFormatError):
        service.render(transcription, "docx")


def test_markdown_marks_language_changes_in_a_multilingual_class(
    service: ExportService,
) -> None:
    document = Transcription(
        filename="mixta.m4a",
        segments=[
            TranscriptionSegment(index=0, start=0, end=40, text="Hola.", detected_language="es"),
            TranscriptionSegment(
                index=1, start=40, end=60, text="Seguimos.", detected_language="es"
            ),
            TranscriptionSegment(
                index=2, start=60, end=90, text="Now English.", detected_language="en"
            ),
            TranscriptionSegment(
                index=3, start=90, end=100, text="Vuelta.", detected_language="es"
            ),
        ],
        metadata=TranscriptionMetadata(model="large-v3", device="cuda", compute_type="float16"),
    )

    content, _, _ = service.render(document, "md")

    assert "- **Idiomas:** es 70 %, en 30 %" in content
    assert "## 00:00:00 · [ES]" in content
    assert "## 00:00:40\n" in content  # mismo idioma: sin marca
    assert "## 00:01:00 · [EN]" in content
    assert "## 00:01:30 · [ES]" in content


def test_markdown_of_a_single_language_class_has_no_language_marks(
    service: ExportService, transcription: Transcription
) -> None:
    content, _, _ = service.render(transcription, "md")

    assert "- **Idioma detectado:** es" in content
    assert "[ES]" not in content
