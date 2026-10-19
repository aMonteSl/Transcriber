"""Endpoints de la papelera: listar, restaurar, purgar y vaciar."""

from __future__ import annotations

from fastapi import APIRouter, Response, status

from app.api.dependencies.services import SettingsDep, TrashServiceDep
from app.schemas.trash import TrashEntryResponse, TrashListResponse

router = APIRouter(prefix="/trash", tags=["trash"])


@router.get("", response_model=TrashListResponse, summary="Contenido de la papelera")
def list_trash(trash: TrashServiceDep, settings: SettingsDep) -> TrashListResponse:
    """Entradas de la mas reciente a la mas antigua, con su fecha de caducidad."""
    retention = settings.trash_retention_days
    return TrashListResponse(
        entries=[TrashEntryResponse.from_domain(e, retention_days=retention) for e in trash.list()],
        retention_days=retention,
    )


@router.post(
    "/{entry_id}/restore",
    response_model=TrashEntryResponse,
    summary="Restaurar una entrada de la papelera",
)
def restore_entry(
    entry_id: str, trash: TrashServiceDep, settings: SettingsDep
) -> TrashEntryResponse:
    """Devuelve la clase o la asignatura a su sitio. 409 si algo ocupa ya su identificador."""
    entry = trash.restore(entry_id)
    return TrashEntryResponse.from_domain(entry, retention_days=settings.trash_retention_days)


@router.delete(
    "/{entry_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Eliminar definitivamente una entrada",
)
def purge_entry(entry_id: str, trash: TrashServiceDep) -> Response:
    trash.purge(entry_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Vaciar la papelera",
)
def empty_trash(trash: TrashServiceDep) -> Response:
    trash.empty()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
