"""Tests del servicio de biblioteca: editar, borrar, cascada y contadores."""

from __future__ import annotations

import json
from dataclasses import dataclass

import pytest

from app.core.config import Settings
from app.core.exceptions import (
    JobNotFoundError,
    OperationConflictError,
    SubjectInUseError,
    SubjectNotFoundError,
    TranscriptionMissingError,
    TranscriptionNotFoundError,
    TranscriptionNotReadyError,
    VersionNotFoundError,
)
from app.models.job import JobStage, TranscriptionJob
from app.models.recording import Recording, TranscriptionStatus
from app.models.transcription import Transcription
from app.services.export.service import ExportService
from app.services.jobs.registry import InMemoryJobRegistry
from app.services.library.repository import FileSystemTranscriptionRepository
from app.services.library.service import LibraryService
from app.services.storage.paths import StoragePaths
from app.services.storage.trash import TrashService
from app.services.subjects.repository import SubjectRepository
from tests.services.test_library_repository import make_transcription


@dataclass
class Library:
    """Servicio de biblioteca con todos sus colaboradores reales sobre `tmp_path`."""

    settings: Settings
    paths: StoragePaths
    repository: FileSystemTranscriptionRepository
    registry: InMemoryJobRegistry
    trash: TrashService
    subjects: SubjectRepository
    service: LibraryService

    def seed(
        self,
        transcription_id: str,
        *,
        subject: str | None = "test_subject",
        audio: bool = True,
        title: str = "Clase 03 - Redes neuronales",
    ) -> Transcription:
        document = make_transcription(transcription_id, subject=subject, title=title)
        self.repository.save(document)
        ExportService().write_exports(document, self.repository.transcript_dir(transcription_id))
        if audio:
            job = self.paths.create_job_dirs(transcription_id)
            (job.audio_dir / "original.m4a").write_bytes(b"audio")
        return document

    def running_job(
        self, job_id: str, subject: str | None = None, *, target_id: str | None = None
    ) -> TranscriptionJob:
        job = self.registry.add(
            TranscriptionJob(id=job_id, filename="x.m4a", subject=subject, target_id=target_id)
        )
        self.registry.advance(job_id, JobStage.TRANSCRIBING, ratio=0.5)
        return job

    def seed_recording(self, recording_id: str, *, inbox: bool = False) -> Recording:
        """Una clase sin transcribir: solo grabacion y ficha."""
        job = self.paths.create_job_dirs(recording_id)
        (job.audio_dir / "original.mp3").write_bytes(b"audio")
        recording = Recording(
            id=recording_id, original_filename="suelta.mp3", title="Suelta", inbox=inbox
        )
        self.repository.save_recording(recording)
        return recording

    def completed_job(self, document: Transcription) -> TranscriptionJob:
        self.registry.add(TranscriptionJob(id=document.id, filename="x.m4a"))
        return self.registry.apply(document.id, lambda job: job.mark_completed(document))


@pytest.fixture
def lib(settings: Settings) -> Library:
    settings.ensure_directories()
    paths = StoragePaths(settings)
    repository = FileSystemTranscriptionRepository(settings, paths=paths)
    registry = InMemoryJobRegistry()
    trash = TrashService(settings, paths=paths)
    subjects = SubjectRepository(settings)
    service = LibraryService(
        repository=repository,
        exports=ExportService(),
        registry=registry,
        trash=trash,
        subjects=subjects,
    )
    return Library(settings, paths, repository, registry, trash, subjects, service)


# -- Editar ------------------------------------------------------------------------


def test_update_title_rewrites_document_summary_and_exports(lib: Library) -> None:
    lib.seed("abc123")
    full_md = lib.repository.transcript_dir("abc123") / "full.md"
    assert "# Clase 03 - Redes neuronales" in full_md.read_text(encoding="utf-8")

    updated = lib.service.update_transcription("abc123", {"title": "Nuevo titulo"})

    assert updated.title == "Nuevo titulo"
    assert lib.repository.get("abc123").title == "Nuevo titulo"
    assert lib.repository.list()[0].title == "Nuevo titulo"
    assert "# Nuevo titulo" in full_md.read_text(encoding="utf-8")
    summary = json.loads(lib.paths.for_job("abc123").summary_file.read_text(encoding="utf-8"))
    assert summary["title"] == "Nuevo titulo"


def test_update_only_touches_what_was_sent(lib: Library) -> None:
    original = lib.seed("abc123")

    updated = lib.service.update_transcription("abc123", {"title": "Nuevo"})

    assert updated.segments == original.segments
    assert updated.audio == original.audio
    assert updated.created_at == original.created_at
    assert updated.subject == original.subject
    assert updated.diarization == original.diarization
    assert (lib.paths.for_job("abc123").audio_dir / "original.m4a").exists()


