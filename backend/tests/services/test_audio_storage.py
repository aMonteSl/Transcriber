"""Tests de `AudioStorage`: que carpeta crea cada operacion y cual no."""

from __future__ import annotations

import io

import pytest

from app.core.config import Settings
from app.services.audio.storage import AudioStorage
from app.services.storage.paths import StoragePaths


@pytest.fixture
def storage(settings: Settings) -> AudioStorage:
    settings.ensure_directories()
    return AudioStorage(settings, paths=StoragePaths(settings))


def test_save_upload_writes_the_recording_and_only_its_audio_dir(
    settings: Settings, storage: AudioStorage
) -> None:
    destination, written = storage.save_upload("rec1", io.BytesIO(b"abc"), ".MP3")

    assert destination == settings.audio_dir / "rec1" / "original.mp3"
    assert destination.read_bytes() == b"abc"
    assert written == 3
    assert not (settings.temp_dir / "rec1").exists()


def test_normalized_audio_path_never_creates_an_audio_dir(
    settings: Settings, storage: AudioStorage
) -> None:
    # El id de un trabajo no es el de su clase: una `data/audio/<job_id>/`
    # vacia acabaria en cuarentena en el siguiente arranque.
    target = storage.normalized_audio_path("job1")

    assert target == settings.temp_dir / "job1" / "normalized.wav"
    assert target.parent.is_dir()
    assert not (settings.audio_dir / "job1").exists()


def test_original_audio_path_finds_the_stored_recording(storage: AudioStorage) -> None:
    assert storage.original_audio_path("rec1") is None

    destination, _ = storage.save_upload("rec1", io.BytesIO(b"abc"), "m4a")

    assert storage.original_audio_path("rec1") == destination
