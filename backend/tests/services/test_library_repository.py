"""Tests del repositorio de transcripciones (biblioteca persistente)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.exceptions import (
    InvalidJobIdError,
    TranscriptionMissingError,
    TranscriptionNotFoundError,
    VersionNotFoundError,
)
from app.models.diarization import DiarizationStatus, DiarizationSummary, SpeakerStats
from app.models.recording import LEGACY_VERSION_ID, Recording, TranscriptionStatus
from app.models.transcription import (
    AudioInfo,
    RecordedAtSource,
    SpeakerRole,
    Transcription,
    TranscriptionMetadata,
    TranscriptionSegment,
)
from app.services.library.repository import FileSystemTranscriptionRepository
from app.services.storage.paths import StoragePaths


def make_transcription(
    transcription_id: str,
    *,
    title: str = "Clase 03 - Redes neuronales",
    created_at: datetime | None = None,
    confident: bool = True,
    subject: str | None = "machine_learning",
    recorded_at: datetime | None = None,
    lecture: str | None = None,
) -> Transcription:
    professor = SpeakerRole.PROFESSOR if confident else SpeakerRole.OTHER
    return Transcription(
        id=transcription_id,
        title=title,
        filename="clase03.m4a",
        original_filename="clase03.m4a",
        duration_seconds=5362.0,
        created_at=created_at or datetime(2026, 9, 10, 10, 0, tzinfo=UTC),
        completed_at=datetime(2026, 9, 10, 10, 7, tzinfo=UTC),
        recorded_at=recorded_at,
        recorded_at_source=RecordedAtSource.AUDIO_METADATA if recorded_at else None,
        lecture=lecture,
        detected_language="es",
        subject=subject,
        segments=[
            TranscriptionSegment(
                index=0,
                start=4.0,
                end=19.0,
                text="Buenos dias. Hoy vamos a continuar.",
                speaker="SPEAKER_00",
                speaker_role=professor,
            ),
            TranscriptionSegment(
                index=1,
                start=724.2,
                end=732.8,
                text="Ahora vamos a estudiar gradient descent.",
                speaker="SPEAKER_00",
                speaker_role=professor,
            ),
            TranscriptionSegment(
                index=2,
                start=734.1,
                end=736.4,
                text="Esto entra en el examen?",
                speaker="SPEAKER_02",
                speaker_role=SpeakerRole.OTHER,
            ),
        ],
        metadata=TranscriptionMetadata(
            model="large-v3", device="cuda", compute_type="float16", gpu_name="RTX 5060"
        ),
        audio=AudioInfo(filename="original.m4a", media_type="audio/mp4", duration_seconds=5362.0),
        diarization=DiarizationSummary(
            status=DiarizationStatus.APPLIED,
            enabled=True,
            professor_only_requested=True,
            engine="pyannote",
            model="pyannote/speaker-diarization-community-1",
            speaker_count=4,
            total_speech_seconds=4402.0,
            speakers=[
                SpeakerStats(speaker="SPEAKER_00", speaking_seconds=3610.0, share=0.82, turns=40),
                SpeakerStats(speaker="SPEAKER_01", speaking_seconds=440.0, share=0.10, turns=8),
                SpeakerStats(speaker="SPEAKER_02", speaking_seconds=264.0, share=0.06, turns=5),
                SpeakerStats(speaker="SPEAKER_03", speaking_seconds=88.0, share=0.02, turns=2),
            ],
            dominant_speaker="SPEAKER_00",
            dominant_speaker_share=0.82,
            dominant_speaker_margin=0.72,
            dominant_speaker_confident=confident,
        ),
    )


@pytest.fixture
def paths(settings: Settings) -> StoragePaths:
    settings.ensure_directories()
    return StoragePaths(settings)


@pytest.fixture
def repository(settings: Settings, paths: StoragePaths) -> FileSystemTranscriptionRepository:
    return FileSystemTranscriptionRepository(settings, paths=paths)


# -- save / get / exists ------------------------------------------------------


def test_save_writes_document_and_summary(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    target = repository.save(make_transcription("abc123"))

    job = paths.for_job("abc123")
    assert target == job.transcript_file
    assert job.transcript_file.is_file()
    assert job.summary_file.is_file()
    assert not list(job.transcript_dir.glob("*.tmp"))


def test_get_returns_the_full_document(repository: FileSystemTranscriptionRepository) -> None:
    repository.save(make_transcription("abc123"))

    loaded = repository.get("abc123")

    assert loaded.id == "abc123"
    assert loaded.title == "Clase 03 - Redes neuronales"
    assert len(loaded.segments) == 3
    assert loaded.segments[2].speaker_role is SpeakerRole.OTHER
    assert loaded.diarization.dominant_speaker == "SPEAKER_00"
    assert loaded.has_professor_view is True


def test_exists(repository: FileSystemTranscriptionRepository) -> None:
    assert repository.exists("abc123") is False
    repository.save(make_transcription("abc123"))
    assert repository.exists("abc123") is True
    assert repository.exists("../etc") is False


def test_missing_document_raises(repository: FileSystemTranscriptionRepository) -> None:
    with pytest.raises(TranscriptionNotFoundError):
        repository.get("no-existe")


@pytest.mark.parametrize("bad_id", ["../abc", "a/b", "", "C:\\x"])
def test_invalid_ids_are_rejected_before_touching_disk(
    repository: FileSystemTranscriptionRepository, bad_id: str
) -> None:
    with pytest.raises(InvalidJobIdError):
        repository.get(bad_id)


# -- list ----------------------------------------------------------------------


def test_list_is_newest_first(repository: FileSystemTranscriptionRepository) -> None:
    base = datetime(2026, 9, 1, tzinfo=UTC)
    repository.save(make_transcription("old1", created_at=base))
    repository.save(make_transcription("new1", created_at=base + timedelta(days=9)))
    repository.save(make_transcription("mid1", created_at=base + timedelta(days=4)))

    assert [s.id for s in repository.list()] == ["new1", "mid1", "old1"]


def test_list_orders_by_the_date_of_the_class_not_the_upload(
    repository: FileSystemTranscriptionRepository,
) -> None:
    """Una clase antigua subida hoy no debe aparecer la primera."""
    base = datetime(2026, 9, 1, tzinfo=UTC)
    repository.save(
        make_transcription("uploaded-today", created_at=base + timedelta(days=10), recorded_at=base)
    )
    repository.save(
        make_transcription(
            "mid",
            created_at=base + timedelta(days=9),
            recorded_at=base + timedelta(days=5),
        )
    )
    # Sin fecha de grabacion (documento antiguo): cuenta la fecha de subida.
    repository.save(make_transcription("no-date", created_at=base + timedelta(days=8)))

    assert [s.id for s in repository.list()] == ["no-date", "mid", "uploaded-today"]


def test_same_class_date_breaks_ties_by_upload_time(
    repository: FileSystemTranscriptionRepository,
) -> None:
    day = datetime(2026, 9, 10, tzinfo=UTC)
    repository.save(make_transcription("first", created_at=day, recorded_at=day))
    repository.save(
        make_transcription("second", created_at=day + timedelta(hours=2), recorded_at=day)
    )

    assert [s.id for s in repository.list()] == ["second", "first"]


def test_summary_carries_the_date_of_the_class(
    repository: FileSystemTranscriptionRepository,
) -> None:
    recorded = datetime(2026, 9, 3, 8, 15, tzinfo=UTC)
    repository.save(make_transcription("abc123", recorded_at=recorded))

    summary = repository.list()[0]

    assert summary.recorded_at == recorded
    assert summary.recorded_at_source is RecordedAtSource.AUDIO_METADATA
    assert summary.sort_timestamp == recorded


def test_summary_written_before_recorded_at_existed_still_loads(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    repository.save(make_transcription("abc123"))
    summary_file = paths.for_job("abc123").summary_file
    stale = json.loads(summary_file.read_text(encoding="utf-8"))
    del stale["recorded_at"], stale["recorded_at_source"]
    summary_file.write_text(json.dumps(stale), encoding="utf-8")

    summary = repository.list()[0]

    assert summary.recorded_at is None
    assert summary.sort_timestamp == summary.created_at


def test_list_summaries_carry_library_fields(repository: FileSystemTranscriptionRepository) -> None:
    repository.save(make_transcription("abc123"))

    summary = repository.list()[0]

    assert summary.title == "Clase 03 - Redes neuronales"
    assert summary.original_filename == "clase03.m4a"
    assert summary.subject == "machine_learning"
    assert summary.duration_seconds == 5362.0
    assert summary.speaker_count == 4
    assert summary.dominant_speaker == "SPEAKER_00"
    assert summary.dominant_speaker_confident is True
    assert summary.transcription_status is TranscriptionStatus.TRANSCRIBED
    assert summary.version_count == 1
    assert summary.inbox is False
    assert summary.model == "large-v3"


def test_persists_across_repository_instances(settings: Settings, paths: StoragePaths) -> None:
    """Simula cerrar FastAPI y volver a arrancar: se reconstruye desde disco."""
    FileSystemTranscriptionRepository(settings, paths=paths).save(make_transcription("abc123"))

    fresh = FileSystemTranscriptionRepository(settings, paths=paths)

    assert [s.id for s in fresh.list()] == ["abc123"]
    assert fresh.get("abc123").title == "Clase 03 - Redes neuronales"


def test_list_regenerates_a_missing_summary(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    repository.save(make_transcription("abc123"))
    paths.for_job("abc123").summary_file.unlink()

    summaries = repository.list()

    assert [s.id for s in summaries] == ["abc123"]
    assert paths.for_job("abc123").summary_file.is_file()


def test_list_skips_unreadable_documents_without_deleting_them(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    repository.save(make_transcription("good1"))
    broken = paths.for_job("broken1")
    broken.transcript_dir.mkdir(parents=True)
    broken.transcript_file.write_text("{esto no es json", encoding="utf-8")

    summaries = repository.list()

    assert [s.id for s in summaries] == ["good1"]
    assert broken.transcript_file.is_file()  # nunca se borra


def test_list_ignores_foreign_entries(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    (paths.transcripts_root / "notas del profesor").mkdir()
    (paths.transcripts_root / "README.txt").write_text("x", encoding="utf-8")

    assert repository.list() == []


# -- Migracion del layout anterior ------------------------------------------------


def _write_legacy(paths: StoragePaths, transcription_id: str) -> Path:
    """Documento como los que escribia la version anterior (`<id>.json`)."""
    legacy = paths.transcripts_root / f"{transcription_id}.json"
    legacy.write_text(
        json.dumps(
            {
                "id": transcription_id,
                "filename": "original.mp3",
                "duration_seconds": 5920.2,
                "created_at": "2026-09-10T19:08:27.165299Z",
                "started_at": None,
                "completed_at": "2026-09-10T19:08:27.213513Z",
                "detected_language": "es",
                "language_probability": 0.97,
                "subject": None,
                "lecture": None,
                "segments": [
                    {"index": 0, "start": 0.0, "end": 5.0, "text": "Tambien contaremos cosas."}
                ],
                "metadata": {
                    "engine": "faster-whisper",
                    "model": "large-v3",
                    "requested_device": "auto",
                    "device": "cuda",
                    "compute_type": "float16",
                    "gpu_name": "NVIDIA GeForce RTX 5060 Laptop GPU",
                    "processing_seconds": 977.551,
                },
            }
        ),
        encoding="utf-8",
    )
    return legacy


def test_legacy_documents_are_migrated_not_deleted(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    legacy = _write_legacy(paths, "legacy1")

    summaries = repository.list()

    job = paths.for_job("legacy1")
    assert [s.id for s in summaries] == ["legacy1"]
    assert job.transcript_file.is_file()
    assert not legacy.exists()  # movido, no copiado ni borrado
    loaded = repository.get("legacy1")
    assert loaded.title == "original"  # derivado del nombre; no habia titulo
    assert loaded.diarization.status is DiarizationStatus.DISABLED
    assert loaded.has_professor_view is False
    assert len(loaded.segments) == 1


def test_legacy_document_can_be_fetched_directly(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    _write_legacy(paths, "legacy2")

    assert repository.exists("legacy2") is True
    assert repository.get("legacy2").metadata.model == "large-v3"


def test_migration_never_overwrites_an_existing_document(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    repository.save(make_transcription("dup1", title="Nueva"))
    legacy = _write_legacy(paths, "dup1")

    repository.list()

    assert legacy.exists()  # se conservan ambos
    assert repository.get("dup1").title == "Nueva"


# -- Audio ------------------------------------------------------------------------


def test_audio_path_resolves_inside_audio_dir(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    job = paths.create_job_dirs("abc123")
    (job.audio_dir / "original.m4a").write_bytes(b"audio")

    resolved = repository.audio_path("abc123")

    assert resolved is not None
    assert resolved.name == "original.m4a"
    assert resolved.is_relative_to(paths.audio_root.resolve())


def test_audio_path_is_none_when_missing(repository: FileSystemTranscriptionRepository) -> None:
    assert repository.audio_path("abc123") is None


def test_audio_path_rejects_files_outside_audio_dir(
    repository: FileSystemTranscriptionRepository,
    paths: StoragePaths,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Aunque la resolucion interna apuntara fuera (symlink), no se sirve."""
    outsider = tmp_path / "secreto.mp3"
    outsider.write_bytes(b"no servir")
    from app.services.storage import paths as paths_module

    monkeypatch.setattr(paths_module.JobPaths, "find_original_audio", lambda self: outsider)

    assert repository.audio_path("abc123") is None