def test_update_subject_must_exist_and_can_be_cleared(lib: Library) -> None:
    lib.seed("abc123")

    with pytest.raises(SubjectNotFoundError):
        lib.service.update_transcription("abc123", {"subject": "no_existe"})
    assert lib.repository.get("abc123").subject == "test_subject"

    lib.service.update_transcription("abc123", {"subject": None})
    assert lib.repository.get("abc123").subject is None


def test_update_lecture(lib: Library) -> None:
    lib.seed("abc123")

    assert lib.service.update_transcription("abc123", {"lecture": "Tema 4"}).lecture == "Tema 4"
    assert lib.service.update_transcription("abc123", {"lecture": None}).lecture is None


def test_update_rejects_unknown_fields_and_blank_titles(lib: Library) -> None:
    lib.seed("abc123")

    with pytest.raises(ValueError):
        lib.service.update_transcription("abc123", {"recorded_at": "2020-01-01"})
    with pytest.raises(ValueError):
        lib.service.update_transcription("abc123", {"title": "  "})
    assert lib.repository.get("abc123").title == "Clase 03 - Redes neuronales"


def test_update_refuses_a_job_in_progress(lib: Library) -> None:
    lib.seed("abc123")
    lib.running_job("job1", target_id="abc123")

    with pytest.raises(TranscriptionNotReadyError):
        lib.service.update_transcription("abc123", {"title": "x"})


def test_update_writes_the_card_of_a_legacy_class(lib: Library) -> None:
    lib.seed("abc123")
    assert not lib.paths.for_job("abc123").recording_file.exists()

    lib.service.update_recording("abc123", {"lecture": "T2"})

    card = json.loads(lib.paths.for_job("abc123").recording_file.read_text(encoding="utf-8"))
    assert card["title"] == "Clase 03 - Redes neuronales"
    assert card["subject"] == "test_subject"
    assert card["lecture"] == "T2"
    assert lib.repository.get("abc123").lecture == "T2"


def test_update_an_untranscribed_recording_only_touches_the_card(lib: Library) -> None:
    lib.seed_recording("solo1")

    updated = lib.service.update_recording(
        "solo1", {"title": "Con nombre", "subject": "test_subject"}
    )

    assert updated.title == "Con nombre"
    assert updated.subject == "test_subject"
    assert not lib.paths.for_job("solo1").transcript_dir.exists()
    with pytest.raises(TranscriptionMissingError):
        lib.service.update_transcription("solo1", {"lecture": "x"})


def test_inbox_can_be_toggled_and_is_excluded_from_counts(lib: Library) -> None:
    lib.seed_recording("solo1", inbox=True)
    assert lib.service.list_classes() == []
    assert [s.id for s in lib.service.list_classes(inbox=True)] == ["solo1"]

    lib.service.update_recording("solo1", {"inbox": False, "subject": "test_subject"})

    assert [s.id for s in lib.service.list_classes()] == ["solo1"]
    assert lib.service.count_by_subject() == {"test_subject": 1}
    with pytest.raises(ValueError):
        lib.service.update_recording("solo1", {"inbox": "si"})


def test_update_syncs_the_in_memory_copy(lib: Library) -> None:
    document = lib.seed("abc123")
    lib.completed_job(document)

    lib.service.update_transcription("abc123", {"title": "Nuevo", "lecture": "T1"})

    job = lib.registry.get("abc123")
    assert job.title == "Nuevo"
    assert job.lecture == "T1"
    assert job.result is not None
    assert job.result.title == "Nuevo"


def test_update_missing_transcription_raises(lib: Library) -> None:
    with pytest.raises(TranscriptionNotFoundError):
        lib.service.update_transcription("nope1", {"title": "x"})


# -- Borrar -----------------------------------------------------------------------


def test_delete_moves_the_class_to_the_trash_and_forgets_the_job(lib: Library) -> None:
    document = lib.seed("abc123")
    lib.completed_job(document)

    entry = lib.service.delete_transcription("abc123")

    assert entry.id == "abc123"
    assert entry.title == document.title
    assert entry.subject == "test_subject"
    assert not lib.repository.exists("abc123")
    assert not lib.paths.for_job("abc123").audio_dir.exists()
    with pytest.raises(JobNotFoundError):
        lib.registry.get("abc123")
    assert [e.entry_id for e in lib.trash.list()] == [entry.entry_id]


def test_delete_refuses_a_job_in_progress(lib: Library) -> None:
    lib.seed("abc123")
    lib.running_job("job1", target_id="abc123")

    with pytest.raises(TranscriptionNotReadyError):
        lib.service.delete_transcription("abc123")
    assert lib.repository.exists("abc123")


def test_delete_an_untranscribed_recording(lib: Library) -> None:
    lib.seed_recording("solo1")

    entry = lib.service.delete_recording("solo1")

    assert entry.items == ["audio"]
    assert not lib.repository.exists("solo1")


def test_delete_missing_transcription_raises(lib: Library) -> None:
    with pytest.raises(TranscriptionNotFoundError):
        lib.service.delete_transcription("nope1")


