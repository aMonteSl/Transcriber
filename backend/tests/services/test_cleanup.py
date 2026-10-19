"""Tests de la limpieza de trabajos y de la limpieza de arranque."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import Settings
from app.services.storage.cleanup import CleanupService
from app.services.storage.paths import StoragePaths


@pytest.fixture
def paths(settings: Settings) -> StoragePaths:
    settings.ensure_directories()
    return StoragePaths(settings)


@pytest.fixture
def cleanup(settings: Settings, paths: StoragePaths) -> CleanupService:
    return CleanupService(settings, paths=paths)


def _seed_job(
    paths: StoragePaths, job_id: str, *, transcript: bool = False, exports: bool = False
) -> None:
    job = paths.create_job_dirs(job_id)
    (job.audio_dir / "original.m4a").write_bytes(b"audio")
    (job.temp_dir / "normalized.wav").write_bytes(b"wav")
    if transcript:
        job.transcript_dir.mkdir(parents=True, exist_ok=True)
        job.transcript_file.write_text(f'{{"id": "{job_id}"}}', encoding="utf-8")
        if exports:
            (job.transcript_dir / "professor.md").write_text("# clase", encoding="utf-8")
            job.summary_file.write_text("{}", encoding="utf-8")


# -- Limpieza de un trabajo --------------------------------------------------


def test_completed_job_keeps_audio_document_and_exports(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    _seed_job(paths, "job1", transcript=True, exports=True)

    cleanup.cleanup_job("job1", failed=False)

    job = paths.for_job("job1")
    assert not job.temp_dir.exists()  # los temporales siempre se van
    assert job.audio_dir.exists()  # la grabacion es parte de la biblioteca
    assert job.transcript_file.exists()
    assert (job.transcript_dir / "professor.md").exists()


def test_failed_job_leaves_nothing_behind(cleanup: CleanupService, paths: StoragePaths) -> None:
    """Un trabajo tiene id propio: al fallar solo quedan sus temporales y restos sin ficha."""
    _seed_job(paths, "job2")  # sin ficha ni transcripcion: no es una clase
    (paths.transcripts_root / "job2.json.tmp").write_text("{parcial", encoding="utf-8")

    report = cleanup.cleanup_job("job2", failed=True)

    job = paths.for_job("job2")
    assert not job.temp_dir.exists()
    assert not job.audio_dir.exists()
    assert not job.transcript_dir.exists()
    assert not (paths.transcripts_root / "job2.json.tmp").exists()
    assert report.total >= 3


def test_failed_job_discards_its_unconfirmed_products(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    """Los productos a medio confirmar (sin `recording.json`) desaparecen con el trabajo."""
    _seed_job(paths, "edit1")
    product = paths.create_job_dirs("prod1")
    (product.audio_dir / "original.m4a").write_bytes(b"parte")
    product.transcript_dir.mkdir(parents=True)
    (product.transcript_dir / "full.md").write_text("# parcial", encoding="utf-8")

    cleanup.cleanup_job("edit1", failed=True, product_ids=["prod1"])

    assert not product.audio_dir.exists()
    assert not product.transcript_dir.exists()
    assert not paths.for_job("edit1").temp_dir.exists()


def test_failed_job_never_deletes_a_library_entry(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    """Ni por su id ni como producto: una clase con ficha o transcripcion es intocable."""
    _seed_job(paths, "clase1", transcript=True, exports=True)
    carded = paths.create_job_dirs("clase2")
    (carded.audio_dir / "original.mp3").write_bytes(b"grabacion")
    carded.recording_file.write_text('{"id": "clase2"}', encoding="utf-8")

    cleanup.cleanup_job("clase1", failed=True, product_ids=["clase2"])
    cleanup.cleanup_job("clase2", failed=True, product_ids=["clase1"])

    assert (paths.for_job("clase1").audio_dir / "original.m4a").is_file()
    assert paths.for_job("clase1").transcript_file.is_file()
    assert (paths.for_job("clase1").transcript_dir / "professor.md").is_file()
    assert (carded.audio_dir / "original.mp3").is_file()
    assert carded.recording_file.is_file()
    assert not paths.for_job("clase1").temp_dir.exists()  # los temporales si se van


def test_discard_recording_removes_an_unconfirmed_id(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    _seed_job(paths, "subida1")
    job = paths.for_job("subida1")
    job.transcript_dir.mkdir(parents=True)

    assert cleanup.discard_recording("subida1") is True

    assert not job.audio_dir.exists()
    assert not job.temp_dir.exists()
    assert not job.transcript_dir.exists()


def test_discard_recording_refuses_a_library_entry(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    _seed_job(paths, "clase1", transcript=True)
    carded = paths.create_job_dirs("clase2")
    (carded.audio_dir / "original.mp3").write_bytes(b"grabacion")
    carded.recording_file.write_text("{}", encoding="utf-8")

    cleanup.discard_recording("clase1")
    cleanup.discard_recording("clase2")

    assert (paths.for_job("clase1").audio_dir / "original.m4a").is_file()
    assert paths.for_job("clase1").transcript_file.is_file()
    assert carded.recording_file.is_file()


def test_discard_recording_ignores_invalid_ids(cleanup: CleanupService, tmp_path: Path) -> None:
    outsider = tmp_path / "documentos"
    outsider.mkdir()
    (outsider / "importante.txt").write_text("no borrar", encoding="utf-8")

    assert cleanup.discard_recording("../documentos") is False
    assert (outsider / "importante.txt").exists()


def test_startup_cleanup_never_touches_the_trash(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    """Una entrada de la papelera se parece a un trabajo huerfano: no lo es."""
    entry = paths.for_trash_entry("entry1")
    (entry / "audio").mkdir(parents=True)
    (entry / "audio" / "original.m4a").write_bytes(b"audio")
    (entry / "transcripts").mkdir()
    (entry / "transcripts" / "transcription.json").write_text("{}", encoding="utf-8")
    (entry / "transcripts" / "full.md.tmp").write_text("parcial", encoding="utf-8")
    (entry / "manifest.json").write_text("{}", encoding="utf-8")

    cleanup.cleanup_orphans()

    assert (entry / "audio" / "original.m4a").exists()
    assert (entry / "transcripts" / "transcription.json").exists()
    assert (entry / "transcripts" / "full.md.tmp").exists()
    assert (entry / "manifest.json").exists()


def test_startup_cleanup_never_touches_subjects(
    cleanup: CleanupService, paths: StoragePaths, settings: Settings
) -> None:
    (settings.subjects_dir / "nueva").mkdir()
    (settings.subjects_dir / "nueva" / "config.yaml").write_text("name: Nueva", encoding="utf-8")

    cleanup.cleanup_orphans()

    assert (settings.subjects_dir / "test_subject" / "vocabulary.txt").exists()
    assert (settings.subjects_dir / "nueva" / "config.yaml").exists()


def test_cleanup_does_not_touch_other_jobs(cleanup: CleanupService, paths: StoragePaths) -> None:
    _seed_job(paths, "job3")
    _seed_job(paths, "job4", transcript=True)

    cleanup.cleanup_job("job3", failed=True)

    other = paths.for_job("job4")
    assert other.audio_dir.exists()
    assert other.transcript_file.exists()


def test_cleanup_ignores_invalid_job_ids(cleanup: CleanupService, tmp_path: Path) -> None:
    outsider = tmp_path / "documentos"
    outsider.mkdir()
    (outsider / "importante.txt").write_text("no borrar", encoding="utf-8")

    report = cleanup.cleanup_job("../documentos", failed=True)

    assert report.total == 0
    assert (outsider / "importante.txt").exists()


def test_completed_job_can_discard_audio_by_policy(settings: Settings, paths: StoragePaths) -> None:
    service = CleanupService(
        settings.model_copy(update={"keep_original_audio": False}), paths=paths
    )
    _seed_job(paths, "job5", transcript=True)

    service.cleanup_job("job5", failed=False)

    assert not paths.for_job("job5").audio_dir.exists()
    assert paths.for_job("job5").transcript_file.exists()


# -- Limpieza de arranque ----------------------------------------------------


def test_startup_cleanup_empties_the_temp_directory(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    _seed_job(paths, "viejo1")
    _seed_job(paths, "viejo2")
    (paths.temp_root / "suelto.wav").write_bytes(b"resto")

    report = cleanup.cleanup_orphans()

    # Lo unico que puede quedar es la cuarentena de las grabaciones huerfanas.
    assert [p.name for p in paths.temp_root.iterdir()] == ["orphans"]
    assert not (paths.temp_root / "suelto.wav").exists()
    assert report.temp_dirs == 2
    assert report.partial_files >= 1


def test_startup_cleanup_quarantines_audio_of_unfinished_jobs(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    """El audio huerfano sale de la biblioteca pero sobrevive un arranque mas."""
    _seed_job(paths, "interrumpido", transcript=False)

    report = cleanup.cleanup_orphans()

    assert not paths.for_job("interrumpido").audio_dir.exists()
    quarantined = paths.temp_root / "orphans" / "interrumpido" / "original.m4a"
    assert quarantined.is_file()
    assert report.audio_dirs == 1


def test_quarantined_audio_is_purged_on_the_next_startup(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    _seed_job(paths, "interrumpido", transcript=False)
    cleanup.cleanup_orphans()

    cleanup.cleanup_orphans()  # siguiente arranque

    assert not (paths.temp_root / "orphans").exists()
    assert list(paths.temp_root.iterdir()) == []


def test_quarantine_never_touches_a_completed_class_after_a_layout_change(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    """Escenario real: reinicio con la transcripcion aun en el layout antiguo."""
    job = paths.create_job_dirs("clase1")
    (job.audio_dir / "original.mp3").write_bytes(b"grabacion real")
    job.legacy_transcript_file.write_text('{"id": "clase1"}', encoding="utf-8")

    cleanup.cleanup_orphans()

    assert (job.audio_dir / "original.mp3").is_file()
    assert not (paths.temp_root / "orphans").exists()


def test_startup_cleanup_keeps_completed_transcriptions_intact(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    _seed_job(paths, "terminado", transcript=True, exports=True)

    cleanup.cleanup_orphans()

    job = paths.for_job("terminado")
    assert job.audio_dir.exists()
    assert job.transcript_file.exists()
    assert (job.transcript_dir / "professor.md").exists()
    assert job.summary_file.exists()


def test_startup_cleanup_keeps_recordings_with_a_card(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    """Una clase sin transcribir (bandeja o producto confirmado) es de la biblioteca."""
    job = paths.create_job_dirs("sintranscribir")
    (job.audio_dir / "original.mp3").write_bytes(b"grabacion")
    job.recording_file.write_text('{"id": "sintranscribir"}', encoding="utf-8")
    job.waveform_file.write_text("{}", encoding="utf-8")

    report = cleanup.cleanup_orphans()

    assert (job.audio_dir / "original.mp3").is_file()
    assert job.recording_file.is_file()
    assert job.waveform_file.is_file()
    assert not (paths.temp_root / "orphans").exists()
    assert report.audio_dirs == 0


def test_startup_cleanup_keeps_classes_whose_only_transcription_is_a_version(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    """Si el proceso muere entre bajar la activa a `versions/` y subir la nueva."""
    job = paths.create_job_dirs("versionada")
    (job.audio_dir / "original.mp3").write_bytes(b"grabacion")
    version = job.version_dir("v1")
    version.mkdir(parents=True)
    (version / "transcription.json").write_text('{"id": "versionada"}', encoding="utf-8")
    (job.transcript_dir / "summary.json.tmp").write_text("{", encoding="utf-8")

    report = cleanup.cleanup_orphans()

    assert (version / "transcription.json").is_file()
    assert (job.audio_dir / "original.mp3").is_file()
    assert not (job.transcript_dir / "summary.json.tmp").exists()
    assert report.transcript_dirs == 0
    assert report.audio_dirs == 0


def test_startup_cleanup_never_parses_the_card_to_decide(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    job = paths.create_job_dirs("rara2")
    (job.audio_dir / "original.mp3").write_bytes(b"grabacion")
    job.recording_file.write_text("esto no es json", encoding="utf-8")

    cleanup.cleanup_orphans()

    assert (job.audio_dir / "original.mp3").is_file()
    assert job.recording_file.is_file()


def test_startup_cleanup_keeps_legacy_documents_and_their_audio(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    """Layout anterior (`<id>.json` suelto): se migra despues, nunca se borra."""
    job = paths.create_job_dirs("legacy1")
    (job.audio_dir / "original.mp3").write_bytes(b"audio")
    job.legacy_transcript_file.write_text('{"id": "legacy1"}', encoding="utf-8")

    cleanup.cleanup_orphans()

    assert job.legacy_transcript_file.exists()
    assert job.audio_dir.exists()


def test_startup_cleanup_removes_transcript_dirs_without_document(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    """El proceso murio entre crear la carpeta y escribir transcription.json."""
    job = paths.for_job("amedias")
    job.transcript_dir.mkdir(parents=True)
    (job.transcript_dir / "transcription.json.tmp").write_text("{", encoding="utf-8")
    (job.transcript_dir / "full.md").write_text("# parcial", encoding="utf-8")

    report = cleanup.cleanup_orphans()

    assert not job.transcript_dir.exists()
    assert report.transcript_dirs == 1


def test_startup_cleanup_removes_partials_inside_a_completed_dir(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    _seed_job(paths, "terminado2", transcript=True)
    job = paths.for_job("terminado2")
    (job.transcript_dir / "summary.json.tmp").write_text("{", encoding="utf-8")

    report = cleanup.cleanup_orphans()

    assert job.transcript_file.exists()
    assert not (job.transcript_dir / "summary.json.tmp").exists()
    assert report.partial_files == 1


def test_startup_cleanup_never_parses_documents_to_decide(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    """Un documento ilegible no es un documento borrable."""
    job = paths.create_job_dirs("raro1")
    (job.audio_dir / "original.m4a").write_bytes(b"audio")
    job.transcript_dir.mkdir(parents=True)
    job.transcript_file.write_text("esto no es json", encoding="utf-8")

    cleanup.cleanup_orphans()

    assert job.transcript_file.exists()
    assert job.audio_dir.exists()


def test_startup_cleanup_keeps_gitkeep_and_foreign_files(
    cleanup: CleanupService, paths: StoragePaths
) -> None:
    (paths.temp_root / ".gitkeep").write_text("", encoding="utf-8")
    foreign = paths.audio_root / "carpeta con espacios"
    foreign.mkdir()
    (foreign / "clase.mp3").write_bytes(b"audio")
    (paths.audio_root / "Segunda_clase.mp3").write_bytes(b"suelto")

    cleanup.cleanup_orphans()

    assert (paths.temp_root / ".gitkeep").exists()
    assert (foreign / "clase.mp3").exists()
    assert (paths.audio_root / "Segunda_clase.mp3").exists()


def test_startup_cleanup_is_safe_on_empty_directories(cleanup: CleanupService) -> None:
    assert cleanup.cleanup_orphans().total == 0
