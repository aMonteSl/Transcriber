"""Tests del orquestador de trabajos.

Se usan motores falsos (transcripcion y diarizacion): no hace falta descargar
ningun modelo para comprobar el progreso, las etapas, la asignacion de
hablantes, la persistencia en la biblioteca y la limpieza.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.exceptions import AudioProcessingError, TranscriptionError
from app.models.diarization import DiarizationStatus, SpeechTurn
from app.models.job import JobStage, JobStatus
from app.models.media import MediaInfo, PreparedAudio
from app.models.recording import Recording, TranscriptionStatus
from app.models.transcription import (
    RecordedAtSource,
    Transcription,
    TranscriptionMetadata,
    TranscriptionSegment,
)
from app.services.diarization.assignment import SpeakerAssigner
from app.services.diarization.base import DiarizationService
from app.services.diarization.dominant import DominantSpeakerDetector
from app.services.export.service import ExportService
from app.services.hardware.lifecycle import ModelLifecycle
from app.services.jobs.registry import InMemoryJobRegistry
from app.services.jobs.transcription_workflow import TranscriptionWorkflow
from app.services.library.repository import FileSystemTranscriptionRepository
from app.services.postprocessing.pipeline import PostProcessingPipeline
from app.services.storage.cleanup import CleanupService
from app.services.storage.paths import StoragePaths
from app.services.subjects.repository import SubjectRepository
from app.services.transcription.base import (
    ProgressCallback,
    TranscriptionOptions,
    TranscriptionProgress,
    TranscriptionService,
)
from tests.conftest import AUDIO_DURATION, FakeDiarizationService
from tests.services.test_library_repository import make_transcription

RECORDING_ID = "clase1"


class FakeAudioService:
    """Sustituye a FFmpeg: genera el WAV "normalizado" copiando bytes."""

    def __init__(
        self,
        paths: StoragePaths,
        *,
        fail: Exception | None = None,
        tags: dict[str, str] | None = None,
    ) -> None:
        self._paths = paths
        self._fail = fail
        self._tags = tags or {}

    def inspect(self, path: Path) -> MediaInfo:
        if self._fail is not None:
            raise self._fail
        return MediaInfo(
            path=path,
            duration_seconds=AUDIO_DURATION,
            has_audio_stream=True,
            size_bytes=path.stat().st_size if path.exists() else 0,
            tags=dict(self._tags),
        )

    def prepare_for_transcription(self, job_id: str, path: Path) -> PreparedAudio:
        paths = self._paths.create_job_dirs(job_id)
        paths.normalized_audio.write_bytes(b"RIFF-fake-wav")
        return PreparedAudio(
            path=paths.normalized_audio,
            source_info=self.inspect(path),
            sample_rate=16_000,
            channels=1,
        )

    @contextmanager
    def prepared_audio(self, job_id: str, path: Path):
        prepared = self.prepare_for_transcription(job_id, path)
        try:
            yield prepared
        finally:
            prepared.path.unlink(missing_ok=True)


class FakeTranscriptionService(TranscriptionService):
    """Motor falso que emite progreso segmento a segmento."""

    engine_name = "fake-engine"

    def __init__(
        self,
        *,
        segments: int = 10,
        fail_at: int | None = None,
        events: list[str] | None = None,
    ) -> None:
        self._segments = segments
        self._fail_at = fail_at
        self.received_options: TranscriptionOptions | None = None
        self.events = events if events is not None else []

    def is_available(self) -> bool:
        return True

    def describe(self) -> dict[str, object]:
        return {
            "engine": self.engine_name,
            "available": True,
            "model": "fake-model",
            "requested_device": "auto",
            "resolved_device": "cuda",
            "compute_type": "float16",
            "gpu": None,
        }

    def transcribe(
        self,
        audio: PreparedAudio,
        options: TranscriptionOptions | None = None,
        progress: ProgressCallback | None = None,
    ) -> Transcription:
        self.events.append("transcribe")
        self.received_options = options
        step = AUDIO_DURATION / self._segments
        segments: list[TranscriptionSegment] = []

        for index in range(self._segments):
            if self._fail_at is not None and index == self._fail_at:
                raise TranscriptionError("El motor de transcripcion fallo.", detail="cuda oom")
            end = round(step * (index + 1), 3)
            segments.append(
                TranscriptionSegment(
                    index=index, start=round(step * index, 3), end=end, text=f"segmento {index}"
                )
            )
            if progress is not None:
                progress(
                    TranscriptionProgress(
                        processed_seconds=end, total_seconds=AUDIO_DURATION, segments=len(segments)
                    )
                )

        model = (options.model if options and options.model else None) or "fake-model"
        return Transcription(
            filename="normalized.wav",
            duration_seconds=AUDIO_DURATION,
            detected_language="es",
            segments=segments,
            metadata=TranscriptionMetadata(
                engine=self.engine_name,
                model=model,
                requested_device="auto",
                device="cuda",
                compute_type="float16",
                gpu_name="NVIDIA GeForce RTX 5060 Laptop GPU",
                processing_seconds=1.5,
            ),
        )


@pytest.fixture
def paths(settings: Settings) -> StoragePaths:
    settings.ensure_directories()
    return StoragePaths(settings)


class Harness:
    """Orquestador con todos los colaboradores falsos y accesibles."""

    def __init__(
        self,
        settings: Settings,
        paths: StoragePaths,
        *,
        engine: FakeTranscriptionService | None = None,
        diarizer: DiarizationService | None = None,
        audio: FakeAudioService | None = None,
    ) -> None:
        self.settings = settings
        self.paths = paths
        self.events: list[str] = []
        self.engine = engine or FakeTranscriptionService(events=self.events)
        self.engine.events = self.events
        self.diarizer = diarizer if diarizer is not None else FakeDiarizationService()
        if isinstance(self.diarizer, FakeDiarizationService):
            self.diarizer.events = self.events
        self.registry = InMemoryJobRegistry()
        self.repository = FileSystemTranscriptionRepository(settings, paths=paths)
        self.recording_id = RECORDING_ID
        self.workflow = TranscriptionWorkflow(
            settings,
            audio_service=audio or FakeAudioService(paths),  # type: ignore[arg-type]
            transcription_service=self.engine,
            diarization_service=self.diarizer,
            dominant_detector=DominantSpeakerDetector(min_share=0.5, min_margin=0.2),
            speaker_assigner=SpeakerAssigner(tolerance_seconds=0.5),
            postprocessing=PostProcessingPipeline(),
            subjects=SubjectRepository(settings),
            registry=self.registry,
            repository=self.repository,
            export_service=ExportService(),
            cleanup=CleanupService(settings, paths=paths),
            lifecycle=ModelLifecycle(),
        )

    def seed_recording(
        self,
        *,
        title: str = "",
        subject: str | None = None,
        lecture: str | None = None,
        professor_only: bool = True,
    ) -> Recording:
        """La clase existe (grabacion + ficha) antes de que arranque ningun trabajo."""
        dirs = self.paths.create_job_dirs(self.recording_id)
        dirs.original_audio(".m4a").write_bytes(b"audio-de-clase")
        recording = Recording(
            id=self.recording_id,
            title=title,
            original_filename="clase_01.m4a",
            subject=subject,
            lecture=lecture,
            professor_only=professor_only,
        )
        self.repository.save_recording(recording)
        return recording

    def run(
        self,
        *,
        title: str = "",
        subject: str | None = None,
        lecture: str | None = None,
        professor_only: bool = True,
        model: str | None = None,
        language: str | None = None,
        file_modified_at: datetime | None = None,
    ):
        if not self.repository.exists(self.recording_id):
            self.seed_recording(
                title=title, subject=subject, lecture=lecture, professor_only=professor_only
            )
        recording = self.repository.get_recording(self.recording_id)
        job = self.workflow.create_job(
            target_id=self.recording_id,
            filename=recording.original_filename,
            title=recording.title,
            subject=recording.subject,
            lecture=recording.lecture,
            professor_only=professor_only,
            model=model,
            language=language,
            file_modified_at=file_modified_at,
        )
        self.workflow.run(job.id)
        return self.registry.get(job.id)

    @property
    def job_paths(self):
        return self.paths.for_job(self.recording_id)


# -- Camino feliz ------------------------------------------------------------


def test_successful_job_reaches_completed_and_100_percent(
    settings: Settings, paths: StoragePaths
) -> None:
    harness = Harness(settings, paths)
    final = harness.run(subject="test_subject", title="Clase 01")

    assert final.status is JobStatus.COMPLETED
    assert final.stage is JobStage.COMPLETED
    assert final.progress == 100.0
    assert final.duration_seconds == AUDIO_DURATION
    assert final.error is None
    assert final.result is not None
    assert final.result.id == harness.recording_id  # la clase, no el trabajo
    assert final.result.id != final.id
    assert final.target_id == harness.recording_id
    assert final.result.title == "Clase 01"
    assert final.result.original_filename == "clase_01.m4a"
    assert final.result.version_id is not None


def test_title_defaults_to_filename_without_extension(
    settings: Settings, paths: StoragePaths
) -> None:
    final = Harness(settings, paths).run()

    assert final.title == "clase_01"
    assert final.result is not None
    assert final.result.title == "clase_01"


def test_progress_is_monotonic_and_visits_every_stage(
    settings: Settings, paths: StoragePaths
) -> None:
    harness = Harness(settings, paths, engine=FakeTranscriptionService(segments=25))
    seen: list[tuple[str, float]] = []
    original_advance = harness.registry.advance

    def _recording_advance(*args: object, **kwargs: object):
        result = original_advance(*args, **kwargs)  # type: ignore[arg-type]
        seen.append((result.stage.value, result.progress))
        return result

    harness.registry.advance = _recording_advance  # type: ignore[method-assign]
    harness.run()

    values = [p for _, p in seen]
    assert values == sorted(values)
    assert all(0.0 <= v <= 100.0 for v in values)
    stages = [s for s, _ in seen]
    expected = (
        "preparing",
        "diarizing",
        "detecting_speaker",
        "transcribing",
        "postprocessing",
        "saving",
    )
    for stage in expected:
        assert stage in stages
    assert max(p for s, p in seen if s == "diarizing") <= 25.0
    assert max(p for s, p in seen if s == "transcribing") <= 90.0
    assert max(values) < 100.0  # el 100 % solo lo pone mark_completed


# -- Diarizacion y filtrado --------------------------------------------------


def test_professor_is_detected_and_segments_are_labelled(
    settings: Settings, paths: StoragePaths
) -> None:
    final = Harness(settings, paths).run()

    assert final.result is not None
    diarization = final.result.diarization
    assert diarization.status is DiarizationStatus.APPLIED
    assert diarization.dominant_speaker == "SPEAKER_00"
    assert diarization.dominant_speaker_confident is True
    assert diarization.speaker_count == 3
    assert diarization.dominant_speaker_share == pytest.approx(0.83, abs=0.01)

    roles = [s.speaker_role.value if s.speaker_role else None for s in final.result.segments]
    assert roles[0] == "professor"
    assert "other" in roles
    assert final.result.has_professor_view is True
    assert final.result.primary_view.value == "professor"


def test_full_transcript_is_retained_alongside_professor_view(
    settings: Settings, paths: StoragePaths
) -> None:
    harness = Harness(settings, paths)
    final = harness.run()

    assert final.result is not None
    assert len(final.result.segments) == 10  # nada se borra
    assert len(final.result.professor_segments) < 10
    saved = json.loads(harness.job_paths.transcript_file.read_text(encoding="utf-8"))
    assert len(saved["segments"]) == 10
    assert any(s["speaker_role"] == "other" for s in saved["segments"])


def test_diarization_summary_is_published_before_transcription(
    settings: Settings, paths: StoragePaths
) -> None:
    harness = Harness(settings, paths)
    snapshots: list[object] = []
    original = harness.engine.transcribe

    def _spy(audio, options=None, progress=None):
        job = next(iter(harness.registry.list()))
        snapshots.append(job.diarization)
        return original(audio, options, progress)

    harness.engine.transcribe = _spy  # type: ignore[method-assign]
    harness.run()

    assert snapshots and snapshots[0] is not None
    assert snapshots[0].dominant_speaker == "SPEAKER_00"  # type: ignore[attr-defined]


def test_no_confident_speaker_keeps_everything(settings: Settings, paths: StoragePaths) -> None:
    balanced = FakeDiarizationService(
        [
            SpeechTurn(start=0.0, end=2800.0, speaker="SPEAKER_00"),
            SpeechTurn(start=2800.0, end=AUDIO_DURATION, speaker="SPEAKER_01"),
        ]
    )
    harness = Harness(settings, paths, diarizer=balanced)
    final = harness.run()

    assert final.result is not None
    assert final.result.diarization.status is DiarizationStatus.APPLIED
    assert final.result.diarization.dominant_speaker_confident is False
    assert final.result.has_professor_view is False
    assert final.result.primary_view.value == "full"
    assert all(s.speaker is not None for s in final.result.segments)
    assert not any(s.is_professor for s in final.result.segments)
    assert not (harness.job_paths.transcript_dir / "professor.md").exists()


def test_professor_only_can_be_switched_off(settings: Settings, paths: StoragePaths) -> None:
    harness = Harness(settings, paths)
    final = harness.run(professor_only=False)

    assert harness.diarizer.calls == 0  # type: ignore[attr-defined]
    assert final.result is not None
    assert final.result.diarization.status is DiarizationStatus.DISABLED
    assert final.result.diarization.professor_only_requested is False
    assert final.status is JobStatus.COMPLETED
    # La preferencia usada queda en la ficha.
    assert harness.repository.get_recording(harness.recording_id).professor_only is False


def test_diarization_disabled_by_configuration(settings: Settings, paths: StoragePaths) -> None:
    disabled = settings.model_copy(update={"diarization_enabled": False})
    harness = Harness(disabled, paths)

    final = harness.run()

    assert harness.diarizer.calls == 0  # type: ignore[attr-defined]
    assert final.result is not None
    assert final.result.diarization.status is DiarizationStatus.DISABLED
    assert final.status is JobStatus.COMPLETED


def test_falls_back_when_pyannote_is_unavailable(settings: Settings, paths: StoragePaths) -> None:
    missing = FakeDiarizationService(available=False, issue="pyannote.audio no esta instalado.")
    final = Harness(settings, paths, diarizer=missing).run()

    assert final.status is JobStatus.COMPLETED
    assert final.result is not None
    assert final.result.diarization.status is DiarizationStatus.UNAVAILABLE
    assert "pyannote" in (final.result.diarization.detail or "")
    assert all(s.speaker is None for s in final.result.segments)


def test_diarization_failure_does_not_fail_the_job(settings: Settings, paths: StoragePaths) -> None:
    broken = FakeDiarizationService(fail=True)
    final = Harness(settings, paths, diarizer=broken).run()

    assert final.status is JobStatus.COMPLETED
    assert final.result is not None
    assert final.result.diarization.status is DiarizationStatus.FAILED
    assert "fallo simulado" not in (final.result.diarization.detail or "")
    assert broken.released == 1


def test_diarizer_is_released_before_whisper_runs(settings: Settings, paths: StoragePaths) -> None:
    """En una GPU de portatil no caben los dos modelos: pyannote se libera antes."""
    harness = Harness(settings, paths)

    harness.run()

    assert harness.events == ["diarize", "release", "transcribe"]


def test_overlap_is_recorded(settings: Settings, paths: StoragePaths) -> None:
    overlapping = FakeDiarizationService(
        [
            SpeechTurn(start=0.0, end=4500.0, speaker="SPEAKER_00"),
            SpeechTurn(start=4400.0, end=4600.0, speaker="SPEAKER_01"),
            SpeechTurn(start=4600.0, end=AUDIO_DURATION, speaker="SPEAKER_00"),
        ]
    )
    final = Harness(settings, paths, diarizer=overlapping).run()

    assert final.result is not None
    assert final.result.diarization.overlap_detected is True


# -- Persistencia -------------------------------------------------------------


def test_completed_job_persists_document_audio_and_exports(
    settings: Settings, paths: StoragePaths
) -> None:
    harness = Harness(settings, paths)
    final = harness.run()

    job = harness.job_paths
    assert job.transcript_file.is_file()
    assert job.summary_file.is_file()
    assert job.recording_file.is_file()
    assert (job.audio_dir / "original.m4a").is_file()  # la grabacion se conserva
    assert not paths.for_job(final.id).temp_dir.exists()  # los temporales del trabajo no
    names = sorted(p.name for p in job.transcript_dir.iterdir())
    for name in ("full.md", "full.txt", "full.srt", "full.vtt", "professor.md", "professor.txt"):
        assert name in names
    assert not list(job.transcript_dir.glob("*.tmp"))
    summaries = harness.repository.list()
    assert [s.id for s in summaries] == [harness.recording_id]
    assert summaries[0].transcription_status is TranscriptionStatus.TRANSCRIBED
    assert summaries[0].version_count == 1


def test_card_is_sealed_with_audio_and_class_date(settings: Settings, paths: StoragePaths) -> None:
    harness = Harness(settings, paths)
    harness.run(title="Clase 01", subject="test_subject")

    card = json.loads(harness.job_paths.recording_file.read_text(encoding="utf-8"))
    assert card["title"] == "Clase 01"
    assert card["subject"] == "test_subject"
    assert card["audio"]["duration_seconds"] == AUDIO_DURATION
    assert card["audio"]["media_type"] == "audio/mp4"
    assert card["recorded_at_source"] == "upload"
    assert card["recorded_at"] is not None


def test_professor_export_excludes_other_speakers(settings: Settings, paths: StoragePaths) -> None:
    harness = Harness(settings, paths)
    harness.run()

    job = harness.job_paths
    professor = (job.transcript_dir / "professor.txt").read_text(encoding="utf-8")
    full = (job.transcript_dir / "full.txt").read_text(encoding="utf-8")
    assert len(professor.splitlines()) < len(full.splitlines())
    assert len(full.splitlines()) == 10


def test_metadata_and_metrics_are_persisted(settings: Settings, paths: StoragePaths) -> None:
    harness = Harness(settings, paths)
    harness.run(title="Clase 03 - Redes neuronales", subject="test_subject")

    payload = json.loads(harness.job_paths.transcript_file.read_text(encoding="utf-8"))
    assert payload["title"] == "Clase 03 - Redes neuronales"
    assert payload["original_filename"] == "clase_01.m4a"
    assert payload["subject"] == "test_subject"
    assert payload["audio"]["media_type"] == "audio/mp4"
    assert payload["audio"]["duration_seconds"] == AUDIO_DURATION
    assert payload["metadata"]["model"] == "fake-model"
    assert payload["metadata"]["gpu_name"] == "NVIDIA GeForce RTX 5060 Laptop GPU"
    assert payload["diarization"]["engine"] == "fake-diarizer"
    assert payload["diarization"]["speaker_count"] == 3
    assert payload["version_id"]
    metrics = payload["metrics"]
    assert metrics["diarization_seconds"] is not None
    assert metrics["transcription_seconds"] is not None
    assert metrics["total_processing_seconds"] >= metrics["transcription_seconds"]
    assert payload["completed_at"] is not None
    assert payload["started_at"] is not None


def test_recorded_at_prefers_the_audio_metadata(settings: Settings, paths: StoragePaths) -> None:
    audio = FakeAudioService(paths, tags={"creation_time": "2026-09-01T08:15:00.000000Z"})
    harness = Harness(settings, paths, audio=audio)

    final = harness.run(file_modified_at=datetime(2026, 9, 5, 12, 0, tzinfo=UTC))

    assert final.result is not None
    assert final.result.recorded_at == datetime(2026, 9, 1, 8, 15, tzinfo=UTC)
    assert final.result.recorded_at_source is RecordedAtSource.AUDIO_METADATA
    job = harness.job_paths
    document = json.loads(job.transcript_file.read_text(encoding="utf-8"))
    summary = json.loads(job.summary_file.read_text(encoding="utf-8"))
    assert document["recorded_at_source"] == "audio_metadata"
    assert summary["recorded_at"].startswith("2026-09-01T08:15:00")
    assert harness.repository.list()[0].recorded_at == final.result.recorded_at


def test_recorded_at_falls_back_to_the_file_modification_time(
    settings: Settings, paths: StoragePaths
) -> None:
    modified = datetime(2026, 9, 5, 12, 0, tzinfo=UTC)

    final = Harness(settings, paths).run(file_modified_at=modified)

    assert final.result is not None
    assert final.result.recorded_at == modified
    assert final.result.recorded_at_source is RecordedAtSource.FILE_MODIFIED


def test_recorded_at_falls_back_to_the_creation_of_the_class(
    settings: Settings, paths: StoragePaths
) -> None:
    harness = Harness(settings, paths)
    final = harness.run()

    assert final.result is not None
    created = harness.repository.get_recording(harness.recording_id).created_at
    assert final.result.recorded_at == created
    assert final.result.recorded_at_source is RecordedAtSource.UPLOAD


def test_the_class_date_in_the_card_is_kept(settings: Settings, paths: StoragePaths) -> None:
    """La subida ya resolvio la fecha; transcribir no la cambia."""
    harness = Harness(settings, paths)
    recording = harness.seed_recording()
    fixed = datetime(2026, 9, 2, 9, 0, tzinfo=UTC)
    harness.repository.save_recording(
        recording.model_copy(
            update={"recorded_at": fixed, "recorded_at_source": RecordedAtSource.AUDIO_METADATA}
        )
    )

    final = harness.run(file_modified_at=datetime(2026, 9, 5, 12, 0, tzinfo=UTC))

    assert final.result is not None
    assert final.result.recorded_at == fixed
    assert final.result.recorded_at_source is RecordedAtSource.AUDIO_METADATA


def test_subject_vocabulary_reaches_the_engine(settings: Settings, paths: StoragePaths) -> None:
    harness = Harness(settings, paths)

    harness.run(subject="test_subject")

    assert harness.engine.received_options is not None
    assert "gradient descent" in (harness.engine.received_options.initial_prompt or "")


def test_requested_model_reaches_the_engine_and_the_document(
    settings: Settings, paths: StoragePaths
) -> None:
    harness = Harness(settings, paths)

    final = harness.run(model="small")

    assert harness.engine.received_options is not None
    assert harness.engine.received_options.model == "small"
    assert final.result is not None
    assert final.result.metadata.model == "small"


def test_subject_languages_limit_the_detection(settings: Settings, paths: StoragePaths) -> None:
    harness = Harness(settings, paths)

    harness.run(subject="test_subject")

    options = harness.engine.received_options
    assert options is not None
    assert options.language is None  # deteccion por tramo
    assert options.allowed_languages == ["es", "en"]


def test_requested_language_reaches_the_engine(settings: Settings, paths: StoragePaths) -> None:
    harness = Harness(settings, paths)

    final = harness.run(language="en")

    assert harness.engine.received_options is not None
    assert harness.engine.received_options.language == "en"
    assert final.language == "en"


def test_subject_model_is_used_when_the_job_does_not_choose(
    settings: Settings, paths: StoragePaths
) -> None:
    config = settings.subjects_dir / "test_subject" / "config.yaml"
    config.write_text(
        config.read_text(encoding="utf-8") + "whisper_model: medium\n", encoding="utf-8"
    )
    harness = Harness(settings, paths)

    harness.run(subject="test_subject")

    assert harness.engine.received_options is not None
    assert harness.engine.received_options.model == "medium"


# -- Versiones ----------------------------------------------------------------


def test_retranscribing_keeps_the_previous_version(settings: Settings, paths: StoragePaths) -> None:
    harness = Harness(settings, paths)
    first = harness.run(model="small")
    second = harness.run(model="large-v3")

    assert first.result is not None and second.result is not None
    assert first.result.version_id != second.result.version_id
    active = harness.repository.get(harness.recording_id)
    assert active.version_id == second.result.version_id
    assert active.metadata.model == "large-v3"
    versions = harness.repository.versions(harness.recording_id)
    assert [(v.version_id, v.active) for v in versions] == [
        (second.result.version_id, True),
        (first.result.version_id, False),
    ]
    archived = harness.job_paths.version_dir(first.result.version_id or "")
    assert (archived / "transcription.json").is_file()
    assert (archived / "summary.json").is_file()
    assert harness.repository.list()[0].version_count == 2
    assert (harness.job_paths.audio_dir / "original.m4a").read_bytes() == b"audio-de-clase"


def test_retranscribing_a_legacy_class_writes_its_card(
    settings: Settings, paths: StoragePaths
) -> None:
    """Clase anterior a `recording.json`: al transcribir de nuevo se materializa la ficha."""
    harness = Harness(settings, paths)
    dirs = paths.create_job_dirs(harness.recording_id)
    dirs.original_audio(".m4a").write_bytes(b"audio-de-clase")
    legacy = make_transcription(harness.recording_id, title="Titulo antiguo", subject=None)
    legacy.version_id = None
    harness.repository.save(legacy.model_copy(update={"version_id": None}))
    assert not dirs.recording_file.exists()

    final = harness.run()

    assert final.status is JobStatus.COMPLETED
    assert dirs.recording_file.is_file()
    card = harness.repository.get_recording(harness.recording_id)
    assert card.title == "Titulo antiguo"  # la ficha derivada conserva los datos
    assert final.result is not None
    assert final.result.title == "Titulo antiguo"
    assert len(harness.repository.versions(harness.recording_id)) == 2


# -- Errores -----------------------------------------------------------------


def test_engine_failure_marks_the_job_failed(settings: Settings, paths: StoragePaths) -> None:
    engine = FakeTranscriptionService(segments=10, fail_at=4)
    final = Harness(settings, paths, engine=engine).run()

    assert final.status is JobStatus.FAILED
    assert final.stage is JobStage.TRANSCRIBING
    assert final.error is not None
    assert final.error.code == "TRANSCRIPTION_FAILED"
    assert "cuda oom" not in final.error.message
    assert 27.0 < final.progress < 90.0


def test_failed_job_keeps_the_class_untranscribed_and_the_audio_intact(
    settings: Settings, paths: StoragePaths
) -> None:
    harness = Harness(settings, paths, engine=FakeTranscriptionService(segments=10, fail_at=4))
    final = harness.run()

    job = harness.job_paths
    assert not paths.for_job(final.id).temp_dir.exists()
    assert (job.audio_dir / "original.m4a").read_bytes() == b"audio-de-clase"
    assert job.recording_file.is_file()
    assert not job.transcript_dir.exists()
    summaries = harness.repository.list()
    assert [s.id for s in summaries] == [harness.recording_id]
    assert summaries[0].transcription_status is TranscriptionStatus.UNTRANSCRIBED


def test_failed_retranscription_keeps_the_active_version(
    settings: Settings, paths: StoragePaths
) -> None:
    harness = Harness(settings, paths)
    first = harness.run()
    harness.engine = FakeTranscriptionService(segments=10, fail_at=2)
    harness.workflow._transcriber = harness.engine

    failed = harness.run()

    assert failed.status is JobStatus.FAILED
    assert first.result is not None
    assert harness.repository.get(harness.recording_id).version_id == first.result.version_id
    assert len(harness.repository.versions(harness.recording_id)) == 1


def test_audio_failure_marks_the_job_failed_in_preparing(
    settings: Settings, paths: StoragePaths
) -> None:
    audio = FakeAudioService(paths, fail=AudioProcessingError("FFmpeg fallo.", detail="exit 1"))
    harness = Harness(settings, paths, audio=audio)
    final = harness.run()

    assert final.status is JobStatus.FAILED
    assert final.stage is JobStage.PREPARING
    assert final.error is not None
    assert final.error.code == "AUDIO_PROCESSING_FAILED"
    assert (harness.job_paths.audio_dir / "original.m4a").is_file()


def test_missing_recording_fails_the_job_without_touching_anything(
    settings: Settings, paths: StoragePaths
) -> None:
    harness = Harness(settings, paths)
    recording = harness.seed_recording()
    paths.for_job(recording.id).original_audio(".m4a").unlink()

    final = harness.run()

    assert final.status is JobStatus.FAILED
    assert final.error is not None
    assert final.error.code == "TRANSCRIPTION_NOT_FOUND"
    assert harness.job_paths.recording_file.is_file()


def test_unexpected_errors_become_internal_error(settings: Settings, paths: StoragePaths) -> None:
    audio = FakeAudioService(paths, fail=RuntimeError("algo raro en una libreria"))
    final = Harness(settings, paths, audio=audio).run()

    assert final.status is JobStatus.FAILED
    assert final.error is not None
    assert final.error.code == "INTERNAL_ERROR"
    assert "algo raro" not in final.error.message