# -- Borrar una asignatura ----------------------------------------------------------


def test_delete_subject_cascades_as_one_batch(lib: Library) -> None:
    lib.seed("one1")
    lib.seed("two2", audio=False)
    lib.seed("other1", subject="otra")

    entries = lib.service.delete_subject("test_subject")

    assert [e.kind.value for e in entries] == ["subject", "transcription", "transcription"]
    assert entries[0].batch_id is not None
    assert len({e.batch_id for e in entries}) == 1
    assert entries[0].id == "test_subject"
    assert entries[0].title == "Asignatura de test"
    assert {e.id for e in entries[1:]} == {"one1", "two2"}
    assert not lib.subjects.exists("test_subject")
    assert [s.id for s in lib.repository.list()] == ["other1"]
    assert len(lib.trash.list()) == 3


def test_delete_subject_forgets_completed_jobs(lib: Library) -> None:
    document = lib.seed("one1")
    lib.completed_job(document)

    lib.service.delete_subject("test_subject")

    with pytest.raises(JobNotFoundError):
        lib.registry.get("one1")


def test_delete_subject_in_use_is_refused(lib: Library) -> None:
    lib.seed("one1")
    lib.running_job("job1", subject="test_subject")

    with pytest.raises(SubjectInUseError):
        lib.service.delete_subject("test_subject")

    assert lib.subjects.exists("test_subject")
    assert lib.repository.exists("one1")
    assert lib.trash.list() == []


def test_delete_missing_subject_raises(lib: Library) -> None:
    with pytest.raises(SubjectNotFoundError):
        lib.service.delete_subject("no_existe")
    with pytest.raises(SubjectNotFoundError):
        lib.service.delete_subject("../x")


# -- Contadores -------------------------------------------------------------------


def test_count_by_subject(lib: Library) -> None:
    lib.seed("one1")
    lib.seed("two2")
    lib.seed("three3", subject=None)
    lib.seed("four4", subject="otra")

    assert lib.service.count_by_subject() == {"test_subject": 2, "otra": 1}


# -- Estado y trabajos -----------------------------------------------------------------


def test_get_class_reports_the_status_from_the_registry(lib: Library) -> None:
    lib.seed_recording("solo1")
    assert lib.service.get_class("solo1").status is TranscriptionStatus.UNTRANSCRIBED

    job = lib.running_job("job1", target_id="solo1")
    detail = lib.service.get_class("solo1")
    assert detail.status is TranscriptionStatus.PROCESSING
    assert detail.job is not None and detail.job.id == job.id

    lib.registry.apply("job1", lambda j: j.mark_failed("TRANSCRIPTION_FAILED", "Fallo."))
    detail = lib.service.get_class("solo1")
    assert detail.status is TranscriptionStatus.FAILED
    assert detail.job is None
    assert detail.last_error is not None and detail.last_error.code == "TRANSCRIPTION_FAILED"


def test_a_failed_retranscription_does_not_hide_the_active_version(lib: Library) -> None:
    lib.seed("abc123")
    lib.running_job("job1", target_id="abc123")
    lib.registry.apply("job1", lambda j: j.mark_failed("TRANSCRIPTION_FAILED", "Fallo."))

    detail = lib.service.get_class("abc123")

    assert detail.status is TranscriptionStatus.TRANSCRIBED
    assert detail.transcription is not None
    assert detail.last_error is not None


def test_ensure_can_transcribe(lib: Library) -> None:
    lib.seed("abc123")
    lib.seed("noaudio1", audio=False)
    lib.seed_recording("solo1")

    assert lib.service.ensure_can_transcribe("solo1").id == "solo1"
    assert lib.service.ensure_can_transcribe("abc123").title == "Clase 03 - Redes neuronales"
    with pytest.raises(TranscriptionNotFoundError):
        lib.service.ensure_can_transcribe("noaudio1")
    with pytest.raises(TranscriptionNotFoundError):
        lib.service.ensure_can_transcribe("nope1")
    lib.running_job("job1", target_id="abc123")
    with pytest.raises(OperationConflictError):
        lib.service.ensure_can_transcribe("abc123")


def test_activate_version_mirrors_the_card_and_regenerates_exports(lib: Library) -> None:
    lib.seed("abc123")
    lib.service.update_recording("abc123", {"title": "Titulo nuevo"})
    older = lib.repository.get("abc123")
    newer = make_transcription("abc123", title="Otra pasada")
    lib.repository.save_version(newer)
    assert lib.repository.get("abc123").version_id == newer.version_id

    activated = lib.service.activate_version("abc123", older.version_id or "")

    assert activated.version_id == older.version_id
    assert activated.title == "Titulo nuevo"
    full_md = lib.repository.transcript_dir("abc123") / "full.md"
    assert "# Titulo nuevo" in full_md.read_text(encoding="utf-8")
    with pytest.raises(VersionNotFoundError):
        lib.service.activate_version("abc123", "nope1")
