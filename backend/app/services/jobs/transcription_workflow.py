"""Caso de uso completo: de archivo subido a clase en la biblioteca.

Orquesta preparacion -> diarizacion -> hablante dominante -> transcripcion ->
asignacion de hablantes -> postprocesado -> persistencia -> exports. Es el
unico sitio que traduce el avance de los motores a progreso global.

Tramos de progreso (si una etapa se omite, se salta al siguiente tramo):

    preparing            0 - 5 %    ffprobe + normalizacion con FFmpeg
    diarizing            5 - 25 %   pyannote (progreso por trozos)
    detecting_speaker   25 - 27 %   hablante dominante
    transcribing        27 - 90 %   segmentos de Whisper (progreso real)
    postprocessing      90 - 95 %   hablantes por segmento + limpieza
    saving              95 - 100 %  documento atomico + exports

La diarizacion nunca tumba una clase: si no esta disponible o falla, se sigue
sin ella y queda registrado en `diarization.status`. El audio no se corta:
se diariza entero y despues se cruzan marcas de tiempo.

El trabajo tiene id propio y apunta a su clase (`target_id`): la grabacion ya
existe en la biblioteca antes de transcribir (la creo la subida o una
operacion de audio) y **nunca se toca**. Pase lo que pase, `finally` limpia
los temporales del trabajo; si algo falla, la clase queda «sin transcribir»
con el error visible y se puede reintentar sin volver a subir. Un trabajo
completado guarda el documento como version activa (las anteriores se
conservan) y regenera los exports.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from app.core.config import Settings
from app.core.exceptions import ClassTranscriberError, TranscriptionNotFoundError
from app.core.logging import get_logger
from app.models.diarization import (
    DiarizationResult,
    DiarizationStatus,
    DiarizationSummary,
    DominantSpeakerAnalysis,
)
from app.models.job import JobKind, JobStage, TranscriptionJob, utcnow
from app.models.media import MediaInfo, PreparedAudio
from app.models.recording import Recording
from app.models.transcription import AudioInfo, ProcessingMetrics, Transcription
from app.services.audio.metadata import resolve_recorded_at
from app.services.audio.service import AudioService
from app.services.diarization.assignment import SpeakerAssigner
from app.services.diarization.base import DiarizationProgress, DiarizationService
from app.services.diarization.dominant import DominantSpeakerDetector
from app.services.export.service import ExportService
from app.services.hardware.lifecycle import ModelLifecycle
from app.services.jobs.registry import JobRegistry
from app.services.library.repository import TranscriptionRepository
from app.services.postprocessing.pipeline import PostProcessingPipeline
from app.services.storage.cleanup import CleanupService
from app.services.subjects.repository import SubjectRepository
from app.services.transcription.base import (
    TranscriptionOptions,
    TranscriptionProgress,
    TranscriptionService,
)
from app.services.transcription.languages import normalise_languages
from app.utils.files import media_type_for
from app.utils.timecode import format_duration

logger = get_logger(__name__)

#: Cada cuantos puntos porcentuales se escribe una linea de log. Registrar cada
#: segmento de Whisper generaria miles de lineas por clase.
_LOG_PROGRESS_STEP = 10.0

#: Estados en los que la diarizacion consumio tiempo de verdad (se mide).
_TIMED_DIARIZATION_STATUSES = frozenset(
    {DiarizationStatus.APPLIED, DiarizationStatus.NO_SPEECH, DiarizationStatus.FAILED}
)


@dataclass
class _Timings:
    """Cronometros de cada fase (segundos de reloj)."""

    preparation: float | None = None
    diarization: float | None = None
    transcription: float | None = None
    postprocessing: float | None = None

    def to_metrics(self, total: float) -> ProcessingMetrics:
        return ProcessingMetrics(
            preparation_seconds=_round(self.preparation),
            diarization_seconds=_round(self.diarization),
            transcription_seconds=_round(self.transcription),
            postprocessing_seconds=_round(self.postprocessing),
            total_processing_seconds=_round(total),
        )


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 3)


class TranscriptionWorkflow:
    """Ejecuta la transcripcion de una grabacion y actualiza su trabajo."""

    def __init__(
        self,
        settings: Settings,
        *,
        audio_service: AudioService,
        transcription_service: TranscriptionService,
        diarization_service: DiarizationService,
        dominant_detector: DominantSpeakerDetector,
        speaker_assigner: SpeakerAssigner,
        postprocessing: PostProcessingPipeline,
        subjects: SubjectRepository,
        registry: JobRegistry,
        repository: TranscriptionRepository,
        export_service: ExportService,
        cleanup: CleanupService,
        lifecycle: ModelLifecycle | None = None,
    ) -> None:
        self._settings = settings
        self._audio = audio_service
        self._transcriber = transcription_service
        self._diarizer = diarization_service
        self._dominant = dominant_detector
        self._assigner = speaker_assigner
        self._postprocessing = postprocessing
        self._subjects = subjects
        self._registry = registry
        self._repository = repository
        self._exports = export_service
        self._cleanup = cleanup
        self._lifecycle = lifecycle or ModelLifecycle()

    # -- Alta del trabajo ---------------------------------------------------

    def create_job(
        self,
        *,
        filename: str,
        target_id: str | None = None,
        title: str | None = None,
        subject: str | None = None,
        lecture: str | None = None,
        professor_only: bool | None = None,
        model: str | None = None,
        language: str | None = None,
        file_modified_at: datetime | None = None,
    ) -> TranscriptionJob:
        """Registra un trabajo `transcribe` en estado `queued` sobre la clase `target_id`."""
        job = TranscriptionJob(
            kind=JobKind.TRANSCRIBE,
            target_id=target_id,
            filename=filename,
            title=(title or "").strip(),
            subject=subject,
            lecture=lecture,
            professor_only=(
                self._settings.professor_only_default if professor_only is None else professor_only
            ),
            model=model,
            language=language,
            file_modified_at=file_modified_at,
        )
        return self._registry.add(job)

    # -- Ejecucion ----------------------------------------------------------

    def run(self, job_id: str, source_path: Path | None = None) -> TranscriptionJob:
        """Ejecuta el trabajo de forma sincrona (se invoca en segundo plano).

        La grabacion se resuelve desde la clase (`target_id`); `source_path`
        solo existe para los tests.
        """
        job = self._registry.get(job_id)
        failed = False

        logger.info("Job %s iniciado (clase %s)", job_id, job.target_id or job_id)
        logger.info("Entrada: %s (%s)", job.filename, job.title)

        try:
            recording = self._load_recording(job)
            source = source_path or self._repository.audio_path(recording.id)
            if source is None:
                raise TranscriptionNotFoundError(
                    f"La clase '{recording.id}' no conserva su grabacion.",
                    detail="Puede haberse descartado por la politica KEEP_ORIGINAL_AUDIO.",
                )
            transcription = self._process(job_id, job, recording, source)
            self._registry.apply(job_id, lambda j: j.mark_completed(transcription))
            final = self._registry.get(job_id)
            logger.info(
                "Job %s completado en %s",
                job_id,
                format_duration(final.processing_seconds or 0.0),
            )
        except ClassTranscriberError as exc:
            failed = True
            # El detalle tecnico y el stack trace se quedan en el log; al
            # cliente solo le llega codigo + mensaje.
            logger.error(
                "Job %s fallido en la etapa '%s': %s (%s)",
                job_id,
                self._registry.get(job_id).stage.value,
                exc.message,
                exc.detail or "sin detalle",
                exc_info=True,
            )
            code, message = exc.code, exc.message
            self._registry.apply(job_id, lambda j: j.mark_failed(code, message))
        except Exception:  # pragma: no cover - salvaguarda
            failed = True
            logger.exception("Error inesperado en el job %s", job_id)
            self._registry.apply(
                job_id,
                lambda j: j.mark_failed(
                    "INTERNAL_ERROR",
                    "Se produjo un error interno durante el procesamiento.",
                ),
            )
        finally:
            # El id del trabajo no es el de la clase: solo se van sus temporales.
            report = self._cleanup.cleanup_job(job_id, failed=failed)
            logger.info("Temporales del job %s limpiados (%s)", job_id, report.describe())

        return self._registry.get(job_id)

    def _load_recording(self, job: TranscriptionJob) -> Recording:
        """Ficha de la clase a transcribir (leida o derivada); nunca la crea el trabajo."""
        target_id = job.target_id or job.id
        try:
            recording = self._repository.get_recording(target_id)
        except TranscriptionNotFoundError:
            if job.target_id is not None:
                raise
            # Trabajo sin clase previa (compatibilidad): la ficha sale del trabajo.
            recording = Recording(
                id=target_id,
                title=job.title,
                original_filename=job.filename,
                subject=job.subject,
                lecture=job.lecture,
                created_at=job.created_at,
                professor_only=job.professor_only,
            )
        # Las preferencias de esta transcripcion mandan sobre la ficha.
        return recording.model_copy(update={"professor_only": job.professor_only})

    # -- Etapas -------------------------------------------------------------

    def _process(
        self, job_id: str, job: TranscriptionJob, recording: Recording, source_path: Path
    ) -> Transcription:
        started = time.perf_counter()
        timings = _Timings()

        profile = self._subjects.find(recording.subject)
        model_name = job.model or (profile.whisper_model if profile else None)
        options = TranscriptionOptions(
            initial_prompt=profile.initial_prompt if profile else None,
            subject=recording.subject,
            lecture=recording.lecture,
            model=model_name or None,
            # None: detectar el idioma en cada tramo, entre los de la asignatura.
            language=job.language,
            allowed_languages=normalise_languages(profile.languages if profile else None),
        )

        # -- preparing ------------------------------------------------------
        phase = time.perf_counter()
        self._registry.apply(job_id, lambda j: j.mark_processing())
        self._registry.advance(job_id, JobStage.PREPARING, ratio=0.2)

        info = self._audio.inspect(source_path)
        logger.info("Duracion: %.1f segundos", info.duration_seconds)
        self._registry.advance(
            job_id, JobStage.PREPARING, ratio=0.5, duration_seconds=info.duration_seconds
        )
        self._log_engine(options.model)

        with self._audio.prepared_audio(job_id, source_path) as prepared:
            self._registry.advance(job_id, JobStage.PREPARING, ratio=1.0)
            timings.preparation = time.perf_counter() - phase

            # -- diarizing + detecting_speaker --------------------------------
            phase = time.perf_counter()
            summary, result, analysis = self._diarize(job_id, job, prepared)
            if summary.status in _TIMED_DIARIZATION_STATUSES:
                timings.diarization = time.perf_counter() - phase
            self._registry.apply(job_id, lambda j: j.set_diarization(summary))

            # -- transcribing ---------------------------------------------------
            phase = time.perf_counter()
            reporter = _ProgressReporter(job_id, self._registry)
            with self._lifecycle.exclusive("transcription"):
                transcription = self._transcriber.transcribe(prepared, options, reporter)
            timings.transcription = time.perf_counter() - phase
            if not self._settings.whisper_keep_loaded:
                self._transcriber.release()
                self._lifecycle.free_gpu_memory("whisper liberado")

        # -- postprocessing -------------------------------------------------
        phase = time.perf_counter()
        self._registry.advance(job_id, JobStage.POSTPROCESSING)
        if result is not None and analysis is not None:
            segments = self._assigner.assign(transcription.segments, result, analysis)
            transcription = transcription.model_copy(update={"segments": segments})
            logger.info(
                "Segmentos etiquetados: %d de profesor, %d de otros, %d sin hablante",
                sum(1 for s in segments if s.is_professor),
                sum(1 for s in segments if s.speaker and not s.is_professor),
                sum(1 for s in segments if s.speaker is None),
            )
        self._registry.advance(job_id, JobStage.POSTPROCESSING, ratio=0.5)
        transcription = self._postprocessing.run(transcription, profile)
        timings.postprocessing = time.perf_counter() - phase

        document, sealed = self._finalise(
            job_id, job, recording, transcription, source_path, info, summary, timings, started
        )
        self._registry.advance(job_id, JobStage.POSTPROCESSING, ratio=1.0)

        # -- saving ---------------------------------------------------------
        # Orden: ficha (marcador de biblioteca) -> version activa -> exports.
        self._registry.advance(job_id, JobStage.SAVING)
        self._repository.save_recording(sealed)
        self._repository.save_version(document)
        self._registry.advance(job_id, JobStage.SAVING, ratio=0.5)
        self._exports.write_exports(document, self._repository.transcript_dir(sealed.id))
        self._registry.advance(job_id, JobStage.SAVING, ratio=0.9)

        return document

    def _diarize(
        self, job_id: str, job: TranscriptionJob, prepared: PreparedAudio
    ) -> tuple[DiarizationSummary, DiarizationResult | None, DominantSpeakerAnalysis | None]:
        """Diariza si procede. Nunca lanza: devuelve un resumen con lo que paso."""
        if not job.professor_only:
            return (
                DiarizationSummary(
                    status=DiarizationStatus.DISABLED,
                    enabled=self._settings.diarization_enabled,
                    professor_only_requested=False,
                    detail="El usuario no pidio priorizar la voz principal.",
                ),
                None,
                None,
            )
        if not self._settings.diarization_enabled:
            return (
                DiarizationSummary(
                    status=DiarizationStatus.DISABLED,
                    enabled=False,
                    professor_only_requested=True,
                    detail="La diarizacion esta desactivada (DIARIZATION_ENABLED=false).",
                ),
                None,
                None,
            )
        issue = self._diarizer.runtime_issue()
        if issue:
            logger.warning("Diarizacion omitida: %s", issue)
            return (
                DiarizationSummary(
                    status=DiarizationStatus.UNAVAILABLE,
                    enabled=True,
                    professor_only_requested=True,
                    engine=self._diarizer.engine_name,
                    model=self._settings.diarization_model,
                    detail=issue,
                ),
                None,
                None,
            )

        self._registry.advance(job_id, JobStage.DIARIZING, ratio=0.0)
        try:
            with self._lifecycle.exclusive("diarization"):
                try:
                    result = self._diarizer.diarize(
                        prepared, _DiarizationReporter(job_id, self._registry)
                    )
                finally:
                    # Se libera pyannote ANTES de cargar Whisper: en una GPU de
                    # portatil no caben los dos modelos a la vez.
                    self._diarizer.release()
                    self._lifecycle.free_gpu_memory("diarizacion terminada")
        except Exception as exc:
            detail = exc.detail if isinstance(exc, ClassTranscriberError) else type(exc).__name__
            logger.error(
                "La diarizacion fallo; se continua sin filtrado de hablantes (%s)",
                detail,
                exc_info=True,
            )
            return (
                DiarizationSummary(
                    status=DiarizationStatus.FAILED,
                    enabled=True,
                    professor_only_requested=True,
                    engine=self._diarizer.engine_name,
                    model=self._settings.diarization_model,
                    detail="La diarizacion fallo; se conserva la transcripcion completa.",
                ),
                None,
                None,
            )

        self._registry.advance(job_id, JobStage.DETECTING_SPEAKER, ratio=0.0)
        analysis = self._dominant.analyse(result)
        summary = DiarizationSummary.from_analysis(result, analysis, professor_only_requested=True)
        self._registry.advance(job_id, JobStage.DETECTING_SPEAKER, ratio=1.0)
        if summary.dominant_speaker_confident:
            logger.info(
                "Profesor detectado: %s (%.0f%% del tiempo hablado, %d hablantes)",
                summary.dominant_speaker,
                (summary.dominant_speaker_share or 0.0) * 100,
                summary.speaker_count,
            )
        return summary, result, analysis

    def _finalise(
        self,
        job_id: str,
        job: TranscriptionJob,
        recording: Recording,
        transcription: Transcription,
        source_path: Path,
        info: MediaInfo,
        summary: DiarizationSummary,
        timings: _Timings,
        started: float,
    ) -> tuple[Transcription, Recording]:
        """Sella el documento con la ficha (id, titulo, fecha, audio, metricas).

        La ficha manda: titulo, asignatura y referencia salen de ella. La fecha
        de la clase se conserva si la ficha ya la tenia; si no (clase antigua o
        sin ficha), se resuelve ahora y se guarda en la ficha.
        """
        state = self._registry.get(job_id)
        if recording.recorded_at is not None and recording.recorded_at_source is not None:
            recorded_at, recorded_source = recording.recorded_at, recording.recorded_at_source
        else:
            recorded_at, recorded_source = resolve_recorded_at(
                info.tags, job.file_modified_at, recording.created_at
            )
        logger.info("Fecha de la clase: %s (%s)", recorded_at.isoformat(), recorded_source.value)
        audio = AudioInfo(
            filename=source_path.name,
            media_type=media_type_for(source_path.name),
            duration_seconds=info.duration_seconds,
            size_bytes=info.size_bytes,
        )
        sealed = recording.model_copy(
            update={
                "recorded_at": recorded_at,
                "recorded_at_source": recorded_source,
                "audio": audio,
                "professor_only": job.professor_only,
            }
        )
        document = transcription.model_copy(
            update={
                "id": recording.id,
                "version_id": None,  # lo asigna el repositorio al guardar la version
                "title": recording.title,
                "filename": recording.original_filename,
                "original_filename": recording.original_filename,
                "subject": recording.subject,
                "lecture": recording.lecture,
                "started_at": state.started_at,
                "completed_at": utcnow(),
                "recorded_at": recorded_at,
                "recorded_at_source": recorded_source,
                "duration_seconds": transcription.duration_seconds or info.duration_seconds,
                "audio": audio,
                "diarization": summary,
                "metrics": timings.to_metrics(time.perf_counter() - started),
            }
        )
        return document, sealed

    def _log_engine(self, model: str | None) -> None:
        """Deja en el log con que se va a transcribir esta clase."""
        info = self._transcriber.describe()
        logger.info("Motor: %s", info.get("engine"))
        logger.info("Modelo: %s", model or info.get("model"))
        logger.info(
            "Dispositivo de transcripcion: %s (%s)",
            info.get("resolved_device"),
            info.get("compute_type"),
        )
        gpu = info.get("gpu")
        name = getattr(gpu, "name", None)
        if name:
            logger.info("GPU: %s", name)


class _ProgressReporter:
    """Traduce el avance de Whisper al tramo `transcribing` del trabajo."""

    def __init__(self, job_id: str, registry: JobRegistry) -> None:
        self._job_id = job_id
        self._registry = registry
        self._last_logged = 0.0

    def __call__(self, update: TranscriptionProgress) -> None:
        job = self._registry.advance(
            self._job_id,
            JobStage.TRANSCRIBING,
            ratio=update.ratio,
            processed_seconds=update.processed_seconds,
            duration_seconds=update.total_seconds,
        )
        if job.progress - self._last_logged >= _LOG_PROGRESS_STEP:
            self._last_logged = job.progress
            logger.info("Job %s progreso: %.0f%%", self._job_id, job.progress)


class _DiarizationReporter:
    """Traduce el avance de pyannote al tramo `diarizing` del trabajo."""

    def __init__(self, job_id: str, registry: JobRegistry) -> None:
        self._job_id = job_id
        self._registry = registry

    def __call__(self, update: DiarizationProgress) -> None:
        self._registry.advance(self._job_id, JobStage.DIARIZING, ratio=update.ratio)
