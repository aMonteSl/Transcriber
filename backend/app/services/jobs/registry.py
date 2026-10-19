"""Registro de trabajos de transcripcion.

Implementacion en memoria (sin base de datos, tal y como pide la V1). El
contrato `JobRegistry` permite sustituirla luego por SQLite/Postgres sin tocar
la API.

Las mutaciones se hacen con `apply()`, que lee, modifica y guarda dentro del
mismo lock. El progreso llega desde el hilo que ejecuta la transcripcion
mientras la API lee el trabajo desde otro: sin esa atomicidad, dos
actualizaciones simultaneas podrian perderse o hacer retroceder el porcentaje.
"""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from collections.abc import Callable

from app.core.exceptions import JobNotFoundError
from app.models.job import JobStage, TranscriptionJob

#: Mutacion aplicada sobre el trabajo, ya bajo el lock del registro.
JobMutator = Callable[[TranscriptionJob], None]


class JobRegistry(ABC):
    """Almacen de trabajos de transcripcion."""

    @abstractmethod
    def add(self, job: TranscriptionJob) -> TranscriptionJob: ...

    @abstractmethod
    def get(self, job_id: str) -> TranscriptionJob: ...

    @abstractmethod
    def list(self) -> list[TranscriptionJob]: ...

    @abstractmethod
    def update(self, job: TranscriptionJob) -> TranscriptionJob: ...

    @abstractmethod
    def apply(self, job_id: str, mutator: JobMutator) -> TranscriptionJob:
        """Aplica una mutacion sobre el trabajo de forma atomica."""

    @abstractmethod
    def remove(self, job_id: str) -> None:
        """Olvida un trabajo (p. ej. su clase se ha enviado a la papelera). Idempotente."""

    # -- Azucar sobre `apply` -----------------------------------------------

    def advance(
        self,
        job_id: str,
        stage: JobStage,
        *,
        ratio: float = 0.0,
        processed_seconds: float | None = None,
        duration_seconds: float | None = None,
    ) -> TranscriptionJob:
        """Mueve el trabajo a una etapa y actualiza su progreso."""
        return self.apply(
            job_id,
            lambda job: job.advance(
                stage,
                ratio=ratio,
                processed_seconds=processed_seconds,
                duration_seconds=duration_seconds,
            ),
        )


class InMemoryJobRegistry(JobRegistry):
    """Registro en memoria, seguro entre hilos.

    Los trabajos se pierden al reiniciar el proceso. Es deliberado en esta V1:
    la limpieza de arranque borra sus archivos y no se reanuda nada a medias.
    """

    def __init__(self) -> None:
        self._jobs: dict[str, TranscriptionJob] = {}
        self._lock = threading.Lock()

    def add(self, job: TranscriptionJob) -> TranscriptionJob:
        with self._lock:
            self._jobs[job.id] = job
        return job

    def get(self, job_id: str) -> TranscriptionJob:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise JobNotFoundError(f"No existe el trabajo '{job_id}'.")
        return job

    def list(self) -> list[TranscriptionJob]:
        with self._lock:
            jobs = list(self._jobs.values())
        return sorted(jobs, key=lambda job: job.created_at, reverse=True)

    def update(self, job: TranscriptionJob) -> TranscriptionJob:
        with self._lock:
            self._jobs[job.id] = job
        return job

    def apply(self, job_id: str, mutator: JobMutator) -> TranscriptionJob:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise JobNotFoundError(f"No existe el trabajo '{job_id}'.")
            # El propio modelo ignora las mutaciones sobre trabajos terminales,
            # de modo que un callback tardio no puede resucitar un job fallido.
            mutator(job)
            return job

    def remove(self, job_id: str) -> None:
        with self._lock:
            self._jobs.pop(job_id, None)
