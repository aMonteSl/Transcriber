"""Tests de la configuracion centralizada."""

from __future__ import annotations

from pathlib import Path

from app.core.config import AppEnv, ComputeType, Settings, TranscriptionDevice


def _settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **overrides)  # type: ignore[arg-type]


def test_defaults_are_sane() -> None:
    settings = _settings()

    assert settings.app_name == "class-transcriber"
    assert settings.app_env is AppEnv.DEVELOPMENT
    assert settings.api_v1_prefix == "/api/v1"
    assert ".mp4" in settings.allowed_extensions
    assert ".ogg" in settings.allowed_extensions
    # Nunca CORS abierto por defecto.
    assert "*" not in settings.cors_origins


def test_list_fields_accept_csv_from_env() -> None:
    settings = _settings(
        cors_origins="http://localhost:5173, http://localhost:4173",
        allowed_extensions="mp3, .WAV",
    )

    assert settings.cors_origins == ["http://localhost:5173", "http://localhost:4173"]
    # Las extensiones se normalizan a minusculas y con punto inicial.
    assert settings.allowed_extensions == [".mp3", ".wav"]


def test_list_fields_accept_json_from_env() -> None:
    settings = _settings(cors_origins='["http://localhost:5173"]')

    assert settings.cors_origins == ["http://localhost:5173"]


def test_empty_language_means_automatic_detection() -> None:
    assert _settings(transcription_language="   ").transcription_language is None


def test_device_and_compute_type_are_enums() -> None:
    settings = _settings(transcription_device="cpu", transcription_compute_type="int8")

    assert settings.transcription_device is TranscriptionDevice.CPU
    assert settings.transcription_compute_type is ComputeType.INT8


def test_max_upload_size_is_exposed_in_bytes() -> None:
    assert _settings(max_upload_size_mb=2).max_upload_size_bytes == 2 * 1024 * 1024


def test_ensure_directories_creates_the_data_tree(tmp_path: Path) -> None:
    settings = _settings(
        data_dir=tmp_path / "data",
        audio_dir=tmp_path / "data" / "audio",
        transcripts_dir=tmp_path / "data" / "transcripts",
        temp_dir=tmp_path / "data" / "temp",
        subjects_dir=tmp_path / "subjects",
        trash_dir=tmp_path / "data" / "trash",
    )

    settings.ensure_directories()

    for directory in settings.managed_directories:
        assert directory.is_dir()
    # Las asignaturas y la papelera tambien se crean: sin ellas no se puede
    # crear una asignatura ni borrar nada desde la interfaz.
    assert (tmp_path / "subjects").is_dir()
    assert (tmp_path / "data" / "trash").is_dir()


def test_trash_defaults() -> None:
    settings = _settings()

    assert settings.trash_dir.name == "trash"
    assert settings.trash_dir.parent == settings.data_dir
    assert settings.trash_retention_days == 30
    assert settings.trash_dir in settings.managed_directories


def test_trash_retention_cannot_be_negative() -> None:
    import pytest

    with pytest.raises(ValueError):
        _settings(trash_retention_days=-1)
