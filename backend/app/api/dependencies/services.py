"""Dependencias de FastAPI: exponen los servicios del contenedor."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from app.core.config import Settings
from app.core.container import ServiceContainer
from app.services.audio.service import AudioService
from app.services.chat.service import ChatService
from app.services.diarization.base import DiarizationService
from app.services.export.service import ExportService
from app.services.hardware.detector import HardwareDetector
from app.services.jobs.audio_edit_workflow import AudioEditWorkflow
from app.services.jobs.registry import JobRegistry
from app.services.jobs.transcription_workflow import TranscriptionWorkflow
from app.services.library.intake import RecordingIntakeService
from app.services.library.repository import TranscriptionRepository
from app.services.library.service import LibraryService
from app.services.sanitize.service import DocumentSanitizer
from app.services.storage.cleanup import CleanupService
from app.services.storage.trash import TrashService
from app.services.subjects.repository import SubjectRepository
from app.services.transcription.base import TranscriptionService


def get_container(request: Request) -> ServiceContainer:
    """Contenedor creado durante el arranque de la aplicacion."""
    return request.app.state.container  # type: ignore[no-any-return]


def get_settings_dep(
    container: Annotated[ServiceContainer, Depends(get_container)],
) -> Settings:
    return container.settings


def get_audio_service(
    container: Annotated[ServiceContainer, Depends(get_container)],
) -> AudioService:
    return container.audio_service


def get_transcription_service(
    container: Annotated[ServiceContainer, Depends(get_container)],
) -> TranscriptionService:
    return container.transcription_service


def get_subject_repository(
    container: Annotated[ServiceContainer, Depends(get_container)],
) -> SubjectRepository:
    return container.subjects


def get_export_service(
    container: Annotated[ServiceContainer, Depends(get_container)],
) -> ExportService:
    return container.export_service


def get_job_registry(
    container: Annotated[ServiceContainer, Depends(get_container)],
) -> JobRegistry:
    return container.job_registry


def get_hardware_detector(
    container: Annotated[ServiceContainer, Depends(get_container)],
) -> HardwareDetector:
    return container.hardware


def get_cleanup_service(
    container: Annotated[ServiceContainer, Depends(get_container)],
) -> CleanupService:
    return container.cleanup_service


def get_diarization_service(
    container: Annotated[ServiceContainer, Depends(get_container)],
) -> DiarizationService:
    return container.diarization_service


def get_transcription_repository(
    container: Annotated[ServiceContainer, Depends(get_container)],
) -> TranscriptionRepository:
    return container.transcription_repository


def get_transcription_workflow(
    container: Annotated[ServiceContainer, Depends(get_container)],
) -> TranscriptionWorkflow:
    return container.transcription_workflow


def get_trash_service(
    container: Annotated[ServiceContainer, Depends(get_container)],
) -> TrashService:
    return container.trash_service


def get_library_service(
    container: Annotated[ServiceContainer, Depends(get_container)],
) -> LibraryService:
    return container.library_service


def get_recording_intake(
    container: Annotated[ServiceContainer, Depends(get_container)],
) -> RecordingIntakeService:
    return container.recording_intake


def get_document_sanitizer(
    container: Annotated[ServiceContainer, Depends(get_container)],
) -> DocumentSanitizer:
    return container.document_sanitizer


def get_audio_edit_workflow(
    container: Annotated[ServiceContainer, Depends(get_container)],
) -> AudioEditWorkflow:
    return container.audio_edit_workflow


def get_chat_service(
    container: Annotated[ServiceContainer, Depends(get_container)],
) -> ChatService:
    return container.chat_service


SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
HardwareDetectorDep = Annotated[HardwareDetector, Depends(get_hardware_detector)]
CleanupServiceDep = Annotated[CleanupService, Depends(get_cleanup_service)]
AudioServiceDep = Annotated[AudioService, Depends(get_audio_service)]
TranscriptionServiceDep = Annotated[TranscriptionService, Depends(get_transcription_service)]
SubjectRepositoryDep = Annotated[SubjectRepository, Depends(get_subject_repository)]
ExportServiceDep = Annotated[ExportService, Depends(get_export_service)]
JobRegistryDep = Annotated[JobRegistry, Depends(get_job_registry)]
DiarizationServiceDep = Annotated[DiarizationService, Depends(get_diarization_service)]
TranscriptionRepositoryDep = Annotated[
    TranscriptionRepository, Depends(get_transcription_repository)
]
TranscriptionWorkflowDep = Annotated[TranscriptionWorkflow, Depends(get_transcription_workflow)]
TrashServiceDep = Annotated[TrashService, Depends(get_trash_service)]
LibraryServiceDep = Annotated[LibraryService, Depends(get_library_service)]
RecordingIntakeDep = Annotated[RecordingIntakeService, Depends(get_recording_intake)]
AudioEditWorkflowDep = Annotated[AudioEditWorkflow, Depends(get_audio_edit_workflow)]
DocumentSanitizerDep = Annotated[DocumentSanitizer, Depends(get_document_sanitizer)]
ChatServiceDep = Annotated[ChatService, Depends(get_chat_service)]
