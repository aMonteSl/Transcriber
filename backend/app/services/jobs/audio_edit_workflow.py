"""Operaciones de audio en segundo plano: dividir, recortar, unir y mejorar.

Cada operacion produce **grabaciones nuevas** (clases con ficha propia); las
fuentes solo se leen y nunca se renombran, mueven ni borran. Un trabajo tiene
id propio (`kind=audio_edit`), apunta a sus fuentes (`source_ids`) y a los
productos que crea (`product_ids`, generados antes de arrancar FFmpeg).

Fases y tramos de progreso:

    preparing        0 - 5 %    validar tramos, ffprobe de las fuentes
    editing          5 - 90 %   FFmpeg por producto (progreso real; `(i + r) / N`)
    postprocessing  90 - 95 %   ffprobe de los productos, transcripcion derivada,
                                forma de onda (todo en `data/temp/<job_id>/`)
    saving          95 - 100 %  confirmacion producto a producto

Confirmar un producto es: mover su carpeta temporal a `data/audio/<pid>/`
(rename atomico, nunca sobrescribe) -> guardar la transcripcion derivada (si
la hay) -> escribir `recording.json` **el ultimo** (marcador de biblioteca).
Si falla el producto k, los ya confirmados se deshacen (ids nuevos: seguro) y
el trabajo se marca fallido; los temporales se barren siempre. Hasta que existe
la ficha, la limpieza de arranque trata `audio/<pid>` como huerfano.

Concurrencia: un semaforo limita las operaciones de FFmpeg simultaneas
(`AUDIO_EDIT_MAX_CONCURRENT`) y una cola acotada (`AUDIO_EDIT_MAX_QUEUED`)
rechaza con 409 `AUDIO_EDIT_BUSY` lo que no cabe. No toma el `ModelLifecycle`
de la GPU: puede solapar con una transcripcion.
"""

from __future__ import annotations

import re
import threading
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.core.exceptions import (
    AudioEditBusyError,
    ClassTranscriberError,
    InvalidAudioRangeError,
    TranscriptionNotFoundError,
)
from app.core.logging import get_logger
from app.models.job import JobKind, JobStage, TranscriptionJob
from app.models.media import MediaInfo
from app.models.recording import Recording, RecordingOrigin
from app.models.transcription import AudioInfo, RecordedAtSource, Transcription
from app.services.audio.ffmpeg import can_stream_copy_concat, product_suffix
from app.services.audio.ranges import (
    Range,
    complement,
    parts_from_points,
    total_length,
    validate_cut_points,
    validate_ranges,
)
from app.services.audio.service import AudioService
from app.services.diarization.dominant import DominantSpeakerDetector
from app.services.export.service import ExportService
from app.services.jobs.registry import JobRegistry
from app.services.jobs.transcription_workflow import TranscriptionWorkflow
from app.services.library.derive import (
    DerivedContext,
    ProductIdentity,
    concatenate_transcriptions,
    copy_for_enhanced,
    cut_out_ranges,
    split_transcription,
)
from app.services.library.repository import TranscriptionRepository
from app.services.library.service import LibraryService
from app.services.storage.cleanup import CleanupService
from app.services.storage.paths import ORIGINAL_STEM, StoragePaths, validate_job_id
from app.services.subjects.repository import SubjectRepository
from app.utils.files import media_type_for
from app.utils.timecode import format_hhmmss

logger = get_logger(__name__)

_UNSAFE = re.compile(r"[\\/:*?\"<>|\x00-\x1f]+")


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return uuid.uuid4().hex


def _safe_stem(title: str) -> str:
    cleaned = _UNSAFE.sub(" ", title).strip().strip(".")
    return cleaned or "grabacion"


@dataclass(frozen=True)
class ProductSpec:
    """Como se guarda un producto: titulo y asignatura (None = sin clasificar)."""

    title: str
    subject: str | None = None

    def as_dict(self) -> dict[str, str | None]:
        return {"title": self.title, "subject": self.subject}


@dataclass
class _Source:
    recording: Recording
    path: Path
    info: MediaInfo
    transcription: Transcription | None


