"""Tests de la papelera: mover, listar, restaurar, purgar y no perder nada."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.exceptions import (
    StorageBusyError,
    SubjectNotFoundError,
    TranscriptionNotFoundError,
    TrashEntryNotFoundError,
    TrashRestoreConflictError,
)
from app.models.trash import TrashKind
from app.services.library.repository import FileSystemTranscriptionRepository
from app.services.storage import paths as paths_module
from app.services.storage.paths import StoragePaths
from app.services.storage.trash import TrashService
from tests.services.test_library_repository import make_transcription


@pytest.fixture
def paths(settings: Settings) -> StoragePaths:
    settings.ensure_directories()
    return StoragePaths(settings)


@pytest.fixture
def repository(settings: Settings, paths: StoragePaths) -> FileSystemTranscriptionRepository:
    return FileSystemTranscriptionRepository(settings, paths=paths)


@pytest.fixture
def trash(settings: Settings, paths: StoragePaths) -> TrashService:
    return TrashService(settings, paths=paths)


def _seed_class(
    repository: FileSystemTranscriptionRepository,
    paths: StoragePaths,
    transcription_id: str = "abc123",
    *,
    audio: bool = True,
    subject: str | None = "redes",
) -> None:
    repository.save(make_transcription(transcription_id, subject=subject))
    job = paths.create_job_dirs(transcription_id)
    (job.transcript_dir / "full.md").write_text("# export", encoding="utf-8")
    (job.temp_dir / "normalized.wav").write_bytes(b"wav")
    if audio:
        (job.audio_dir / "original.m4a").write_bytes(b"audio" * 100)
    else:
        job.audio_dir.rmdir()


# -- Enviar una clase a la papelera ---------------------------------------------


def test_trashing_a_transcription_moves_audio_and_document(
    trash: TrashService, repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    _seed_class(repository, paths)

    entry = trash.trash_transcription("abc123", title="OSPF y BGP", subject="redes")

    job = paths.for_job("abc123")
    assert not job.audio_dir.exists()
    assert not job.transcript_dir.exists()
    assert not job.temp_dir.exists()
    entry_dir = paths.for_trash_entry(entry.entry_id)
    assert (entry_dir / "audio" / "original.m4a").read_bytes() == b"audio" * 100
    assert (entry_dir / "transcripts" / "transcription.json").is_file()
    assert (entry_dir / "transcripts" / "full.md").is_file()
    manifest = json.loads((entry_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["kind"] == "transcription"
    assert manifest["id"] == "abc123"
    assert manifest["title"] == "OSPF y BGP"
    assert manifest["subject"] == "redes"
    assert manifest["items"] == ["audio", "transcripts"]
    assert entry.kind is TrashKind.TRANSCRIPTION
    assert entry.size_bytes > 500
    assert repository.exists("abc123") is False


def test_trashing_without_audio_only_moves_the_document(
    trash: TrashService, repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    _seed_class(repository, paths, audio=False)

    entry = trash.trash_transcription("abc123", title="Sin audio", subject=None)

    assert entry.items == ["transcripts"]
    assert (paths.for_trash_entry(entry.entry_id) / "transcripts" / "summary.json").is_file()


def test_trashing_an_untranscribed_recording_moves_only_the_audio(
    trash: TrashService, paths: StoragePaths
) -> None:
    """Una clase sin transcribir (bandeja o producto): solo hay grabacion y ficha."""
    job = paths.create_job_dirs("solo1")
    (job.audio_dir / "original.mp3").write_bytes(b"grabacion")
    job.recording_file.write_text('{"id": "solo1"}', encoding="utf-8")
    job.waveform_file.write_text("{}", encoding="utf-8")
    (job.temp_dir / "normalized.wav").write_bytes(b"wav")

    entry = trash.trash_recording("solo1", title="Sin transcribir", subject=None)

    assert entry.items == ["audio"]
    assert not job.audio_dir.exists()
    assert not job.temp_dir.exists()
    entry_dir = paths.for_trash_entry(entry.entry_id)
    assert (entry_dir / "audio" / "original.mp3").read_bytes() == b"grabacion"
    assert (entry_dir / "audio" / "recording.json").is_file()
    assert (entry_dir / "audio" / "waveform.json").is_file()

    restored = trash.restore(entry.entry_id)

    assert restored.entry_id == entry.entry_id
    assert (job.audio_dir / "original.mp3").read_bytes() == b"grabacion"
    assert job.recording_file.is_file()
    assert not job.transcript_dir.exists()
    assert trash.list() == []


def test_trashing_moves_the_versions_with_the_class(
    trash: TrashService, repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    _seed_class(repository, paths)
    version = paths.for_job("abc123").version_dir("v1")
    version.mkdir(parents=True)
    (version / "transcription.json").write_text("{}", encoding="utf-8")

    entry = trash.trash_recording("abc123", title="Con versiones", subject="redes")

    entry_dir = paths.for_trash_entry(entry.entry_id)
    assert (entry_dir / "transcripts" / "versions" / "v1" / "transcription.json").is_file()
    trash.restore(entry.entry_id)
    assert (version / "transcription.json").is_file()


def test_trashing_an_unknown_transcription_raises(trash: TrashService) -> None:
    with pytest.raises(TranscriptionNotFoundError):
        trash.trash_transcription("nope1", title="x", subject=None)
    assert trash.list() == []


def test_batch_id_groups_a_cascade(
    trash: TrashService, repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    _seed_class(repository, paths, "one1")
    _seed_class(repository, paths, "two2")

    first = trash.trash_transcription("one1", title="1", subject="redes", batch_id="lote")
    second = trash.trash_transcription("two2", title="2", subject="redes", batch_id="lote")

    assert first.batch_id == second.batch_id == "lote"
    assert first.entry_id != second.entry_id


# -- Listar ------------------------------------------------------------------------


def test_list_is_newest_first(
    trash: TrashService, repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    _seed_class(repository, paths, "one1")
    _seed_class(repository, paths, "two2")
    older = trash.trash_transcription("one1", title="1", subject=None)
    newer = trash.trash_transcription("two2", title="2", subject=None)
    # Se fuerza el orden temporal: el reloj puede dar el mismo instante.
    _rewrite_deleted_at(paths, older.entry_id, datetime(2026, 9, 1, tzinfo=UTC))
    _rewrite_deleted_at(paths, newer.entry_id, datetime(2026, 9, 2, tzinfo=UTC))

    assert [e.entry_id for e in trash.list()] == [newer.entry_id, older.entry_id]


def test_entries_without_a_readable_manifest_are_ignored_not_deleted(
    trash: TrashService, paths: StoragePaths
) -> None:
    orphan = paths.for_trash_entry("sinficha")
    orphan.mkdir(parents=True)
    (orphan / "audio").mkdir()
    broken = paths.for_trash_entry("rota")
    broken.mkdir()
    (broken / "manifest.json").write_text("{no es json", encoding="utf-8")

    assert trash.list() == []
    assert trash.empty() == 0
    assert (orphan / "audio").exists()
    assert (broken / "manifest.json").exists()


def test_manifest_with_a_manipulated_id_is_ignored(
    trash: TrashService, paths: StoragePaths
) -> None:
    entry_dir = paths.for_trash_entry("evil")
    entry_dir.mkdir(parents=True)
    (entry_dir / "transcripts").mkdir()
    (entry_dir / "manifest.json").write_text(
        json.dumps(
            {
                "entry_id": "evil",
                "kind": "transcription",
                "id": "../../etc",
                "title": "x",
                "deleted_at": "2026-09-01T00:00:00Z",
                "items": ["transcripts"],
            }
        ),
        encoding="utf-8",
    )

    assert trash.list() == []
    with pytest.raises(TrashEntryNotFoundError):
        trash.restore("evil")


def test_manifest_whose_id_does_not_match_its_folder_is_ignored(
    trash: TrashService, paths: StoragePaths
) -> None:
    entry_dir = paths.for_trash_entry("folder1")
    entry_dir.mkdir(parents=True)
    (entry_dir / "manifest.json").write_text(
        json.dumps(
            {
                "entry_id": "otra",
                "kind": "subject",
                "id": "redes",
                "title": "x",
                "deleted_at": "2026-09-01T00:00:00Z",
                "items": ["subject"],
            }
        ),
        encoding="utf-8",
    )

    assert trash.list() == []


@pytest.mark.parametrize("bad_id", ["../x", "a/b", "", "C:\\\\x", "con espacio"])
def test_get_rejects_manipulated_entry_ids(trash: TrashService, bad_id: str) -> None:
    with pytest.raises(TrashEntryNotFoundError):
        trash.get(bad_id)


# -- Restaurar ----------------------------------------------------------------------


def test_restore_puts_everything_back_and_removes_the_entry(
    trash: TrashService, repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    _seed_class(repository, paths)
    entry = trash.trash_transcription("abc123", title="OSPF y BGP", subject="redes")

    restored = trash.restore(entry.entry_id)

    assert restored.entry_id == entry.entry_id
    job = paths.for_job("abc123")
    assert (job.audio_dir / "original.m4a").is_file()
    assert (job.transcript_dir / "full.md").is_file()
    assert repository.get("abc123").title == "Clase 03 - Redes neuronales"
    assert not paths.for_trash_entry(entry.entry_id).exists()
    assert trash.list() == []


def test_restore_never_overwrites_an_existing_transcription(
    trash: TrashService, repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    _seed_class(repository, paths)
    entry = trash.trash_transcription("abc123", title="Vieja", subject=None)
    repository.save(make_transcription("abc123", title="Nueva con el mismo id"))

    with pytest.raises(TrashRestoreConflictError):
        trash.restore(entry.entry_id)

    assert repository.get("abc123").title == "Nueva con el mismo id"
    assert (paths.for_trash_entry(entry.entry_id) / "audio" / "original.m4a").exists()


def test_restore_unknown_entry_raises(trash: TrashService) -> None:
    with pytest.raises(TrashEntryNotFoundError):
        trash.restore("nope1")


def test_restore_copes_with_a_missing_audio_folder(
    trash: TrashService, repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    """Si alguien borro a mano el audio de la entrada, se restaura el resto."""
    _seed_class(repository, paths)
    entry = trash.trash_transcription("abc123", title="x", subject=None)
    audio_in_trash = paths.for_trash_entry(entry.entry_id) / "audio"
    (audio_in_trash / "original.m4a").unlink()
    audio_in_trash.rmdir()

    trash.restore(entry.entry_id)

    assert repository.exists("abc123")
    assert not paths.for_job("abc123").audio_dir.exists()


# -- Asignaturas ---------------------------------------------------------------------


def test_subject_roundtrip(trash: TrashService, settings: Settings, paths: StoragePaths) -> None:
    subject_dir = settings.subjects_dir / "test_subject"

    entry = trash.trash_subject("test_subject", name="Asignatura de test", batch_id="lote")

    assert not subject_dir.exists()
    assert entry.kind is TrashKind.SUBJECT
    assert entry.id == "test_subject"
    assert entry.title == "Asignatura de test"
    assert entry.items == ["subject"]
    moved = paths.for_trash_entry(entry.entry_id) / "subject"
    assert (moved / "config.yaml").is_file()
    assert (moved / "vocabulary.txt").is_file()

    trash.restore(entry.entry_id)

    assert (subject_dir / "vocabulary.txt").is_file()
    assert trash.list() == []


def test_restore_subject_refuses_an_existing_folder(
    trash: TrashService, settings: Settings
) -> None:
    entry = trash.trash_subject("test_subject", name="x")
    (settings.subjects_dir / "test_subject").mkdir()

    with pytest.raises(TrashRestoreConflictError):
        trash.restore(entry.entry_id)


def test_trashing_an_unknown_subject_raises(trash: TrashService) -> None:
    with pytest.raises(SubjectNotFoundError):
        trash.trash_subject("no_existe", name="x")
    with pytest.raises(SubjectNotFoundError):
        trash.trash_subject("../secretos", name="x")


# -- Purgar --------------------------------------------------------------------------


def test_purge_removes_the_entry_for_good(
    trash: TrashService, repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    _seed_class(repository, paths)
    entry = trash.trash_transcription("abc123", title="x", subject=None)

    trash.purge(entry.entry_id)

    assert not paths.for_trash_entry(entry.entry_id).exists()
    assert not repository.exists("abc123")
    with pytest.raises(TrashEntryNotFoundError):
        trash.purge(entry.entry_id)


def test_purge_expired_respects_the_retention(
    trash: TrashService, repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    _seed_class(repository, paths, "old1")
    _seed_class(repository, paths, "new1")
    old = trash.trash_transcription("old1", title="vieja", subject=None)
    new = trash.trash_transcription("new1", title="reciente", subject=None)
    now = datetime(2026, 10, 15, tzinfo=UTC)
    _rewrite_deleted_at(paths, old.entry_id, now - timedelta(days=31))
    _rewrite_deleted_at(paths, new.entry_id, now - timedelta(days=2))

    purged = trash.purge_expired(now=now)

    assert purged == 1
    assert [e.entry_id for e in trash.list()] == [new.entry_id]


def test_retention_zero_never_purges_automatically(
    settings: Settings, paths: StoragePaths, repository: FileSystemTranscriptionRepository
) -> None:
    trash = TrashService(settings.model_copy(update={"trash_retention_days": 0}), paths=paths)
    _seed_class(repository, paths)
    entry = trash.trash_transcription("abc123", title="x", subject=None)
    _rewrite_deleted_at(paths, entry.entry_id, datetime(2020, 1, 1, tzinfo=UTC))

    assert trash.purge_expired() == 0
    assert entry.expires_at(0) is None
    assert len(trash.list()) == 1


def test_empty_purges_everything(
    trash: TrashService, repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    _seed_class(repository, paths, "one1")
    _seed_class(repository, paths, "two2")
    trash.trash_transcription("one1", title="1", subject=None)
    trash.trash_subject("test_subject", name="s")

    assert trash.empty() == 2
    assert trash.list() == []
    assert not any(paths.trash_root.iterdir())


# -- Nada se pierde si un movimiento falla -------------------------------------------


def test_locked_audio_leaves_the_library_intact(
    trash: TrashService,
    repository: FileSystemTranscriptionRepository,
    paths: StoragePaths,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_class(repository, paths)

    def _locked(src: object, dst: object) -> None:
        raise PermissionError(32, "The process cannot access the file")

    monkeypatch.setattr(paths_module.os, "rename", _locked)
    monkeypatch.setattr(paths_module.time, "sleep", lambda seconds: None)

    with pytest.raises(StorageBusyError):
        trash.trash_transcription("abc123", title="x", subject=None)

    job = paths.for_job("abc123")
    assert (job.audio_dir / "original.m4a").exists()
    assert job.transcript_file.exists()
    assert repository.get("abc123").title == "Clase 03 - Redes neuronales"
    assert trash.list() == []
    assert not any(paths.trash_root.iterdir())  # ni siquiera queda la entrada


def test_failure_after_the_first_move_is_rolled_back(
    trash: TrashService,
    repository: FileSystemTranscriptionRepository,
    paths: StoragePaths,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """El audio ya se movio y el documento falla: el audio vuelve a su sitio."""
    _seed_class(repository, paths)
    real_rename = paths_module.os.rename

    def _fail_on_transcripts(src: object, dst: object) -> None:
        if Path(dst).name == "transcripts":
            raise PermissionError(32, "bloqueado")
        real_rename(src, dst)

    monkeypatch.setattr(paths_module.os, "rename", _fail_on_transcripts)
    monkeypatch.setattr(paths_module.time, "sleep", lambda seconds: None)

    with pytest.raises(StorageBusyError):
        trash.trash_transcription("abc123", title="x", subject=None)

    job = paths.for_job("abc123")
    assert (job.audio_dir / "original.m4a").exists()
    assert job.transcript_file.exists()
    assert not any(paths.trash_root.iterdir())


def test_restore_failure_is_rolled_back_into_the_entry(
    trash: TrashService,
    repository: FileSystemTranscriptionRepository,
    paths: StoragePaths,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_class(repository, paths)
    entry = trash.trash_transcription("abc123", title="x", subject=None)
    real_rename = paths_module.os.rename

    def _fail_on_audio(src: object, dst: object) -> None:
        if Path(src).name == "audio":
            raise PermissionError(32, "bloqueado")
        real_rename(src, dst)

    monkeypatch.setattr(paths_module.os, "rename", _fail_on_audio)
    monkeypatch.setattr(paths_module.time, "sleep", lambda seconds: None)

    with pytest.raises(StorageBusyError):
        trash.restore(entry.entry_id)

    entry_dir = paths.for_trash_entry(entry.entry_id)
    assert (entry_dir / "transcripts" / "transcription.json").exists()
    assert (entry_dir / "audio" / "original.m4a").exists()
    assert not repository.exists("abc123")
    assert [e.entry_id for e in trash.list()] == [entry.entry_id]


# -- Persistencia ---------------------------------------------------------------------


def test_trash_survives_a_restart(
    settings: Settings, paths: StoragePaths, repository: FileSystemTranscriptionRepository
) -> None:
    _seed_class(repository, paths)
    entry = TrashService(settings, paths=paths).trash_transcription(
        "abc123", title="x", subject=None
    )

    fresh = TrashService(settings, paths=StoragePaths(settings))

    assert [e.entry_id for e in fresh.list()] == [entry.entry_id]
    fresh.restore(entry.entry_id)
    assert FileSystemTranscriptionRepository(settings).exists("abc123")


# -- Utilidades ----------------------------------------------------------------------


def _rewrite_deleted_at(paths: StoragePaths, entry_id: str, moment: datetime) -> None:
    manifest = paths.for_trash_entry(entry_id) / "manifest.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["deleted_at"] = moment.isoformat()
    manifest.write_text(json.dumps(data), encoding="utf-8")
