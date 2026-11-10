"""Contenedor de servicios (composition root).

Aqui se construyen y se conectan todos los servicios una unica vez. Los
endpoints reciben lo que necesitan por inyeccion de dependencias y nunca
instancian servicios por su cuenta.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

from app.core.config import Settings, get_settings
from app.services.audio.service import AudioService
from app.services.chat.base import ChatProvider
from app.services.chat.ollama import OllamaChatProvider
from app.services.chat.service import ChatService
from app.services.chat.store import ChatStore
from app.services.diarization.assignment import SpeakerAssigner
from app.services.diarization.base import DiarizationService
from app.services.diarization.dominant import DominantSpeakerDetector
from app.services.diarization.factory import (
    create_diarization_service,
    create_dominant_speaker_detector,
    create_speaker_assigner,
)
from app.services.export.service import ExportService
from app.services.hardware.cuda_runtime import CudaRuntime
from app.services.hardware.detector import HardwareDetector
from app.services.hardware.lifecycle import ModelLifecycle
from app.services.jobs.audio_edit_workflow import AudioEditWorkflow
from app.services.jobs.registry import InMemoryJobRegistry, JobRegistry
from app.services.jobs.transcription_workflow import TranscriptionWorkflow
from app.services.library.intake import RecordingIntakeService
from app.services.library.repository import (
    FileSystemTranscriptionRepository,
    TranscriptionRepository,
)
from app.services.library.service import LibraryService
from app.services.postprocessing.pipeline import PostProcessingPipeline
from app.services.sanitize.service import DocumentSanitizer
from app.services.storage.cleanup import CleanupService
from app.services.storage.paths import StoragePaths
from app.services.storage.trash import TrashService
from app.services.subjects.repository import SubjectRepository
from app.services.transcription.base import TranscriptionService
from app.services.transcription.factory import create_transcription_service


@dataclass
class ServiceContainer:
    """Grafo de dependencias de la aplicacion."""

    settings: Settings

    # -- Hardware -----------------------------------------------------------

    @cached_property
    def hardware(self) -> HardwareDetector:
        return HardwareDetector(self.settings)

    @cached_property
    def cuda_runtime(self) -> CudaRuntime:
        return CudaRuntime()

    @cached_property
    def model_lifecycle(self) -> ModelLifecycle:
        return ModelLifecycle()

    # -- Almacenamiento -----------------------------------------------------

    @cached_property
    def storage_paths(self) -> StoragePaths:
        return StoragePaths(self.settings)

    @cached_property
    def cleanup_service(self) -> CleanupService:
        return CleanupService(self.settings, paths=self.storage_paths)

    @cached_property
    def transcription_repository(self) -> TranscriptionRepository:
        return FileSystemTranscriptionRepository(self.settings, paths=self.storage_paths)

    @cached_property
    def trash_service(self) -> TrashService:
        return TrashService(self.settings, paths=self.storage_paths)

    # -- Motores ------------------------------------------------------------

    @cached_property
    def audio_service(self) -> AudioService:
        return AudioService(self.settings, paths=self.storage_paths)

    @cached_property
    def transcription_service(self) -> TranscriptionService:
        return create_transcription_service(self.settings, self.hardware, self.cuda_runtime)

    @cached_property
    def diarization_service(self) -> DiarizationService:
        return create_diarization_service(self.settings, self.hardware)

    @cached_property
    def dominant_speaker_detector(self) -> DominantSpeakerDetector:
        return create_dominant_speaker_detector(self.settings)

    @cached_property
    def speaker_assigner(self) -> SpeakerAssigner:
        return create_speaker_assigner(self.settings)

    @cached_property
    def postprocessing(self) -> PostProcessingPipeline:
        return PostProcessingPipeline()

    @cached_property
    def subjects(self) -> SubjectRepository:
        return SubjectRepository(self.settings)

    @cached_property
    def export_service(self) -> ExportService:
        return ExportService()

    @cached_property
    def document_sanitizer(self) -> DocumentSanitizer:
        return DocumentSanitizer(self.settings)

    # -- Trabajos -----------------------------------------------------------

    @cached_property
    def job_registry(self) -> JobRegistry:
        return InMemoryJobRegistry()

    @cached_property
    def transcription_workflow(self) -> TranscriptionWorkflow:
        return TranscriptionWorkflow(
            self.settings,
            audio_service=self.audio_service,
            transcription_service=self.transcription_service,
            diarization_service=self.diarization_service,
            dominant_detector=self.dominant_speaker_detector,
            speaker_assigner=self.speaker_assigner,
            postprocessing=self.postprocessing,
            subjects=self.subjects,
            registry=self.job_registry,
            repository=self.transcription_repository,
            export_service=self.export_service,
            cleanup=self.cleanup_service,
            lifecycle=self.model_lifecycle,
        )

    @cached_property
    def audio_edit_workflow(self) -> AudioEditWorkflow:
        return AudioEditWorkflow(
            self.settings,
            audio=self.audio_service,
            repository=self.transcription_repository,
            registry=self.job_registry,
            cleanup=self.cleanup_service,
            exports=self.export_service,
            library=self.library_service,
            subjects=self.subjects,
            detector=self.dominant_speaker_detector,
            paths=self.storage_paths,
            transcription_workflow=self.transcription_workflow,
        )

    # -- Biblioteca ---------------------------------------------------------

    @cached_property
    def recording_intake(self) -> RecordingIntakeService:
        return RecordingIntakeService(
            audio=self.audio_service,
            repository=self.transcription_repository,
            subjects=self.subjects,
            cleanup=self.cleanup_service,
        )

    @cached_property
    def library_service(self) -> LibraryService:
        return LibraryService(
            repository=self.transcription_repository,
            exports=self.export_service,
            registry=self.job_registry,
            trash=self.trash_service,
            subjects=self.subjects,
        )

    # -- Chat sobre la transcripcion ----------------------------------------

    @cached_property
    def chat_provider(self) -> ChatProvider:
        return OllamaChatProvider(self.settings)

    @cached_property
    def chat_service(self) -> ChatService:
        return ChatService(
            self.settings,
            provider=self.chat_provider,
            store=ChatStore(self.storage_paths),
            library=self.library_service,
            repository=self.transcription_repository,
            make_room=self._free_gpu_for_chat,
        )

    def _free_gpu_for_chat(self) -> None:
        """Descarga Whisper si esta residente y nadie lo usa.

        Whisper (~3 GB) y el modelo del chat no caben juntos en una GPU de
        8 GB: Ollama acabaria ejecutando parte del modelo en CPU. Recargar
        Whisper en la siguiente transcripcion cuesta ~10 s; se respeta un
        trabajo en curso.
        """
        if any(not job.is_terminal for job in self.job_registry.list()):
            return
        self.transcription_service.release()
        self.model_lifecycle.free_gpu_memory("chat con la clase")


def build_container(settings: Settings | None = None) -> ServiceContainer:
    """Crea el contenedor de servicios de la aplicacion."""
    return ServiceContainer(settings=settings or get_settings())