def test_audio_path_rejects_invalid_ids(repository: FileSystemTranscriptionRepository) -> None:
    with pytest.raises(InvalidJobIdError):
        repository.audio_path("../../etc/passwd")


def test_legacy_document_gets_audio_info_from_disk(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    """El layout antiguo no guardaba `audio`; si la grabacion existe se completa al leer."""
    _write_legacy(paths, "legacy3")
    job = paths.create_job_dirs("legacy3")
    (job.audio_dir / "original.mp3").write_bytes(b"x" * 1234)

    loaded = repository.get("legacy3")

    assert loaded.audio is not None
    assert loaded.audio.filename == "original.mp3"
    assert loaded.audio.media_type == "audio/mpeg"
    assert loaded.audio.size_bytes == 1234
    assert loaded.audio.duration_seconds == loaded.duration_seconds
    # No se reescribe el documento por ello.
    assert '"audio"' not in job.transcript_file.read_text(encoding="utf-8")


def test_legacy_document_without_audio_file_keeps_audio_none(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    _write_legacy(paths, "legacy4")

    assert repository.get("legacy4").audio is None


# -- Fichas (recording.json) ------------------------------------------------------


def _seed_card(paths: StoragePaths, repository: FileSystemTranscriptionRepository, **kw):
    recording = Recording(**{"original_filename": "suelta.mp3", **kw})
    job = paths.create_job_dirs(recording.id)
    (job.audio_dir / "original.mp3").write_bytes(b"grabacion")
    repository.save_recording(recording)
    return recording


def test_save_recording_writes_the_card_next_to_the_audio(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    recording = _seed_card(paths, repository, id="rec1", title="Suelta", subject="redes")

    card = json.loads(paths.for_job("rec1").recording_file.read_text(encoding="utf-8"))
    assert card["id"] == "rec1"
    assert card["title"] == "Suelta"
    assert card["origin"]["operation"] == "upload"
    loaded = repository.get_recording("rec1")
    assert loaded.title == recording.title
    assert loaded.subject == "redes"
    assert loaded.audio is not None and loaded.audio.filename == "original.mp3"  # desde disco
    assert repository.exists("rec1") is True
    assert repository.has_card("rec1") is True
    assert repository.has_transcription("rec1") is False


def test_get_recording_is_derived_for_legacy_classes_without_writing(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    repository.save(make_transcription("abc123", recorded_at=datetime(2026, 9, 3, tzinfo=UTC)))
    job = paths.create_job_dirs("abc123")
    (job.audio_dir / "original.m4a").write_bytes(b"x" * 10)

    recording = repository.get_recording("abc123")
    repository.list()

    assert recording.id == "abc123"
    assert recording.title == "Clase 03 - Redes neuronales"
    assert recording.subject == "machine_learning"
    assert recording.recorded_at == datetime(2026, 9, 3, tzinfo=UTC)
    assert recording.audio is not None and recording.audio.media_type == "audio/mp4"
    assert recording.inbox is False
    assert not job.recording_file.exists()  # leer nunca escribe la ficha
    assert repository.has_card("abc123") is False


def test_list_includes_untranscribed_classes_and_excludes_the_inbox_by_default(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    repository.save(make_transcription("abc123"))
    _seed_card(paths, repository, id="solo1", title="Sin transcribir", subject="redes")
    _seed_card(paths, repository, id="inbox1", inbox=True)

    summaries = repository.list()

    by_id = {s.id: s for s in summaries}
    assert set(by_id) == {"abc123", "solo1"}
    assert by_id["solo1"].transcription_status is TranscriptionStatus.UNTRANSCRIBED
    assert by_id["solo1"].version_count == 0
    assert by_id["solo1"].model is None
    assert by_id["abc123"].transcription_status is TranscriptionStatus.TRANSCRIBED
    assert [s.id for s in repository.list(inbox=True)] == ["inbox1"]
    assert {s.id for s in repository.list(inbox=None)} == {"abc123", "solo1", "inbox1"}


def test_card_duration_comes_from_the_audio_info(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    _seed_card(
        paths,
        repository,
        id="solo1",
        audio=AudioInfo(filename="original.mp3", media_type="audio/mpeg", duration_seconds=120.5),
    )

    assert repository.list()[0].duration_seconds == 120.5


def test_get_distinguishes_missing_transcription_from_missing_class(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    _seed_card(paths, repository, id="solo1")

    with pytest.raises(TranscriptionMissingError):
        repository.get("solo1")
    with pytest.raises(TranscriptionNotFoundError):
        repository.get("nope1")
    with pytest.raises(TranscriptionNotFoundError):
        repository.get_recording("nope1")


def test_card_wins_over_the_transcription_for_class_data(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    repository.save(make_transcription("abc123", title="Del documento"))
    repository.save_recording(
        Recording(id="abc123", original_filename="clase03.m4a", title="De la ficha", subject=None)
    )

    assert repository.get_recording("abc123").title == "De la ficha"
    assert repository.list()[0].title == "De la ficha"
    assert repository.list()[0].subject is None
    assert repository.list()[0].segment_count == 3  # lo de la transcripcion sigue ahi


def test_a_corrupt_card_falls_back_to_the_transcription(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    repository.save(make_transcription("abc123"))
    job = paths.create_job_dirs("abc123")
    job.recording_file.write_text("esto no es json", encoding="utf-8")

    assert repository.get_recording("abc123").title == "Clase 03 - Redes neuronales"
    assert [s.id for s in repository.list()] == ["abc123"]
    assert job.recording_file.read_text(encoding="utf-8") == "esto no es json"  # intacta


# -- Versiones ----------------------------------------------------------------------


def test_save_assigns_a_version_id_to_documents_without_one(
    repository: FileSystemTranscriptionRepository,
) -> None:
    document = make_transcription("abc123")
    assert document.version_id is None

    repository.save(document)

    assert document.version_id is not None
    assert repository.get("abc123").version_id == document.version_id
    versions = repository.versions("abc123")
    assert [(v.version_id, v.active, v.model) for v in versions] == [
        (document.version_id, True, "large-v3")
    ]


def test_save_version_archives_the_previous_active_document(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    first = make_transcription("abc123", title="Primera")
    repository.save(first)
    second = make_transcription("abc123", title="Segunda")
    second.metadata.model = "small"

    version_id = repository.save_version(second)

    assert version_id == second.version_id
    assert repository.get("abc123").title == "Segunda"
    job = paths.for_job("abc123")
    archived = job.version_dir(first.version_id or "")
    assert (archived / "transcription.json").is_file()
    assert (archived / "summary.json").is_file()
    assert json.loads((archived / "summary.json").read_text(encoding="utf-8"))["title"] == "Primera"
    assert repository.get_version("abc123", first.version_id or "").title == "Primera"
    assert repository.get_version("abc123", version_id).title == "Segunda"
    assert [(v.active, v.model) for v in repository.versions("abc123")] == [
        (True, "small"),
        (False, "large-v3"),
    ]
    assert repository.list()[0].version_count == 2


def test_activate_version_swaps_the_documents(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    first = make_transcription("abc123", title="Primera")
    repository.save(first)
    second = make_transcription("abc123", title="Segunda")
    repository.save_version(second)

    activated = repository.activate_version("abc123", first.version_id or "")

    assert activated.title == "Primera"
    assert repository.get("abc123").version_id == first.version_id
    job = paths.for_job("abc123")
    assert not job.version_dir(first.version_id or "").exists()
    assert (job.version_dir(second.version_id or "") / "transcription.json").is_file()
    assert json.loads(job.summary_file.read_text(encoding="utf-8"))["title"] == "Primera"
    # Activar la que ya esta activa no cambia nada.
    assert repository.activate_version("abc123", first.version_id or "").title == "Primera"
    with pytest.raises(VersionNotFoundError):
        repository.activate_version("abc123", "nope1")
    with pytest.raises(VersionNotFoundError):
        repository.get_version("abc123", "nope1")


def test_legacy_active_document_is_listed_with_the_legacy_version_id(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    _write_legacy(paths, "legacy5")

    versions = repository.versions("legacy5")

    assert [(v.version_id, v.active) for v in versions] == [(LEGACY_VERSION_ID, True)]
    assert repository.get_version("legacy5", LEGACY_VERSION_ID).metadata.model == "large-v3"


def test_retranscribing_a_legacy_document_gives_it_a_version_id(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    _write_legacy(paths, "legacy6")
    repository.list()  # migra

    repository.save_version(make_transcription("legacy6", title="Nueva"))

    versions = repository.versions("legacy6")
    assert len(versions) == 2
    archived = next(v for v in versions if not v.active)
    assert archived.version_id != LEGACY_VERSION_ID
    assert (
        repository.get_version("legacy6", archived.version_id)
        .segments[0]
        .text.startswith("Tambien")
    )


def test_class_with_only_archived_versions_is_still_a_library_entry(
    repository: FileSystemTranscriptionRepository, paths: StoragePaths
) -> None:
    """El proceso murio entre archivar la activa y escribir la nueva."""
    first = make_transcription("abc123", title="Unica")
    repository.save(first)
    job = paths.for_job("abc123")
    archived = job.version_dir("v1")
    archived.mkdir(parents=True)
    job.transcript_file.replace(archived / "transcription.json")
    job.summary_file.unlink()

    summaries = repository.list()

    assert [s.id for s in summaries] == ["abc123"]
    assert summaries[0].transcription_status is TranscriptionStatus.UNTRANSCRIBED
    assert summaries[0].version_count == 1
    assert summaries[0].title == "Unica"
    assert repository.exists("abc123") is True
    with pytest.raises(TranscriptionMissingError):
        repository.get("abc123")
    assert repository.activate_version("abc123", "v1").title == "Unica"
