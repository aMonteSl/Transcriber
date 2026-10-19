"""Endpoints de los trabajos en segundo plano (transcribir, operar con audio).

El registro vive en memoria: tras reiniciar el backend no hay trabajos. El
resultado de un trabajo (la clase transcrita, los productos de una operacion)
esta siempre en la biblioteca; aqui solo se consulta el progreso.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.dependencies.services import JobRegistryDep
from app.schemas.job import JobListResponse, JobResponse
from app.services.storage.paths import validate_job_id

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("", response_model=JobListResponse, summary="Trabajos de este proceso")
def list_jobs(registry: JobRegistryDep) -> JobListResponse:
    """Todos los trabajos conocidos, del mas reciente al mas antiguo."""
    return JobListResponse(jobs=[JobResponse.from_domain(job) for job in registry.list()])


@router.get("/{job_id}", response_model=JobResponse, summary="Estado de un trabajo")
def get_job(job_id: str, registry: JobRegistryDep) -> JobResponse:
    """Progreso, etapa, error y (si es una transcripcion terminada) su resultado."""
    validate_job_id(job_id)
    return JobResponse.from_domain(registry.get(job_id))
