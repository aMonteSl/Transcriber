"""Tests del progreso y de las transiciones de estado de un trabajo."""

from __future__ import annotations

import pytest

from app.models.job import (
    JobStage,
    JobStatus,
    TranscriptionJob,
    stage_progress,
)
from app.models.transcription import Transcription, TranscriptionMetadata
from app.services.jobs.registry import InMemoryJobRegistry


def _job(**overrides: object) -> TranscriptionJob:
    return TranscriptionJob(filename="clase_01.m4a", **overrides)  # type: ignore[arg-type]


def _transcription(duration: float = 5362.5) -> Transcription:
    return Transcription(
        filename="clase_01.m4a",
        duration_seconds=duration,
        metadata=TranscriptionMetadata(model="large-v3", device="cuda", compute_type="float16"),
    )


# -- Tramos por etapa --------------------------------------------------------


@pytest.mark.parametrize(
    ("stage", "ratio", "expected"),
    [
        (JobStage.PREPARING, 0.0, 0.0),
        (JobStage.PREPARING, 1.0, 5.0),
        (JobStage.DIARIZING, 1.0, 25.0),
        (JobStage.DETECTING_SPEAKER, 1.0, 27.0),
        (JobStage.TRANSCRIBING, 0.0, 27.0),
        (JobStage.TRANSCRIBING, 0.5, 58.5),
        (JobStage.TRANSCRIBING, 1.0, 90.0),
        (JobStage.POSTPROCESSING, 1.0, 95.0),
        (JobStage.SAVING, 1.0, 100.0),
    ],
)
def test_stage_progress_ranges(stage: JobStage, ratio: float, expected: float) -> None:
    assert stage_progress(stage, ratio) == expected


def test_transcribing_never_reaches_100_percent() -> None:
    """El 100 % queda reservado al trabajo completado, no a Whisper."""
    assert stage_progress(JobStage.TRANSCRIBING, 1.0) == 90.0
    assert stage_progress(JobStage.TRANSCRIBING, 5.0) == 90.0


# -- Acotado y monotonia -----------------------------------------------------


@pytest.mark.parametrize("value", [-50.0, -1.0, 0.0, 42.0, 100.0, 250.0])
def test_progress_stays_between_0_and_100(value: float) -> None:
    job = _job()

    job.set_progress(value)

    assert 0.0 <= job.progress <= 100.0


def test_progress_never_goes_backwards() -> None:
    job = _job()
    seen: list[float] = []

    for value in (10.0, 20.0, 42.0, 43.0, 41.0, 45.0, 12.0):
        job.set_progress(value)
        seen.append(job.progress)

    assert seen == sorted(seen)
    assert job.progress == 45.0


def test_advance_does_not_lower_progress_when_going_back_a_stage() -> None:
    job = _job()
    job.advance(JobStage.TRANSCRIBING, ratio=1.0)  # 90 %

    job.advance(JobStage.PREPARING, ratio=0.5)  # tramo mas bajo

    assert job.progress == 90.0
    assert job.stage is JobStage.PREPARING


def test_processed_seconds_never_goes_backwards() -> None:
    job = _job()

    job.advance(JobStage.TRANSCRIBING, ratio=0.5, processed_seconds=1200.0)
    job.advance(JobStage.TRANSCRIBING, ratio=0.5, processed_seconds=900.0)

    assert job.processed_seconds == 1200.0


# -- Transiciones de estado --------------------------------------------------


def test_new_job_starts_queued() -> None:
    job = _job()

    assert job.status is JobStatus.QUEUED
    assert job.stage is JobStage.QUEUED
    assert job.progress == 0.0
    assert job.is_terminal is False


def test_mark_processing_sets_started_at_once() -> None:
    job = _job()

    job.mark_processing(duration_seconds=5362.5)
    first = job.started_at
    job.mark_processing()

    assert job.status is JobStatus.PROCESSING
    assert job.duration_seconds == 5362.5
    assert job.started_at == first


def test_completed_job_reaches_exactly_100() -> None:
    job = _job()
    job.mark_processing()
    job.advance(JobStage.SAVING, ratio=0.9)

    job.mark_completed(_transcription())

    assert job.status is JobStatus.COMPLETED
    assert job.stage is JobStage.COMPLETED
    assert job.progress == 100.0
    assert job.completed_at is not None
    assert job.processing_seconds is not None


def test_failed_job_keeps_stage_and_progress() -> None:
    job = _job()
    job.mark_processing()
    job.advance(JobStage.TRANSCRIBING, ratio=0.32)

    job.mark_failed("TRANSCRIPTION_FAILED", "El motor de transcripcion fallo.")

    assert job.status is JobStatus.FAILED
    assert job.stage is JobStage.TRANSCRIBING  # se conserva donde fallo
    assert 27.0 < job.progress < 90.0
    assert job.error is not None
    assert job.error.code == "TRANSCRIPTION_FAILED"


@pytest.mark.parametrize("status", [JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED])
def test_terminal_states_are_terminal(status: JobStatus) -> None:
    assert status.is_terminal is True


def test_terminal_job_never_returns_to_processing() -> None:
    job = _job()
    job.mark_processing()
    job.mark_completed(_transcription())

    # Un callback de progreso tardio no debe resucitar el trabajo.
    job.advance(JobStage.TRANSCRIBING, ratio=0.4)
    job.mark_processing()
    job.mark_failed("TRANSCRIPTION_FAILED", "demasiado tarde")

    assert job.status is JobStatus.COMPLETED
    assert job.stage is JobStage.COMPLETED
    assert job.progress == 100.0
    assert job.error is None


def test_failed_job_cannot_be_completed_afterwards() -> None:
    job = _job()
    job.mark_processing()
    job.mark_failed("AUDIO_PROCESSING_FAILED", "FFmpeg fallo")

    job.mark_completed(_transcription())

    assert job.status is JobStatus.FAILED
    assert job.result is None


# -- Registro ----------------------------------------------------------------


def test_registry_apply_is_atomic_and_monotonic() -> None:
    registry = InMemoryJobRegistry()
    job = registry.add(_job())

    registry.advance(job.id, JobStage.TRANSCRIBING, ratio=0.6)
    registry.advance(job.id, JobStage.TRANSCRIBING, ratio=0.1)

    stored = registry.get(job.id)
    assert stored.progress == stage_progress(JobStage.TRANSCRIBING, 0.6)


def test_registry_advance_updates_audio_position() -> None:
    registry = InMemoryJobRegistry()
    job = registry.add(_job())

    registry.advance(
        job.id,
        JobStage.TRANSCRIBING,
        ratio=0.64,
        processed_seconds=3433.2,
        duration_seconds=5362.5,
    )

    stored = registry.get(job.id)
    assert stored.processed_seconds == 3433.2
    assert stored.duration_seconds == 5362.5
    assert stored.stage is JobStage.TRANSCRIBING
