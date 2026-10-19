"""Tests del alta de grabaciones: de subida a clase con ficha, sin dejar restos."""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.exceptions import (
    AudioProcessingError,
    FileTooLargeError,
    SubjectNotFoundError,
    UnsupportedMediaTypeError,
)
from app.models.media import MediaInfo
from app.models.transcription import RecordedAtSource
from app.services.audio.service import AudioService
from app.services.library.intake import RecordingIntakeService
from app.services.library.repository import FileSystemTranscriptionRepository
from app.services.storage.cleanup import CleanupService
from app.services.storage.paths import StoragePaths
from app.services.subjects.repository import SubjectRepository
from tests.conftest import AUDIO_DURATION


class _Intake:
    def __init__(self, settings: Settings, *, tags: dict[str, str] | None = None) -> None:
        settings.ensure_directories()
        self.paths = StoragePaths(settings)
        self.repository = FileSystemTranscriptionRepository(settings, paths=self.paths)
        self.audio = AudioService(settings, paths=self.paths)
        self.fail: Exception | None = None
        tags = tags or {}

        def _inspect(path: Path) -> MediaInfo:
            if self.fail is not None:
                raise self.fail
            return MediaInfo(
                path=path,
                duration_seconds=AUDIO_DURATION,
                has_audio_stream=True,
                size_bytes=path.stat().st_size,
                tags=dict(tags),
            )

        self.audio.inspect = _inspect  # type: ignore[method-assign]
        self.service = RecordingIntakeService(
            audio=self.audio,
            repository=self.repository,
            subjects=SubjectRepository(settings),
            cleanup=CleanupService(settings, paths=self.paths),
        )

    def nothing_stored(self) -> bool:
        return not any(self.paths.audio_root.iterdir()) and not any(
            self.paths.transcripts_root.iterdir()
        )


@pytest.fixture
def intake(settings: Settings) -> _Intake:
    return _Intake(settings)


def test_store_writes_the_recording_and_its_card(intake: _Intake) -> None:
    recording = intake.service.store(
        io.BytesIO(b"audio-de-clase"),
        "Clase 01.m4a",
        title="  Clase 1  ",
        subject="test_subject",
        lecture=" Tema 1 ",
        professor_only=False,
    )

    job = intake.paths.for_job(recording.id)
    assert (job.audio_dir / "original.m4a").read_bytes() == b"audio-de-clase"
    card = json.loads(job.recording_file.read_text(encoding="utf-8"))
    assert card["id"] == recording.id
    assert card["title"] == "Clase 1"
    assert card["original_filename"] == "Clase 01.m4a"
    assert card["subject"] == "test_subject"
    assert card["lecture"] == "Tema 1"
    assert card["inbox"] is False
    assert card["professor_only"] is False
    assert card["origin"]["operation"] == "upload"
    assert card["audio"]["filename"] == "original.m4a"
    assert card["audio"]["media_type"] == "audio/mp4"
    assert card["audio"]["duration_seconds"] == AUDIO_DURATION
    assert card["audio"]["size_bytes"] == len(b"audio-de-clase")
    assert recording.recorded_at_source is RecordedAtSource.UPLOAD
    assert recording.recorded_at == recording.created_at
    assert not job.temp_dir.exists() or not any(job.temp_dir.iterdir())
    assert [s.id for s in intake.repository.list()] == [recording.id]


def test_title_defaults_to_the_filename(intake: _Intake) -> None:
    recording = intake.service.store(io.BytesIO(b"x"), "Segunda clase de SCOM.mp3")

    assert recording.title == "Segunda clase de SCOM"
    assert recording.subject is None


def test_class_date_comes_from_the_audio_metadata(settings: Settings) -> None:
    intake = _Intake(settings, tags={"creation_time": "2026-09-01T08:15:00.000000Z"})

    recording = intake.service.store(
        io.BytesIO(b"x"),
        "clase.mp3",
        file_modified_at=datetime(2026, 9, 5, 12, 0, tzinfo=UTC),
    )

    assert recording.recorded_at == datetime(2026, 9, 1, 8, 15, tzinfo=UTC)
    assert recording.recorded_at_source is RecordedAtSource.AUDIO_METADATA


def test_class_date_falls_back_to_the_file_modification_time(intake: _Intake) -> None:
    modified = datetime(2026, 9, 5, 12, 0, tzinfo=UTC)

    recording = intake.service.store(io.BytesIO(b"x"), "clase.mp3", file_modified_at=modified)

    assert recording.recorded_at == modified
    assert recording.recorded_at_source is RecordedAtSource.FILE_MODIFIED


def test_inbox_recordings_are_never_classified(intake: _Intake) -> None:
    recording = intake.service.store(io.BytesIO(b"x"), "clase.mp3", subject="no_existe", inbox=True)

    assert recording.inbox is True
    assert recording.subject is None
    assert intake.repository.list() == []
    assert [s.id for s in intake.repository.list(inbox=True)] == [recording.id]


def test_unknown_subject_is_rejected_before_writing(intake: _Intake) -> None:
    with pytest.raises(SubjectNotFoundError):
        intake.service.store(io.BytesIO(b"x"), "clase.mp3", subject="no_existe")

    assert intake.nothing_stored()


def test_unsupported_extension_is_rejected_before_writing(intake: _Intake) -> None:
    with pytest.raises(UnsupportedMediaTypeError):
        intake.service.store(io.BytesIO(b"x"), "apuntes.pdf")

    assert intake.nothing_stored()


def test_oversized_upload_is_discarded(intake: _Intake) -> None:
    with pytest.raises(FileTooLargeError):
        intake.service.store(io.BytesIO(b"0" * (2 * 1024 * 1024)), "clase.mp3")

    assert intake.nothing_stored()


def test_a_file_without_audio_is_discarded(intake: _Intake) -> None:
    intake.fail = AudioProcessingError("El archivo no contiene ninguna pista de audio.")

    with pytest.raises(AudioProcessingError):
        intake.service.store(io.BytesIO(b"x"), "clase.mp3")

    assert intake.nothing_stored()
