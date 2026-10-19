"""Tests de rutas por trabajo y de las guardas frente a borrados peligrosos."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.exceptions import (
    InvalidJobIdError,
    StorageBusyError,
    StorageError,
    UnsafePathError,
)
from app.services.storage import paths as paths_module
from app.services.storage.paths import (
    StoragePaths,
    has_transcript_documents,
    is_within,
    validate_job_id,
)


@pytest.fixture
def paths(settings: Settings) -> StoragePaths:
    settings.ensure_directories()
    return StoragePaths(settings)


# -- Validacion del identificador -------------------------------------------


@pytest.mark.parametrize("job_id", ["abc123", "a" * 32, "job-1", "job_1"])
def test_accepts_valid_job_ids(job_id: str) -> None:
    assert validate_job_id(job_id) == job_id


@pytest.mark.parametrize(
    "job_id",
    [
        "",
        "..",
        "../../etc",
        "a/b",
        "a\\b",
        "-empieza-con-guion",
        "con espacio",
        "C:/Windows",
        "x" * 200,
    ],
)
def test_rejects_dangerous_job_ids(job_id: str) -> None:
    with pytest.raises(InvalidJobIdError):
        validate_job_id(job_id)


def test_job_paths_live_under_the_configured_directories(paths: StoragePaths) -> None:
    job = paths.for_job("abc123")

    assert job.audio_dir == paths.audio_root / "abc123"
    assert job.temp_dir == paths.temp_root / "abc123"
    assert job.transcript_dir == paths.transcripts_root / "abc123"
    assert job.transcript_file == paths.transcripts_root / "abc123" / "transcription.json"
    assert job.summary_file == paths.transcripts_root / "abc123" / "summary.json"
    assert job.legacy_transcript_file == paths.transcripts_root / "abc123.json"
    assert job.normalized_audio.name == "normalized.wav"
    assert job.original_audio(".M4A").name == "original.m4a"


def test_recording_markers_live_next_to_the_audio_and_the_document(paths: StoragePaths) -> None:
    job = paths.for_job("abc123")

    assert job.recording_file == paths.audio_root / "abc123" / "recording.json"
    assert job.waveform_file == paths.audio_root / "abc123" / "waveform.json"
    assert job.versions_dir == paths.transcripts_root / "abc123" / "versions"
    assert job.version_dir("v1") == job.versions_dir / "v1"
    with pytest.raises(InvalidJobIdError):
        job.version_dir("../otra")
    assert paths.product_dir("job1", "prod1") == paths.temp_root / "job1" / "products" / "prod1"
    with pytest.raises(InvalidJobIdError):
        paths.product_dir("job1", "../fuera")


def test_is_library_entry_needs_a_card_or_a_transcription(paths: StoragePaths) -> None:
    """La limpieza decide por presencia de marcadores, nunca por contenido."""
    job = paths.create_job_dirs("abc123")
    (job.audio_dir / "original.m4a").write_bytes(b"audio")
    assert job.is_library_entry is False

    job.recording_file.write_text("{}", encoding="utf-8")
    assert job.is_library_entry is True
    job.recording_file.unlink()

    job.transcript_dir.mkdir(parents=True)
    assert job.is_library_entry is False
    job.transcript_file.write_text("{}", encoding="utf-8")
    assert job.is_library_entry is True
    job.transcript_file.unlink()

    version = job.version_dir("v1")
    version.mkdir(parents=True)
    assert job.is_library_entry is False
    (version / "transcription.json").write_text("{}", encoding="utf-8")
    assert job.is_library_entry is True
    assert has_transcript_documents(job.transcript_dir) is True

    (version / "transcription.json").unlink()
    job.legacy_transcript_file.write_text("{}", encoding="utf-8")
    assert job.is_library_entry is True


def test_for_job_rejects_path_traversal(paths: StoragePaths) -> None:
    with pytest.raises(InvalidJobIdError):
        paths.for_job("../../../Windows")


# -- Guardas de borrado ------------------------------------------------------


def test_is_within_detects_escapes(tmp_path: Path) -> None:
    base = tmp_path / "data"
    base.mkdir()

    assert is_within(base, base / "job" / "file.wav") is True
    assert is_within(base, tmp_path / "otro") is False
    assert is_within(base, base / ".." / "otro") is False


def test_remove_tree_refuses_paths_outside_the_root(paths: StoragePaths, tmp_path: Path) -> None:
    outsider = tmp_path / "documentos_del_usuario"
    outsider.mkdir()
    (outsider / "importante.txt").write_text("no borrar", encoding="utf-8")

    with pytest.raises(UnsafePathError):
        paths.remove_tree(outsider, root=paths.temp_root)

    assert (outsider / "importante.txt").exists()


def test_remove_tree_refuses_to_delete_the_root_itself(paths: StoragePaths) -> None:
    with pytest.raises(UnsafePathError):
        paths.remove_tree(paths.temp_root, root=paths.temp_root)

    assert paths.temp_root.exists()


def test_remove_tree_refuses_relative_escapes(paths: StoragePaths) -> None:
    with pytest.raises(UnsafePathError):
        paths.remove_tree(paths.temp_root / ".." / ".." / "otro", root=paths.temp_root)


def test_remove_file_refuses_paths_outside_the_root(paths: StoragePaths, tmp_path: Path) -> None:
    outsider = tmp_path / "secreto.txt"
    outsider.write_text("no borrar", encoding="utf-8")

    with pytest.raises(UnsafePathError):
        paths.remove_file(outsider, root=paths.temp_root)

    assert outsider.exists()


def test_remove_tree_deletes_inside_the_root(paths: StoragePaths) -> None:
    job = paths.create_job_dirs("abc123")
    (job.temp_dir / "normalized.wav").write_bytes(b"audio")

    assert paths.remove_tree(job.temp_dir, root=paths.temp_root) is True
    assert not job.temp_dir.exists()


# -- Movimiento seguro (papelera) --------------------------------------------


def _seed_audio(paths: StoragePaths, job_id: str = "abc123") -> Path:
    job = paths.create_job_dirs(job_id)
    (job.audio_dir / "original.m4a").write_bytes(b"audio")
    return job.audio_dir


def test_trash_paths_live_under_the_configured_directory(paths: StoragePaths) -> None:
    assert paths.trash_root == paths._settings.trash_dir
    assert paths.for_trash_entry("entry1") == paths.trash_root / "entry1"
    assert paths.trash_root in paths.managed_roots
    with pytest.raises(InvalidJobIdError):
        paths.for_trash_entry("../fuera")


def test_move_tree_moves_a_directory_between_managed_roots(paths: StoragePaths) -> None:
    source = _seed_audio(paths)
    destination = paths.for_trash_entry("entry1") / "audio"

    paths.move_tree(
        source, destination, source_root=paths.audio_root, destination_root=paths.trash_root
    )

    assert not source.exists()
    assert (destination / "original.m4a").read_bytes() == b"audio"


def test_move_tree_refuses_a_source_outside_its_root(paths: StoragePaths, tmp_path: Path) -> None:
    outsider = tmp_path / "documentos"
    outsider.mkdir()
    (outsider / "tesis.docx").write_bytes(b"x")

    with pytest.raises(UnsafePathError):
        paths.move_tree(
            outsider,
            paths.trash_root / "e1",
            source_root=paths.audio_root,
            destination_root=paths.trash_root,
        )

    assert (outsider / "tesis.docx").exists()


def test_move_tree_refuses_a_destination_outside_its_root(
    paths: StoragePaths, tmp_path: Path
) -> None:
    source = _seed_audio(paths)

    with pytest.raises(UnsafePathError):
        paths.move_tree(
            source,
            tmp_path / "fuera",
            source_root=paths.audio_root,
            destination_root=paths.trash_root,
        )

    assert source.exists()


def test_move_tree_refuses_to_move_a_root(paths: StoragePaths) -> None:
    with pytest.raises(UnsafePathError):
        paths.move_tree(
            paths.audio_root,
            paths.trash_root / "todo",
            source_root=paths.audio_root,
            destination_root=paths.trash_root,
        )


def test_move_tree_never_overwrites_an_existing_destination(paths: StoragePaths) -> None:
    source = _seed_audio(paths)
    destination = paths.for_trash_entry("entry1") / "audio"
    destination.mkdir(parents=True)
    (destination / "otro.m4a").write_bytes(b"otro")

    with pytest.raises(StorageError):
        paths.move_tree(
            source, destination, source_root=paths.audio_root, destination_root=paths.trash_root
        )

    assert source.exists()
    assert (destination / "otro.m4a").exists()


def test_move_tree_reports_a_locked_file_without_moving_anything(
    paths: StoragePaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows: el navegador mantiene abierta la grabacion mientras la reproduce."""
    source = _seed_audio(paths)
    attempts: list[object] = []

    def _locked(src: object, dst: object) -> None:
        attempts.append(src)
        raise PermissionError(32, "The process cannot access the file")

    monkeypatch.setattr(paths_module.os, "rename", _locked)
    monkeypatch.setattr(paths_module.time, "sleep", lambda seconds: None)

    with pytest.raises(StorageBusyError):
        paths.move_tree(
            source,
            paths.trash_root / "e1" / "audio",
            source_root=paths.audio_root,
            destination_root=paths.trash_root,
        )

    assert len(attempts) == 8
    assert (source / "original.m4a").exists()