@dataclass
class _Product:
    product_id: str
    spec: ProductSpec
    label: str
    suffix: str
    #: Tramos de la fuente que componen el producto (para la ficha).
    ranges: list[Range]
    #: Desplazamiento de la fecha de la clase respecto a la fuente.
    offset_seconds: float
    temp_dir: Path
    output: Path
    info: MediaInfo | None = None
    transcription: Transcription | None = None
    recording: Recording | None = None
    detail: str | None = None
    #: Fuentes cuya transcripcion se reaprovecha (unir: todas).
    source_ids: list[str] = field(default_factory=list)


class AudioEditWorkflow:
    """Crea y ejecuta trabajos `audio_edit`."""

    def __init__(
        self,
        settings: Settings,
        *,
        audio: AudioService,
        repository: TranscriptionRepository,
        registry: JobRegistry,
        cleanup: CleanupService,
        exports: ExportService,
        library: LibraryService,
        subjects: SubjectRepository,
        detector: DominantSpeakerDetector,
        paths: StoragePaths,
        transcription_workflow: TranscriptionWorkflow,
    ) -> None:
        self._settings = settings
        self._audio = audio
        self._repository = repository
        self._registry = registry
        self._cleanup = cleanup
        self._exports = exports
        self._library = library
        self._subjects = subjects
        self._detector = detector
        self._paths = paths
        self._transcriptions = transcription_workflow
        self._slots = threading.BoundedSemaphore(settings.audio_edit_max_concurrent)
        self._queue_lock = threading.Lock()
        self._pending = 0

    # -- Alta de trabajos ---------------------------------------------------

    def create_split_job(
        self,
        source_id: str,
        cuts: Sequence[str | float | int],
        *,
        products: Sequence[ProductSpec] | None = None,
        inbox: bool = False,
        reuse_transcription: bool = True,
        transcribe_after: bool = False,
        exact: bool = False,
        model: str | None = None,
    ) -> TranscriptionJob:
        source = self._library.ensure_operable(source_id, action="dividir")
        duration = self._duration_of(source)
        points = validate_cut_points(
            cuts,
            duration=duration,
            min_gap=self._settings.audio_min_part_seconds,
            max_parts=self._settings.audio_max_parts,
        )
        parts = parts_from_points(points, duration)
        specs = self._resolve_specs(
            products,
            count=len(parts),
            inbox=inbox,
            default=lambda i: f"{source.title} (parte {i + 1}/{len(parts)})",
        )
        return self._register(
            operation="split",
            sources=[source],
            specs=specs,
            model=model,
            options={
                "cuts": points,
                "parts": [[s, e] for s, e in parts],
                "inbox": inbox,
                "reuse_transcription": reuse_transcription,
                "transcribe_after": transcribe_after,
                "exact": exact,
            },
        )

    def create_trim_job(
        self,
        source_id: str,
        remove: Sequence[Sequence[str | float | int]],
        *,
        product: ProductSpec | None = None,
        inbox: bool = False,
        reuse_transcription: bool = True,
        transcribe_after: bool = False,
        exact: bool = False,
        model: str | None = None,
    ) -> TranscriptionJob:
        source = self._library.ensure_operable(source_id, action="recortar")
        duration = self._duration_of(source)
        removed = validate_ranges(
            remove,
            duration=duration,
            min_length=self._settings.audio_min_part_seconds,
            max_ranges=self._settings.audio_max_parts,
        )
        kept = complement(removed, duration, min_length=self._settings.audio_min_part_seconds)
        specs = self._resolve_specs(
            [product] if product else None,
            count=1,
            inbox=inbox,
            default=lambda i: f"{source.title} (recortada)",
        )
        return self._register(
            operation="trim",
            sources=[source],
            specs=specs,
            model=model,
            options={
                "remove": [[s, e] for s, e in removed],
                "kept": [[s, e] for s, e in kept],
                "inbox": inbox,
                "reuse_transcription": reuse_transcription,
                "transcribe_after": transcribe_after,
                "exact": exact,
            },
        )

    def create_merge_job(
        self,
        source_ids: Sequence[str],
        *,
        product: ProductSpec | None = None,
        inbox: bool = False,
        reuse_transcription: bool = False,
        transcribe_after: bool = False,
        model: str | None = None,
    ) -> TranscriptionJob:
        ids = [validate_job_id(source_id) for source_id in source_ids]
        if len(ids) < 2:
            raise InvalidAudioRangeError("Hacen falta al menos dos grabaciones para unir.")
        if len(ids) > self._settings.audio_max_merge_sources:
            raise InvalidAudioRangeError(
                f"Demasiadas grabaciones: {len(ids)} "
                f"(maximo {self._settings.audio_max_merge_sources})."
            )
        if len(set(ids)) != len(ids):
            raise InvalidAudioRangeError("Una grabacion no puede unirse consigo misma.")
        sources = [self._library.ensure_operable(source_id, action="unir") for source_id in ids]
        default_title = " + ".join(s.title for s in sources)
        specs = self._resolve_specs(
            [product] if product else None,
            count=1,
            inbox=inbox,
            default=lambda i: default_title[:200],
        )
        return self._register(
            operation="merge",
            sources=sources,
            specs=specs,
            model=model,
            options={
                "inbox": inbox,
                "reuse_transcription": reuse_transcription,
                "transcribe_after": transcribe_after,
            },
        )

    def create_enhance_job(
        self,
        source_id: str,
        *,
        product: ProductSpec | None = None,
        inbox: bool = False,
        normalize: bool = True,
        denoise: bool = True,
        highpass: bool = True,
        remove_silence: bool = False,
        reuse_transcription: bool = True,
        transcribe_after: bool = False,
        model: str | None = None,
    ) -> TranscriptionJob:
        source = self._library.ensure_operable(source_id, action="mejorar")
        if not any((normalize, denoise, highpass, remove_silence)):
            raise InvalidAudioRangeError("Elige al menos una mejora.")
        specs = self._resolve_specs(
            [product] if product else None,
            count=1,
            inbox=inbox,
            default=lambda i: f"{source.title} (mejorada)",
        )
        return self._register(
            operation="enhance",
            sources=[source],
            specs=specs,
            model=model,
            options={
                "normalize": normalize,
                "denoise": denoise,
                "highpass": highpass,
                "remove_silence": remove_silence,
                "inbox": inbox,
                # Quitar silencios cambia la linea temporal: no hay nada que reaprovechar.
                "reuse_transcription": reuse_transcription and not remove_silence,
                "transcribe_after": transcribe_after,
            },
        )

    # -- Ejecucion ----------------------------------------------------------

    def run(self, job_id: str) -> TranscriptionJob:
        """Ejecuta el trabajo (en segundo plano). Nunca toca las fuentes."""
        job = self._registry.get(job_id)
        failed = False
        committed: list[_Product] = []
        products: list[_Product] = []
        follow_ups: list[str] = []
        logger.info(
            "Job %s (%s) en cola: fuentes %s -> productos %s",
            job_id,
            job.operation,
            job.source_ids,
            job.product_ids,
        )
        self._slots.acquire()
        try:
            self._registry.apply(job_id, lambda j: j.mark_processing())
            self._registry.advance(job_id, JobStage.PREPARING, ratio=0.2)
            sources = [self._load_source(source_id) for source_id in job.source_ids]
            products = self._plan(job, sources)
            self._registry.advance(job_id, JobStage.PREPARING, ratio=1.0)

            self._render_all(job, sources, products)

            self._registry.advance(job_id, JobStage.POSTPROCESSING, ratio=0.0)
            self._describe_products(job, sources, products)
            self._registry.advance(job_id, JobStage.POSTPROCESSING, ratio=1.0)

            self._registry.advance(job_id, JobStage.SAVING, ratio=0.0)
            for index, product in enumerate(products):
                self._commit(product)
                committed.append(product)
                self._registry.advance(
                    job_id, JobStage.SAVING, ratio=0.9 * (index + 1) / len(products)
                )
            follow_ups = self._queue_transcriptions(job, products)
            self._registry.apply(job_id, lambda j: j.mark_completed())
            logger.info("Job %s completado: %d producto(s)", job_id, len(products))
        except ClassTranscriberError as exc:
            failed = True
            logger.error(
                "Job %s fallido en '%s': %s (%s)",
                job_id,
                self._registry.get(job_id).stage.value,
                exc.message,
                exc.detail or "sin detalle",
                exc_info=True,
            )
            self._rollback(products)
            code, message = exc.code, exc.message
            self._registry.apply(job_id, lambda j: j.mark_failed(code, message))
        except Exception:  # pragma: no cover - salvaguarda
            failed = True
            logger.exception("Error inesperado en el job %s", job_id)
            self._rollback(products)
            self._registry.apply(
                job_id,
                lambda j: j.mark_failed(
                    "INTERNAL_ERROR", "Se produjo un error interno durante la operacion."
                ),
            )
        finally:
            self._slots.release()
            with self._queue_lock:
                self._pending = max(0, self._pending - 1)
            report = self._cleanup.cleanup_job(job_id, failed=failed, product_ids=job.product_ids)
            logger.info("Temporales del job %s limpiados (%s)", job_id, report.describe())

        if not failed:
            for follow_up in follow_ups:
                self._transcriptions.run(follow_up)
        return self._registry.get(job_id)

    # -- Alta: internos -----------------------------------------------------

    def _resolve_specs(
        self,
        products: Sequence[ProductSpec] | None,
        *,
        count: int,
        inbox: bool,
        default: Callable[[int], str],
    ) -> list[ProductSpec]:
        if products is not None and len(products) != count:
            raise InvalidAudioRangeError(
                f"Se esperaban {count} producto(s) y se han indicado {len(products)}."
            )
        specs: list[ProductSpec] = []
        for index in range(count):
            given = products[index] if products else None
            title = (given.title if given else "").strip() or default(index)
            subject = None if inbox else (given.subject if given else None)
            if subject:
                self._subjects.get(subject)  # SubjectNotFoundError si no existe
            specs.append(ProductSpec(title=title[:200], subject=subject))
        return specs

    def _duration_of(self, recording: Recording) -> float:
        if recording.duration_seconds > 0:
            return recording.duration_seconds
        path = self._repository.audio_path(recording.id)
        if path is None:
            raise TranscriptionNotFoundError(f"La clase '{recording.id}' no conserva su grabacion.")
        return self._audio.inspect(path).duration_seconds

    def _register(
        self,
        *,
        operation: str,
        sources: Sequence[Recording],
        specs: Sequence[ProductSpec],
        model: str | None,
        options: dict[str, Any],
    ) -> TranscriptionJob:
        limit = self._settings.audio_edit_max_queued + self._settings.audio_edit_max_concurrent
        with self._queue_lock:
            if self._pending >= limit:
                raise AudioEditBusyError(
                    "Hay demasiadas operaciones de audio en cola; intentalo en unos minutos.",
                    detail=f"Limite: {limit} trabajos simultaneos o en espera.",
                )
            self._pending += 1
        first = sources[0]
        job = TranscriptionJob(
            kind=JobKind.AUDIO_EDIT,
            operation=operation,
            filename=first.original_filename,
            title=specs[0].title,
            subject=specs[0].subject,
            lecture=first.lecture,
            professor_only=first.professor_only,
            model=model,
            source_ids=[s.id for s in sources],
            product_ids=[_new_id() for _ in specs],
            options={**options, "products": [spec.as_dict() for spec in specs]},
        )
        return self._registry.add(job)

    # -- Ejecucion: internos ------------------------------------------------

    def _load_source(self, source_id: str) -> _Source:
        recording = self._repository.get_recording(source_id)
        path = self._repository.audio_path(source_id)
        if path is None:
            raise TranscriptionNotFoundError(
                f"La clase '{source_id}' no conserva su grabacion.",
                detail="Puede haberse descartado por la politica KEEP_ORIGINAL_AUDIO.",
            )
        info = self._audio.inspect(path)
        transcription = (
            self._repository.get(source_id)
            if self._repository.has_transcription(source_id)
            else None
        )
        return _Source(recording=recording, path=path, info=info, transcription=transcription)

    def _plan(self, job: TranscriptionJob, sources: Sequence[_Source]) -> list[_Product]:
        """Productos con su tramo, sufijo y carpeta temporal. Re-valida con la duracion real."""
        options = job.options
        specs = [ProductSpec(**spec) for spec in options.get("products", [])]
        products: list[_Product] = []
        operation = job.operation
        exact = bool(options.get("exact", False))

        def _make(
            index: int, ranges: list[Range], suffix: str, label: str, offset: float
        ) -> _Product:
            product_id = job.product_ids[index]
            temp_dir = self._paths.product_dir(job.id, product_id)
            return _Product(
                product_id=product_id,
                spec=specs[index],
                label=label,
                suffix=suffix,
                ranges=ranges,
                offset_seconds=offset,
                temp_dir=temp_dir,
                output=temp_dir / f"{ORIGINAL_STEM}{suffix}",
            )

        if operation == "split":
            source = sources[0]
            duration = source.info.duration_seconds
            points = validate_cut_points(
                options["cuts"],
                duration=duration,
                min_gap=self._settings.audio_min_part_seconds,
                max_parts=self._settings.audio_max_parts,
            )
            parts = parts_from_points(points, duration)
            suffix = ".m4a" if exact else product_suffix(source.path)
            for index, (start, end) in enumerate(parts):
                label = f"parte {index + 1} de {len(parts)}"
                products.append(_make(index, [(start, end)], suffix, label, start))
        elif operation == "trim":
            source = sources[0]
            duration = source.info.duration_seconds
            removed = validate_ranges(
                options["remove"],
                duration=duration,
                min_length=self._settings.audio_min_part_seconds,
                max_ranges=self._settings.audio_max_parts,
            )
            kept = complement(removed, duration, min_length=self._settings.audio_min_part_seconds)
            suffix = ".m4a" if exact else product_suffix(source.path)
            products.append(_make(0, kept, suffix, "recortada", kept[0][0]))
        elif operation == "merge":
            infos = [s.info for s in sources]
            suffix = product_suffix(sources[0].path) if can_stream_copy_concat(infos) else ".m4a"
            ranges = [(0.0, s.info.duration_seconds) for s in sources]
            products.append(_make(0, ranges, suffix, "union", 0.0))
        elif operation == "enhance":
            source = sources[0]
            products.append(
                _make(0, [(0.0, source.info.duration_seconds)], ".m4a", "mejorada", 0.0)
            )
        else:  # pragma: no cover - defensivo
            raise InvalidAudioRangeError(f"Operacion desconocida: {operation}.")
        return products

    def _render_all(
        self, job: TranscriptionJob, sources: Sequence[_Source], products: Sequence[_Product]
    ) -> None:
        total = len(products)
        options = job.options
        exact = bool(options.get("exact", False))
        for index, product in enumerate(products):
            product.temp_dir.mkdir(parents=True, exist_ok=True)
            self._registry.advance(job.id, JobStage.EDITING, ratio=index / total)

            def _progress(ratio: float, index: int = index) -> None:
                self._registry.advance(job.id, JobStage.EDITING, ratio=(index + ratio) / total)

            metadata = self._metadata_for(product, sources)
            if job.operation == "split":
                source = sources[0]
                start, end = product.ranges[0]
                self._audio.cut(
                    source.path,
                    product.output,
                    start=start,
                    end=end,
                    info=source.info,
                    copy=not exact,
                    metadata=metadata,
                    progress=_progress,
                )
                product.detail = "corte exacto (AAC)" if exact else "sin recodificar"
            elif job.operation == "trim":
                source = sources[0]
                self._audio.keep_ranges(
                    source.path,
                    product.output,
                    product.ranges,
                    info=source.info,
                    copy=not exact,
                    workdir=self._paths.for_job(job.id).temp_dir / "work",
                    metadata=metadata,
                    progress=_progress,
                )
                product.detail = "corte exacto (AAC)" if exact else "sin recodificar"
            elif job.operation == "merge":
                infos = [s.info for s in sources]
                copy = can_stream_copy_concat(infos)
                self._audio.concat(
                    [s.path for s in sources],
                    product.output,
                    infos=infos,
                    list_file=self._paths.for_job(job.id).temp_dir / "concat.txt",
                    copy=copy,
                    metadata=metadata,
                    progress=_progress,
                )
                product.detail = (
                    "sin recodificar" if copy else "recodificada a AAC (fuentes distintas)"
                )
            elif job.operation == "enhance":
                source = sources[0]
                self._audio.enhance(
                    source.path,
                    product.output,
                    info=source.info,
                    normalize=bool(options.get("normalize", True)),
                    denoise=bool(options.get("denoise", True)),
                    highpass=bool(options.get("highpass", True)),
                    remove_silence=bool(options.get("remove_silence", False)),
                    metadata=metadata,
                    progress=_progress,
                )
                applied = [
                    name
                    for name, key in (
                        ("paso alto", "highpass"),
                        ("reduccion de ruido", "denoise"),
                        ("normalizacion", "normalize"),
                        ("sin silencios", "remove_silence"),
                    )
                    if options.get(key, key != "remove_silence")
                ]
                product.detail = ", ".join(applied)
            self._registry.advance(job.id, JobStage.EDITING, ratio=(index + 1) / total)

    def _metadata_for(self, product: _Product, sources: Sequence[_Source]) -> dict[str, str]:
        base = sources[0].recording.sort_timestamp + timedelta(seconds=product.offset_seconds)
        stamp = base.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        return {"title": product.spec.title, "creation_time": stamp, "date": stamp}

    def _describe_products(
        self, job: TranscriptionJob, sources: Sequence[_Source], products: Sequence[_Product]
    ) -> None:
        """ffprobe del producto, transcripcion derivada y forma de onda (todo en temp)."""
        now = _utcnow()
        context = DerivedContext(now=now, detector=self._detector)
        reuse = bool(job.options.get("reuse_transcription", False))
        inbox = bool(job.options.get("inbox", False))
        first = sources[0]

        for product in products:
            product.info = self._audio.inspect(product.output)
            self._check_duration(product)
            base = first.recording.sort_timestamp + timedelta(seconds=product.offset_seconds)
            stem = Path(first.recording.original_filename).stem or "grabacion"
            original_filename = f"{stem} - {product.label}{product.suffix}"
            product.recording = Recording(
                id=product.product_id,
                title=product.spec.title,
                original_filename=original_filename,
                subject=None if inbox else product.spec.subject,
                lecture=first.recording.lecture if job.operation != "merge" else None,
                created_at=now,
                recorded_at=base,
                recorded_at_source=RecordedAtSource.DERIVED,
                audio=AudioInfo(
                    filename=product.output.name,
                    media_type=media_type_for(product.output.name),
                    duration_seconds=product.info.duration_seconds,
                    size_bytes=product.info.size_bytes,
                ),
                inbox=inbox,
                origin=RecordingOrigin(
                    operation=job.operation or "upload",
                    sources=[s.recording.id for s in sources],
                    ranges=[[round(s, 3), round(e, 3)] for s, e in product.ranges],
                    job_id=job.id,
                    detail=product.detail,
                ),
                professor_only=first.recording.professor_only,
            )
            waveform = self._audio.compute_waveform(product.output)
            self._audio.store_waveform(product.temp_dir / "waveform.json", waveform)

        if reuse:
            self._derive_transcriptions(job, sources, products, context)

    def _check_duration(self, product: _Product) -> None:
        """Aviso (no fallo) si el corte se desvia de lo esperado: el mp3 se estima."""
        assert product.info is not None
        expected = total_length(product.ranges)
        actual = product.info.duration_seconds
        if expected and abs(actual - expected) > 0.5:
            logger.warning(
                "El producto %s dura %.2f s y se esperaban %.2f s",
                product.product_id,
                actual,
                expected,
            )

    def _derive_transcriptions(
        self,
        job: TranscriptionJob,
        sources: Sequence[_Source],
        products: Sequence[_Product],
        context: DerivedContext,
    ) -> None:
        first = sources[0]

        def _identity(product: _Product) -> ProductIdentity:
            assert product.recording is not None
            return ProductIdentity(
                product_id=product.product_id,
                title=product.recording.title,
                original_filename=product.recording.original_filename,
                subject=product.recording.subject,
                lecture=product.recording.lecture,
                job_id=job.id,
            )

        if job.operation == "split" and first.transcription is not None:
            documents = split_transcription(
                first.transcription,
                [p.ranges[0] for p in products],
                durations=[p.info.duration_seconds for p in products if p.info],
                identities=[_identity(p) for p in products],
                context=context,
            )
            for product, document in zip(products, documents, strict=True):
                product.transcription = document
        elif job.operation == "trim" and first.transcription is not None:
            product = products[0]
            assert product.info is not None
            product.transcription = cut_out_ranges(
                first.transcription,
                [tuple(r) for r in job.options["remove"]],  # type: ignore[misc]
                duration=product.info.duration_seconds,
                identity=_identity(product),
                context=context,
            )
        elif job.operation == "merge" and all(s.transcription is not None for s in sources):
            product = products[0]
            assert product.info is not None
            product.transcription = concatenate_transcriptions(
                [(s.transcription, s.info.duration_seconds) for s in sources],  # type: ignore[misc]
                duration=product.info.duration_seconds,
                identity=_identity(product),
                context=context,
            )
        elif job.operation == "enhance" and first.transcription is not None:
            product = products[0]
            assert product.info is not None
            product.transcription = copy_for_enhanced(
                first.transcription,
                duration=product.info.duration_seconds,
                identity=_identity(product),
                context=context,
                detail=product.detail,
            )

        for product in products:
            if product.transcription is not None and product.recording is not None:
                product.transcription = product.transcription.model_copy(
                    update={"audio": product.recording.audio}
                )
                product.source_ids = [s.recording.id for s in sources]

    def _commit(self, product: _Product) -> None:
        """Mueve el producto a la biblioteca; la ficha se escribe la ultima."""
        assert product.recording is not None
        target = self._paths.for_job(product.product_id)
        self._paths.move_tree(
            product.temp_dir,
            target.audio_dir,
            source_root=self._paths.temp_root,
            destination_root=self._paths.audio_root,
        )
        if product.transcription is not None:
            self._repository.save_version(product.transcription)
            self._exports.write_exports(product.transcription, target.transcript_dir)
        self._repository.save_recording(product.recording)
        logger.info(
            "Producto %s confirmado ('%s', %s%s)",
            product.product_id,
            product.recording.title,
            format_hhmmss(product.recording.duration_seconds),
            ", con transcripcion" if product.transcription is not None else "",
        )

    def _rollback(self, products: Sequence[_Product]) -> None:
        """Deshace todo lo que este trabajo haya llegado a escribir en la biblioteca.

        Los ids de producto los genero este trabajo (uuid nuevos): ninguno puede
        ser una clase preexistente, asi que borrar por id es seguro. Cubre
        tanto los productos confirmados como el que fallo a medias (audio ya
        movido o transcripcion ya escrita, pero sin ficha).
        """
        for product in products:
            target = self._paths.for_job(product.product_id)
            removed = self._paths.remove_tree(target.audio_dir, root=self._paths.audio_root)
            removed |= self._paths.remove_tree(
                target.transcript_dir, root=self._paths.transcripts_root
            )
            if removed:
                logger.warning("Producto %s deshecho por fallo del trabajo", product.product_id)

    def _queue_transcriptions(
        self, job: TranscriptionJob, products: Sequence[_Product]
    ) -> list[str]:
        """Encola (sin ejecutar) una transcripcion por producto si se pidio."""
        if not job.options.get("transcribe_after", False):
            return []
        created: list[str] = []
        for product in products:
            recording = product.recording
            assert recording is not None
            follow_up = self._transcriptions.create_job(
                target_id=recording.id,
                filename=recording.original_filename,
                title=recording.title,
                subject=recording.subject,
                lecture=recording.lecture,
                professor_only=recording.professor_only,
                model=job.model,
                language=job.language,
            )
            created.append(follow_up.id)
        job_ids = list(created)
        self._registry.apply(job.id, lambda j: j.options.__setitem__("transcribe_job_ids", job_ids))
        return created
