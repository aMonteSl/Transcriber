"""Escritura de las grabaciones subidas, organizadas por trabajo.

Cada trabajo tiene su propia carpeta, de modo que limpiar uno concreto es
borrar un directorio y no adivinar que archivo era suyo:

    data/audio/<job_id>/original.m4a

El nombre original del archivo no se usa nunca como identificador (dos clases
pueden llamarse `clase.mp3`); se guarda solo como metadato del trabajo.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

from app.core.config import Settings
from app.core.logging import get_logger
from app.services.storage.paths import JobPaths, StoragePaths

logger = get_logger(__name__)

_CHUNK_SIZE = 1024 * 1024  # 1 MiB


class AudioStorage:
    """Guarda y localiza el audio de cada trabajo."""

    def __init__(self, settings: Settings, *, paths: StoragePaths | None = None) -> None:
        self._paths = paths or StoragePaths(settings)

    def paths_for(self, job_id: str) -> JobPaths:
        return self._paths.for_job(job_id)

    def save_upload(self, job_id: str, stream: BinaryIO, extension: str) -> tuple[Path, int]:
        """Guarda por streaming la grabacion de un trabajo (clases de 1-2 GB).

        Devuelve la ruta destino y los bytes escritos.
        """
        paths = self._paths.create_audio_dir(job_id)
        destination = paths.original_audio(extension)

        written = 0
        with destination.open("wb") as target:
            for chunk in _iter_chunks(stream):
                target.write(chunk)
                written += len(chunk)

        logger.info("Grabacion del job %s guardada (%d bytes)", job_id, written)
        return destination, written

    def normalized_audio_path(self, job_id: str) -> Path:
        """Ruta del WAV normalizado dentro del directorio temporal del trabajo."""
        paths = self._paths.create_temp_dir(job_id)
        return paths.normalized_audio

    def original_audio_path(self, job_id: str) -> Path | None:
        return self._paths.for_job(job_id).find_original_audio()

    def remove(self, path: Path | None) -> None:
        """Borra un archivo temporal del trabajo, dentro de `data/temp`."""
        if path is None:
            return
        self._paths.remove_file(path, root=self._paths.temp_root)


def _iter_chunks(stream: BinaryIO) -> Iterator[bytes]:
    while chunk := stream.read(_CHUNK_SIZE):
        yield chunk