def test_move_tree_recovers_when_the_lock_is_released(
    paths: StoragePaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _seed_audio(paths)
    real_rename = paths_module.os.rename
    failures = {"left": 2}

    def _flaky(src: object, dst: object) -> None:
        if failures["left"] > 0:
            failures["left"] -= 1
            raise PermissionError(32, "bloqueado")
        real_rename(src, dst)

    monkeypatch.setattr(paths_module.os, "rename", _flaky)
    monkeypatch.setattr(paths_module.time, "sleep", lambda seconds: None)
    destination = paths.trash_root / "e1" / "audio"

    paths.move_tree(
        source, destination, source_root=paths.audio_root, destination_root=paths.trash_root
    )

    assert not source.exists()
    assert (destination / "original.m4a").exists()


def test_create_job_dirs_is_idempotent(paths: StoragePaths) -> None:
    first = paths.create_job_dirs("abc123")
    second = paths.create_job_dirs("abc123")

    assert first == second
    assert first.audio_dir.is_dir()
    assert first.temp_dir.is_dir()


def test_create_temp_dir_never_touches_audio(paths: StoragePaths) -> None:
    # El id de un trabajo no es el de una clase: una `data/audio/<job_id>/`
    # vacia acabaria en cuarentena en el siguiente arranque.
    job = paths.create_temp_dir("job1")

    assert job.temp_dir.is_dir()
    assert not job.audio_dir.exists()


def test_create_audio_dir_never_touches_temp(paths: StoragePaths) -> None:
    recording = paths.create_audio_dir("rec1")

    assert recording.audio_dir.is_dir()
    assert not recording.temp_dir.exists()


def test_find_original_audio_ignores_other_files(paths: StoragePaths) -> None:
    job = paths.create_job_dirs("abc123")
    (job.audio_dir / "original.m4a").write_bytes(b"audio")
    (job.audio_dir / "notas.txt").write_text("x", encoding="utf-8")

    found = job.find_original_audio()

    assert found is not None
    assert found.name == "original.m4a"


def test_fixture_settings_keep_every_managed_directory_inside_tmp(
    settings: Settings, tmp_path: Path
) -> None:
    """Los tests jamas deben tocar el `data/` real del proyecto (ni su papelera)."""
    for directory in settings.managed_directories:
        assert directory.is_relative_to(tmp_path), directory
