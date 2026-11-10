"""Router raiz de la API versionada."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import (
    chat,
    documents,
    health,
    jobs,
    operations,
    subjects,
    transcriptions,
    trash,
)


def build_api_router(prefix: str) -> APIRouter:
    """Agrupa todas las rutas bajo el prefijo de version (p. ej. `/api/v1`)."""
    router = APIRouter(prefix=prefix)
    router.include_router(health.router)
    router.include_router(subjects.router)
    router.include_router(transcriptions.router)
    router.include_router(jobs.router)
    router.include_router(operations.router)
    router.include_router(trash.router)
    router.include_router(documents.router)
    router.include_router(chat.router)
    return router
