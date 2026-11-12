"""Tests de la validacion de archivos multimedia."""

from __future__ import annotations

import pytest

from app.core.config import Settings
from app.core.exceptions import FileTooLargeError, UnsupportedMediaTypeError
from app.services.audio.validation import MediaValidator


@pytest.fixture
def validator(settings: Settings) -> MediaValidator:
    return MediaValidator(settings)


@pytest.mark.parametrize(
    "filename", ["clase.mp3", "CLASE.MP4", "clase_01.m4a", "audio.wav", "nota de voz.ogg"]
)
def test_accepts_supported_extensions(validator: MediaValidator, filename: str) -> None:
    assert validator.validate_filename(filename).startswith(".")


@pytest.mark.parametrize("filename", ["notas.pdf", "clase.txt", "video.mkv", "sinextension"])
def test_rejects_unsupported_extensions(validator: MediaValidator, filename: str) -> None:
    with pytest.raises(UnsupportedMediaTypeError):
        validator.validate_filename(filename)


def test_rejects_empty_filename(validator: MediaValidator) -> None:
    with pytest.raises(UnsupportedMediaTypeError):
        validator.validate_filename("")


def test_rejects_empty_file(validator: MediaValidator) -> None:
    with pytest.raises(UnsupportedMediaTypeError):
        validator.validate_size(0)


def test_rejects_file_over_limit(validator: MediaValidator) -> None:
    with pytest.raises(FileTooLargeError):
        validator.validate_size(2 * 1024 * 1024)  # el fixture limita a 1 MB


def test_accepts_file_within_limit(validator: MediaValidator) -> None:
    validator.validate_size(512 * 1024)
