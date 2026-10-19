"""Servicio de audio: unico punto de entrada al tratamiento de audio.

La capa de API nunca ejecuta FFmpeg ni escribe temporales directamente; siempre
delega en este servicio. Todo el trabajo se organiza por `job_id`.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from pydantic import ValidationError

from app.core.config import Settings
from app.core.exceptions import (
    AudioProcessingError,
    AudioStreamBusyError,
    StorageError,
    TranscriptionNotFoundError,
)
from app.core.logging import get_logger
from app.models.media import MediaInfo, PreparedAudio, Waveform
from app.services.audio.ffmpeg import STREAM_FORMATS, FFmpegProgress, FFmpegRunner
from app.services.audio.storage import AudioStorage
from app.services.audio.streaming import FFmpegStream
from app.services.audio.validation import MediaValidator
from app.services.storage.atomic import write_text_atomic
from app.services.storage.paths import StoragePaths

logger = get_logger(__name__)


class AudioService:
    """Valida, almacena, inspecciona y normaliza audio para la transcripcion."""

    def __init__(
        self,
        settings: Settings,
        *,
        ffmpeg: FFmpegRunner | None = None,
        storage: AudioStorage | None = None,
        validator: MediaValidator | None = None,
        paths: StoragePaths | None = None,
    ) -> None:
        self._settings = settings
        self._paths = paths or StoragePaths(settings)
        self._ffmpeg = ffmpeg or FFmpegRunner(settings)
        self._storage = storage or AudioStorage(settings, paths=self._paths)
        self._validator = validator or MediaValidator(settings)
        self._stream_slots = threading.BoundedSemaphore(settings.audio_stream_max_concurrent)

    # -- Comprobaciones de entorno -----------------------------------------

    def check_dependencies(self) -> None:
        """Verifica que FFmpeg este disponible. Lanza excepcion si no lo esta."""
        self._ffmpeg.ensure_available()

    @property
    def ffmpeg_available(self) -> bool:
        return self._ffmpeg.is_available()

    @property
    def ffmpeg_version(self) -> str | None:
        return self._ffmpeg.version()

    @property
    def allowed_extensions(self) -> tuple[str, ...]:
        return self._validator.allowed_extensions

    # -- Entrada de archivos ------------------------------------------------

    def validate_filename(self, filename: str | None) -> str:
        """Valida la extension del archivo subido y la devuelve normalizada."""
        return self._validator.validate_filename(filename)

    def store_upload(self, job_id: str, stream: BinaryIO, filename: str) -> Path:
        """Valida y persiste la grabacion en `data/audio/<job_id>/`.

        Si el archivo resulta ser demasiado grande (solo se sabe del todo tras
        escribirlo) se propaga el error sin borrar nada: de la limpieza se
        encarga `CleanupService` a traves de `TranscriptionWorkflow.abort_job`,
        que es el unico dueno del ciclo de vida de los archivos del trabajo.
        """
        extension = self._validator.validate_filename(filename)
        path, size = self._storage.save_upload(job_id, stream, extension)
        self._validator.validate_size(size)
        return path

    def original_audio_path(self, job_id: str) -> Path | None:
        return self._storage.original_audio_path(job_id)

    # -- Inspeccion y normalizacion ----------------------------------------

    def inspect(self, path: Path) -> MediaInfo:
        """Informacion tecnica del archivo (duracion, codec, canales...)."""
        info = self._ffmpeg.probe(path)
        if not info.has_audio_stream:
            raise AudioProcessingError(
                "El archivo no contiene ninguna pista de audio.",
                detail=f"Archivo: {path.name}",
            )
        return info

    def prepare_for_transcription(self, job_id: str, path: Path) -> PreparedAudio:
        """Convierte la grabacion a WAV mono 16 kHz dentro del temp del trabajo."""
        info = self.inspect(path)
        target = self._storage.normalized_audio_path(job_id)
        self._ffmpeg.convert_to_wav(
            path,
            target,
            sample_rate=self._settings.target_sample_rate,
            channels=self._settings.target_channels,
        )
        return PreparedAudio(
            path=target,
            source_info=info,
            sample_rate=self._settings.target_sample_rate,
            channels=self._settings.target_channels,
            is_temporary=True,
        )

    @contextmanager
    def prepared_audio(self, job_id: str, path: Path) -> Iterator[PreparedAudio]:
        """Contexto que normaliza el audio y borra el temporal al salir."""
        prepared = self.prepare_for_transcription(job_id, path)
        try:
            yield prepared
        finally:
            self.cleanup(prepared)

    # -- Limpieza -----------------------------------------------------------

    def cleanup(self, prepared: PreparedAudio | None) -> None:
        """Elimina el WAV temporal generado para la transcripcion."""
        if prepared is not None and prepared.is_temporary:
            self._storage.remove(prepared.path)

    # -- Operaciones (productos nuevos; la fuente no se toca) ----------------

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
        progress: FFmpegProgress | None = None,
    ) -> Path:
        return self._ffmpeg.cut(
            source,
            destination,
            start=start,
            end=end,
            info=info,
            copy=copy,
            metadata=metadata,
            progress=progress,
        )

    def concat(
        self,
        sources: Sequence[Path],
        destination: Path,
        *,
        infos: Sequence[MediaInfo],
        list_file: Path,
        copy: bool = True,
        metadata: dict[str, str] | None = None,
        progress: FFmpegProgress | None = None,
    ) -> Path:
        return self._ffmpeg.concat(
            sources,
            destination,
            infos=infos,
            list_file=list_file,
            copy=copy,
            metadata=metadata,
            progress=progress,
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
        progress: FFmpegProgress | None = None,
    ) -> Path:
        return self._ffmpeg.keep_ranges(
            source,
            destination,
            ranges,
            info=info,
            copy=copy,
            workdir=workdir,
            metadata=metadata,
            progress=progress,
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
        progress: FFmpegProgress | None = None,
    ) -> Path:
        return self._ffmpeg.enhance(
            source,
            destination,
            info=info,
            normalize=normalize,
            denoise=denoise,
            highpass=highpass,
            remove_silence=remove_silence,
            metadata=metadata,
            progress=progress,
        )

    # -- Forma de onda ------------------------------------------------------

    def waveform(self, recording_id: str) -> Waveform:
        """Forma de onda de una clase, cacheada en `data/audio/<id>/waveform.json`."""
        job = self._paths.for_job(recording_id)
        cached = self._read_waveform(job.waveform_file)
        if cached is not None:
            return cached
        source = self._paths.resolve_audio_file(recording_id)
        if source is None:
            raise TranscriptionNotFoundError(
                f"La clase '{recording_id}' no conserva su grabacion.",
                detail="Puede haberse descartado por la politica KEEP_ORIGINAL_AUDIO.",
            )
        waveform = self.compute_waveform(source)
        self.store_waveform(job.waveform_file, waveform)
        return waveform

    def compute_waveform(self, path: Path, *, buckets: int | None = None) -> Waveform:
        """Calcula la forma de onda de un archivo (sin cache)."""
        return self._ffmpeg.waveform(path, buckets=buckets or self._settings.waveform_buckets)

    def store_waveform(self, target: Path, waveform: Waveform) -> None:
        """Guarda la cache; un fallo aqui no es un fallo de la operacion."""
        try:
            write_text_atomic(target, waveform.model_dump_json())
        except StorageError:
            logger.warning("No se pudo guardar la forma de onda en %s", target, exc_info=True)

    def _read_waveform(self, path: Path) -> Waveform | None:
        if not path.is_file():
            return None
        try:
            waveform = Waveform.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, ValidationError):
            logger.warning("Forma de onda ilegible en %s; se recalcula", path)
            return None
        if waveform.buckets != min(self._settings.waveform_buckets, waveform.buckets) or not (
            waveform.peaks
        ):
            return None
        return waveform

    # -- Descarga convertida --------------------------------------------------

    def open_download(
        self, path: Path, fmt: str, *, bitrate: str | None = None
    ) -> tuple[FFmpegStream, str, str]:
        """Arranca la conversion en streaming. Devuelve `(stream, media_type, sufijo)`.

        Un numero acotado de descargas simultaneas (`AUDIO_STREAM_MAX_CONCURRENT`);
        el hueco se libera al cerrar el stream (fin o desconexion).
        """
        if fmt not in STREAM_FORMATS:
            raise AudioProcessingError(
                f"Formato de descarga no admitido: '{fmt}'.",
                detail=f"Formatos: {', '.join(STREAM_FORMATS)}.",
            )
        if not self._stream_slots.acquire(blocking=False):
            raise AudioStreamBusyError(
                "Hay demasiadas descargas en curso; intentalo en unos segundos.",
                detail=f"Maximo: {self._settings.audio_stream_max_concurrent} a la vez.",
            )
        stream: FFmpegStream | None = None
        try:
            process = self._ffmpeg.transcode_stream(
                path, fmt, bitrate=bitrate or self._settings.download_default_bitrate
            )
            stream = FFmpegStream(process, on_close=self._stream_slots.release)
            stream.start()
        except BaseException:
            if stream is None:
                self._stream_slots.release()
            else:
                stream.close()  # libera el hueco (idempotente)
            raise
        suffix, media_type = STREAM_FORMATS[fmt]
        return stream, media_type, suffix
