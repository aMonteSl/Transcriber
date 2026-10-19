"""Tests del flujo de operaciones de audio con un FFmpeg falso.

Los "audios" son archivos JSON con su duracion y codec: asi se comprueba todo
el flujo (validacion, productos, fichas, transcripciones derivadas, forma de
onda, confirmacion, fallos y encadenado) sin ejecutar FFmpeg.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from app.core.config import Settings
from app.core.exceptions import (
    AudioEditBusyError,
    AudioProcessingError,
    InvalidAudioRangeError,
    OperationConflictError,
    StorageError,
    SubjectNotFoundError,
    TranscriptionNotFoundError,
)
from app.models.job import JobStage, JobStatus, TranscriptionJob
from app.models.media import MediaInfo, Waveform
from app.models.recording import Recording, TranscriptionStatus
from app.models.transcription import AudioInfo, RecordedAtSource
from app.services.diarization.assignment import SpeakerAssigner
from app.services.diarization.dominant import DominantSpeakerDetector
from app.services.export.service import ExportService
from app.services.hardware.lifecycle import ModelLifecycle
from app.services.jobs.audio_edit_workflow import AudioEditWorkflow, ProductSpec
from app.services.jobs.registry import InMemoryJobRegistry
from app.services.jobs.transcription_workflow import TranscriptionWorkflow
from app.services.library.repository import FileSystemTranscriptionRepository
from app.services.library.service import LibraryService
from app.services.postprocessing.pipeline import PostProcessingPipeline
from app.services.storage.cleanup import CleanupService
from app.services.storage.paths import StoragePaths
from app.services.storage.trash import TrashService
from app.services.subjects.repository import SubjectRepository
from tests.conftest import FakeDiarizationService
from tests.services.test_derive import RECORDED, lecture
from tests.services.test_workflow import FakeAudioService, FakeTranscriptionService

_CODEC_BY_SUFFIX = {".mp3": "mp3", ".wav": "pcm_s16le", ".m4a": "aac", ".mp4": "aac"}


class FakeAudio:
    """FFmpeg falso: cada archivo de audio es un JSON con duracion y codec."""

    def __init__(self, *, fail_on: str | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail_on = fail_on
        self.progress: list[float] = []

    @staticmethod
    def write(path: Path, duration: float, *, codec: str | None = None, **extra: Any) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "duration": duration,
            "codec": codec or _CODEC_BY_SUFFIX.get(path.suffix.lower(), "aac"),
            "sample_rate": extra.get("sample_rate", 44_100),
            "channels": extra.get("channels", 1),
        }
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def inspect(self, path: Path) -> MediaInfo:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            payload = {"duration": 5362.0, "codec": _CODEC_BY_SUFFIX.get(path.suffix, "aac")}
        return MediaInfo(
            path=path,
            duration_seconds=float(payload["duration"]),
            codec=payload.get("codec"),
            sample_rate=int(payload.get("sample_rate", 44_100)),
            channels=int(payload.get("channels", 1)),
            profile="LC" if payload.get("codec") == "aac" else None,
            size_bytes=path.stat().st_size if path.exists() else 0,
            has_audio_stream=True,
        )

    def _record(self, name: str, progress: Any, **kwargs: Any) -> None:
        self.calls.append((name, kwargs))
        if self.fail_on == name:
            raise AudioProcessingError("FFmpeg fallo al procesar el archivo.", detail="simulado")
        if progress is not None:
            progress(0.5)
            progress(1.0)

    def cut(
        self,
        source: Path,
        destination: Path,
        *,
        start: float,
        end: float,
        info: MediaInfo,
        copy: bool = True,
        metadata: dict[str, str] | None = None,
        progress: Any = None,
    ) -> Path:
        self._record("cut", progress, start=start, end=end, copy=copy, metadata=metadata)
        codec = info.codec if copy else "aac"
        return self.write(destination, round(end - start, 3), codec=codec)

    def concat(
        self,
        sources: Sequence[Path],
        destination: Path,
        *,
        infos: Sequence[MediaInfo],
        list_file: Path,
        copy: bool = True,
        metadata: dict[str, str] | None = None,
        progress: Any = None,
    ) -> Path:
        self._record("concat", progress, sources=[s.name for s in sources], copy=copy)
        return self.write(
            destination,
            round(sum(i.duration_seconds for i in infos), 3),
            codec=infos[0].codec if copy else "aac",
        )

    def keep_ranges(
        self,
        source: Path,
        destination: Path,
        ranges: Sequence[tuple[float, float]],
        *,
        info: MediaInfo,
        copy: bool = True,
        workdir: Path,
        metadata: dict[str, str] | None = None,
        progress: Any = None,
    ) -> Path:
        self._record("keep_ranges", progress, ranges=list(ranges), copy=copy)
        return self.write(
            destination,
            round(sum(e - s for s, e in ranges), 3),
            codec=info.codec if copy else "aac",
        )

    def enhance(
        self,
        source: Path,
        destination: Path,
        *,
        info: MediaInfo,
        normalize: bool = True,
        denoise: bool = True,
        highpass: bool = True,
        remove_silence: bool = False,
        metadata: dict[str, str] | None = None,
        progress: Any = None,
    ) -> Path:
        self._record("enhance", progress, remove_silence=remove_silence, normalize=normalize)
        duration = info.duration_seconds * (0.8 if remove_silence else 1.0)
        return self.write(destination, round(duration, 3), codec="aac")

    def compute_waveform(self, path: Path, *, buckets: int | None = None) -> Waveform:
        info = self.inspect(path)
        return Waveform(buckets=4, duration=info.duration_seconds, peaks=[0.1, 0.5, 0.5, 0.1])

    def store_waveform(self, target: Path, waveform: Waveform) -> None:
        target.write_text(waveform.model_dump_json(), encoding="utf-8")


class Harness:
    def __init__(self, settings: Settings, *, audio: FakeAudio | None = None) -> None:
        settings.ensure_directories()
        self.settings = settings
        self.paths = StoragePaths(settings)
        self.audio = audio or FakeAudio()
        self.registry = InMemoryJobRegistry()
        self.repository = FileSystemTranscriptionRepository(settings, paths=self.paths)
        self.subjects = SubjectRepository(settings)
        self.exports = ExportService()
        self.cleanup = CleanupService(settings, paths=self.paths)
        self.library = LibraryService(
            repository=self.repository,
            exports=self.exports,
            registry=self.registry,
            trash=TrashService(settings, paths=self.paths),
            subjects=self.subjects,
        )
        self.engine = FakeTranscriptionService()
        self.transcriptions = TranscriptionWorkflow(
            settings,
            audio_service=FakeAudioService(self.paths),  # type: ignore[arg-type]
            transcription_service=self.engine,
            diarization_service=FakeDiarizationService(),
            dominant_detector=DominantSpeakerDetector(min_share=0.5, min_margin=0.2),
            speaker_assigner=SpeakerAssigner(tolerance_seconds=0.5),
            postprocessing=PostProcessingPipeline(),
            subjects=self.subjects,
            registry=self.registry,
            repository=self.repository,
            export_service=self.exports,
            cleanup=self.cleanup,
            lifecycle=ModelLifecycle(),
        )
        self.workflow = AudioEditWorkflow(
            settings,
            audio=self.audio,  # type: ignore[arg-type]
            repository=self.repository,
            registry=self.registry,
            cleanup=self.cleanup,
            exports=self.exports,
            library=self.library,
            subjects=self.subjects,
            detector=DominantSpeakerDetector(min_share=0.5, min_margin=0.2),
            paths=self.paths,
            transcription_workflow=self.transcriptions,
        )

    def seed(
        self,
        recording_id: str = "src1",
        *,
        duration: float = 100.0,
        suffix: str = ".mp3",
        transcribed: bool = True,
        card: bool = True,
        subject: str | None = "test_subject",
        **audio_extra: Any,
    ) -> Recording:
        job = self.paths.create_job_dirs(recording_id)
        source = FakeAudio.write(job.original_audio(suffix), duration, **audio_extra)
        recording = Recording(
            id=recording_id,
            title=f"Clase {recording_id}",
            original_filename=f"clase_{recording_id}{suffix}",
            subject=subject,
            lecture="Tema 2",
            recorded_at=RECORDED,
            recorded_at_source=RecordedAtSource.AUDIO_METADATA,
            audio=AudioInfo(
                filename=source.name, media_type="audio/mpeg", duration_seconds=duration
            ),
        )
        if transcribed:
            document = lecture(recording_id).model_copy(
                update={
                    "title": recording.title,
                    "subject": subject,
                    "duration_seconds": duration,
                    "version_id": None,
                }
            )
            self.repository.save(document)
            self.exports.write_exports(document, job.transcript_dir)
        if card:
            self.repository.save_recording(recording)
        return recording

    def snapshot(self, recording_id: str) -> dict[str, bytes]:
        job = self.paths.for_job(recording_id)
        files: dict[str, bytes] = {}
        for root in (job.audio_dir, job.transcript_dir):
            if root.is_dir():
                for path in sorted(root.rglob("*")):
                    if path.is_file():
                        files[str(path.relative_to(root.parent))] = path.read_bytes()
        return files

    def run(self, job: TranscriptionJob) -> TranscriptionJob:
        self.workflow.run(job.id)
        return self.registry.get(job.id)


@pytest.fixture
def harness(settings: Settings) -> Harness:
    return Harness(settings)


# -- Dividir ------------------------------------------------------------------


def test_split_creates_new_classes_and_leaves_the_source_untouched(harness: Harness) -> None:
    harness.seed()
    before = harness.snapshot("src1")

    job = harness.workflow.create_split_job(
        "src1",
        ["0:40"],
        products=[ProductSpec("Primera mitad", "test_subject"), ProductSpec("Segunda mitad", None)],
    )
    final = harness.run(job)

    assert final.status is JobStatus.COMPLETED
    assert final.stage is JobStage.COMPLETED
    assert final.progress == 100.0
    assert final.operation == "split"
    assert final.source_ids == ["src1"]
    assert len(final.product_ids) == 2
    assert all(pid != "src1" for pid in final.product_ids)
    assert harness.snapshot("src1") == before  # la fuente, byte a byte
    assert not harness.paths.for_job(job.id).temp_dir.exists()

    first, second = (harness.repository.get_recording(pid) for pid in final.product_ids)
    assert first.title == "Primera mitad" and first.subject == "test_subject"
    assert second.title == "Segunda mitad" and second.subject is None
    assert first.origin.operation == "split"
    assert first.origin.sources == ["src1"]
    assert first.origin.ranges == [[0.0, 40.0]] and second.origin.ranges == [[40.0, 100.0]]
    assert first.origin.job_id == job.id
    assert first.recorded_at == RECORDED
    assert second.recorded_at == RECORDED + timedelta(seconds=40)
    assert second.recorded_at_source is RecordedAtSource.DERIVED
    assert first.lecture == "Tema 2"
    assert first.duration_seconds == 40.0 and second.duration_seconds == 60.0
    assert first.inbox is False

    for pid in final.product_ids:
        paths = harness.paths.for_job(pid)
        assert paths.recording_file.is_file()
        assert paths.waveform_file.is_file()
        assert (paths.audio_dir / "original.mp3").is_file()
        assert paths.transcript_file.is_file()
        assert (paths.transcript_dir / "full.md").is_file()
    first_doc = harness.repository.get(final.product_ids[0])
    second_doc = harness.repository.get(final.product_ids[1])
    assert [s.text for s in first_doc.segments] == [f"segmento {i}" for i in range(4)]
    assert [s.text for s in second_doc.segments] == [f"segmento {i}" for i in (4, 5, 6, 7)]
    assert second_doc.segments[0].start == 2.0
    assert first_doc.audio is not None and first_doc.audio.duration_seconds == 40.0
    assert first_doc.version_id is not None
    assert first_doc.title == "Primera mitad"
    summaries = {s.id: s for s in harness.repository.list(inbox=None)}
    assert set(summaries) == {"src1", *final.product_ids}
    assert summaries[final.product_ids[0]].transcription_status is TranscriptionStatus.TRANSCRIBED


def test_split_reports_progress_per_product(harness: Harness) -> None:
    harness.seed()
    seen: list[tuple[str, float]] = []
    original_advance = harness.registry.advance

    def _spy(*args: Any, **kwargs: Any) -> TranscriptionJob:
        result = original_advance(*args, **kwargs)
        seen.append((result.stage.value, result.progress))
        return result

    harness.registry.advance = _spy  # type: ignore[method-assign]
    job = harness.workflow.create_split_job("src1", [25, 50, 75])
    harness.run(job)

    values = [p for _, p in seen]
    assert values == sorted(values)
    assert {s for s, _ in seen} == {"preparing", "editing", "postprocessing", "saving"}
    editing = [p for s, p in seen if s == "editing"]
    assert min(editing) >= 5.0 and max(editing) <= 90.0
    assert len([c for c in harness.audio.calls if c[0] == "cut"]) == 4


def test_split_into_the_inbox_without_reusing_the_transcription(harness: Harness) -> None:
    harness.seed()

    job = harness.workflow.create_split_job(
        "src1", [40], inbox=True, reuse_transcription=False, exact=True
    )
    final = harness.run(job)

    assert final.status is JobStatus.COMPLETED
    assert final.title == "Clase src1 (parte 1/2)"
    for pid in final.product_ids:
        recording = harness.repository.get_recording(pid)
        assert recording.inbox is True
        assert recording.subject is None
        assert recording.audio is not None and recording.audio.filename == "original.m4a"
        assert recording.origin.detail == "corte exacto (AAC)"
        assert not harness.repository.has_transcription(pid)
    assert [s.id for s in harness.repository.list()] == ["src1"]
    assert {s.id for s in harness.repository.list(inbox=True)} == set(final.product_ids)
    assert all(call[1]["copy"] is False for call in harness.audio.calls if call[0] == "cut")


def test_split_of_an_untranscribed_source_gives_untranscribed_parts(harness: Harness) -> None:
    harness.seed(transcribed=False)

    final = harness.run(harness.workflow.create_split_job("src1", [40]))

    assert final.status is JobStatus.COMPLETED
    assert all(not harness.repository.has_transcription(pid) for pid in final.product_ids)


def test_split_of_a_legacy_class_never_writes_its_card(harness: Harness) -> None:
    harness.seed(card=False)
    source = harness.paths.for_job("src1")
    assert not source.recording_file.exists()

    final = harness.run(harness.workflow.create_split_job("src1", [40]))

    assert final.status is JobStatus.COMPLETED
    assert not source.recording_file.exists()  # leer no escribe
    assert harness.repository.get_recording(final.product_ids[0]).origin.sources == ["src1"]


# -- Recortar -------------------------------------------------------------------


def test_trim_removes_the_ranges_and_derives_the_transcription(harness: Harness) -> None:
    harness.seed()

    job = harness.workflow.create_trim_job(
        "src1", [["0:40", "0:50"]], product=ProductSpec("Sin la pregunta")
    )
    final = harness.run(job)

    assert final.status is JobStatus.COMPLETED
    (pid,) = final.product_ids
    recording = harness.repository.get_recording(pid)
    assert recording.title == "Sin la pregunta"
    assert recording.duration_seconds == 90.0
    assert recording.origin.operation == "trim"
    assert recording.origin.ranges == [[0.0, 40.0], [50.0, 100.0]]
    document = harness.repository.get(pid)
    assert "segmento 4" not in [s.text for s in document.segments]
    assert len(document.segments) == 7
    assert harness.audio.calls[0][0] == "keep_ranges"
    assert harness.audio.calls[0][1]["ranges"] == [(0.0, 40.0), (50.0, 100.0)]


def test_trim_the_beginning_shifts_the_class_date(harness: Harness) -> None:
    harness.seed()

    final = harness.run(harness.workflow.create_trim_job("src1", [[0, 30]]))

    recording = harness.repository.get_recording(final.product_ids[0])
    assert recording.recorded_at == RECORDED + timedelta(seconds=30)
    assert recording.title == "Clase src1 (recortada)"


# -- Unir --------------------------------------------------------------------------


def test_merge_joins_compatible_sources_without_reencoding(harness: Harness) -> None:
    harness.seed("a1", duration=100.0)
    harness.seed("b1", duration=50.0)

    job = harness.workflow.create_merge_job(["a1", "b1"], reuse_transcription=True)
    final = harness.run(job)

    assert final.status is JobStatus.COMPLETED
    (pid,) = final.product_ids
    recording = harness.repository.get_recording(pid)
    assert recording.title == "Clase a1 + Clase b1"
    assert recording.duration_seconds == 150.0
    assert recording.origin.operation == "merge"
    assert recording.origin.sources == ["a1", "b1"]
    assert recording.origin.detail == "sin recodificar"
    assert recording.lecture is None
    assert recording.recorded_at == RECORDED
    document = harness.repository.get(pid)
    assert len(document.segments) == 16
    assert document.segments[8].start == 100.0
    assert document.segments[8].speaker == "P1:S0"
    assert harness.audio.calls[0][1]["copy"] is True


def test_merge_of_incompatible_sources_reencodes(harness: Harness) -> None:
    harness.seed("a1", duration=100.0, suffix=".mp3")
    harness.seed("b1", duration=50.0, suffix=".wav")

    final = harness.run(harness.workflow.create_merge_job(["a1", "b1"]))

    recording = harness.repository.get_recording(final.product_ids[0])
    assert recording.audio is not None and recording.audio.filename == "original.m4a"
    assert "recodificada" in (recording.origin.detail or "")
    assert not harness.repository.has_transcription(final.product_ids[0])  # no se pidio


def test_merge_validation(harness: Harness) -> None:
    harness.seed("a1")
    with pytest.raises(InvalidAudioRangeError):
        harness.workflow.create_merge_job(["a1"])
    with pytest.raises(InvalidAudioRangeError):
        harness.workflow.create_merge_job(["a1", "a1"])
    with pytest.raises(TranscriptionNotFoundError):
        harness.workflow.create_merge_job(["a1", "nope1"])
    assert harness.registry.list() == []


# -- Mejorar ------------------------------------------------------------------------


def test_enhance_copies_the_transcription_when_the_timeline_is_kept(harness: Harness) -> None:
    harness.seed()

    final = harness.run(harness.workflow.create_enhance_job("src1"))

    (pid,) = final.product_ids
    recording = harness.repository.get_recording(pid)
    assert recording.title == "Clase src1 (mejorada)"
    assert recording.origin.operation == "enhance"
    assert recording.origin.detail == "paso alto, reduccion de ruido, normalizacion"
    assert recording.audio is not None and recording.audio.filename == "original.m4a"
    document = harness.repository.get(pid)
    assert len(document.segments) == 8
    assert document.diarization.dominant_speaker == "S0"


def test_enhance_with_silence_removal_does_not_reuse_the_transcription(harness: Harness) -> None:
    harness.seed()

    final = harness.run(harness.workflow.create_enhance_job("src1", remove_silence=True))

    (pid,) = final.product_ids
    assert not harness.repository.has_transcription(pid)
    assert harness.repository.get_recording(pid).duration_seconds == 80.0


def test_enhance_needs_at_least_one_filter(harness: Harness) -> None:
    harness.seed()
    with pytest.raises(InvalidAudioRangeError):
        harness.workflow.create_enhance_job(
            "src1", normalize=False, denoise=False, highpass=False, remove_silence=False
        )


# -- Validacion al crear ---------------------------------------------------------------


def test_invalid_cuts_are_rejected_before_creating_a_job(harness: Harness) -> None:
    harness.seed()

    with pytest.raises(InvalidAudioRangeError):
        harness.workflow.create_split_job("src1", ["1:50:00"])
    with pytest.raises(InvalidAudioRangeError):
        harness.workflow.create_split_job("src1", [40], products=[ProductSpec("solo una")])
    with pytest.raises(SubjectNotFoundError):
        harness.workflow.create_split_job(
            "src1", [40], products=[ProductSpec("a", "no_existe"), ProductSpec("b")]
        )
    with pytest.raises(TranscriptionNotFoundError):
        harness.workflow.create_split_job("nope1", [40])
    assert harness.registry.list() == []


def test_a_source_with_a_running_job_is_a_conflict(harness: Harness) -> None:
    harness.seed()
    running = harness.transcriptions.create_job(filename="x.m4a", target_id="src1")
    harness.registry.advance(running.id, JobStage.TRANSCRIBING, ratio=0.5)

    with pytest.raises(OperationConflictError):
        harness.workflow.create_split_job("src1", [40])


def test_queue_limit_rejects_new_jobs(settings: Settings) -> None:
    limited = settings.model_copy(
        update={"audio_edit_max_concurrent": 1, "audio_edit_max_queued": 1}
    )
    harness = Harness(limited)
    harness.seed("a1")
    harness.seed("b1")
    harness.seed("c1")

    harness.workflow.create_split_job("a1", [40])
    harness.workflow.create_split_job("b1", [40])
    with pytest.raises(AudioEditBusyError):
        harness.workflow.create_split_job("c1", [40])


def test_running_a_job_frees_its_queue_slot(settings: Settings) -> None:
    limited = settings.model_copy(
        update={"audio_edit_max_concurrent": 1, "audio_edit_max_queued": 0}
    )
    harness = Harness(limited)
    harness.seed("a1")
    harness.seed("b1")

    harness.run(harness.workflow.create_split_job("a1", [40]))

    assert harness.workflow.create_split_job("b1", [40]).status is JobStatus.QUEUED


# -- Fallos ----------------------------------------------------------------------------


def test_ffmpeg_failure_leaves_nothing_behind(settings: Settings) -> None:
    harness = Harness(settings, audio=FakeAudio(fail_on="cut"))
    harness.seed()
    before = harness.snapshot("src1")

    job = harness.workflow.create_split_job("src1", [40])
    final = harness.run(job)

    assert final.status is JobStatus.FAILED
    assert final.stage is JobStage.EDITING
    assert final.error is not None and final.error.code == "AUDIO_PROCESSING_FAILED"
    assert harness.snapshot("src1") == before
    for pid in final.product_ids:
        assert not harness.paths.for_job(pid).audio_dir.exists()
        assert not harness.paths.for_job(pid).transcript_dir.exists()
    assert not harness.paths.for_job(job.id).temp_dir.exists()
    assert [s.id for s in harness.repository.list()] == ["src1"]


def test_failure_while_committing_rolls_back_confirmed_products(harness: Harness) -> None:
    harness.seed()
    original = harness.repository.save_recording
    calls = {"count": 0}

    def _flaky(recording: Recording) -> Path:
        calls["count"] += 1
        if calls["count"] == 2:
            raise StorageError("disco lleno (simulado)")
        return original(recording)

    harness.repository.save_recording = _flaky  # type: ignore[method-assign]
    job = harness.workflow.create_split_job("src1", [40])
    final = harness.run(job)

    assert final.status is JobStatus.FAILED
    assert final.error is not None and final.error.code == "STORAGE_ERROR"
    for pid in final.product_ids:
        assert not harness.paths.for_job(pid).audio_dir.exists()
        assert not harness.paths.for_job(pid).transcript_dir.exists()
    assert [s.id for s in harness.repository.list()] == ["src1"]
    assert (harness.paths.for_job("src1").audio_dir / "original.mp3").is_file()


def test_missing_source_audio_fails_the_job(harness: Harness) -> None:
    harness.seed()
    job = harness.workflow.create_split_job("src1", [40])
    harness.paths.for_job("src1").original_audio(".mp3").unlink()

    final = harness.run(job)

    assert final.status is JobStatus.FAILED
    assert final.error is not None and final.error.code == "TRANSCRIPTION_NOT_FOUND"


# -- Transcribir despues ----------------------------------------------------------------


def test_transcribe_after_queues_one_job_per_product_and_runs_them_in_series(
    harness: Harness,
) -> None:
    harness.seed(transcribed=False)

    job = harness.workflow.create_split_job("src1", [40], transcribe_after=True, model="small")
    final = harness.run(job)

    assert final.status is JobStatus.COMPLETED
    follow_ups = final.options["transcribe_job_ids"]
    assert len(follow_ups) == 2
    for pid, follow_up in zip(final.product_ids, follow_ups, strict=True):
        child = harness.registry.get(follow_up)
        assert child.target_id == pid
        assert child.model == "small"
        assert child.status is JobStatus.COMPLETED
        document = harness.repository.get(pid)
        assert document.metadata.model == "small"
        assert document.title == harness.repository.get_recording(pid).title
    assert harness.engine.events.count("transcribe") == 2
