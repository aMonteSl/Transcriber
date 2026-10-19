"""Endpoints de perfiles de asignatura.

Las asignaturas se crean, editan y borran desde la interfaz. Borrar una envia a
la papelera la asignatura y todas sus clases (restaurables desde Ajustes).
"""

from __future__ import annotations

from fastapi import APIRouter, status

from app.api.dependencies.services import LibraryServiceDep, SettingsDep, SubjectRepositoryDep
from app.schemas.subject import (
    SubjectCreateRequest,
    SubjectDeleteResponse,
    SubjectListResponse,
    SubjectResponse,
    SubjectUpdateRequest,
)
from app.schemas.trash import TrashEntryResponse
from app.services.subjects.repository import UNSET

router = APIRouter(prefix="/subjects", tags=["subjects"])


@router.get("", response_model=SubjectListResponse, summary="Listar asignaturas")
def list_subjects(
    subjects: SubjectRepositoryDep, library: LibraryServiceDep
) -> SubjectListResponse:
    """Devuelve los perfiles disponibles en `subjects/` con su numero de clases."""
    counts = library.count_by_subject()
    return SubjectListResponse(
        subjects=[
            SubjectResponse.from_profile(p, transcription_count=counts.get(p.id, 0))
            for p in subjects.list_profiles()
        ]
    )


@router.post(
    "",
    response_model=SubjectResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear una asignatura",
)
def create_subject(
    payload: SubjectCreateRequest, subjects: SubjectRepositoryDep
) -> SubjectResponse:
    """Crea `subjects/<id>/`. El id sale del nombre; un nombre equivalente ya usado da 409."""
    profile = subjects.create(
        name=payload.name,
        description=payload.description,
        vocabulary=payload.vocabulary,
        languages=payload.languages,
    )
    return SubjectResponse.from_profile(profile)


@router.get("/{subject_id}", response_model=SubjectResponse, summary="Detalle de asignatura")
def get_subject(
    subject_id: str, subjects: SubjectRepositoryDep, library: LibraryServiceDep
) -> SubjectResponse:
    """Devuelve un perfil concreto. 404 si no existe."""
    profile = subjects.get(subject_id)
    count = library.count_by_subject().get(profile.id, 0)
    return SubjectResponse.from_profile(profile, transcription_count=count)


@router.patch("/{subject_id}", response_model=SubjectResponse, summary="Editar una asignatura")
def update_subject(
    subject_id: str,
    payload: SubjectUpdateRequest,
    subjects: SubjectRepositoryDep,
    library: LibraryServiceDep,
) -> SubjectResponse:
    """Cambia nombre, descripcion o vocabulario. Solo se toca lo que se envia."""
    sent = payload.model_fields_set
    profile = subjects.update(
        subject_id,
        name=payload.name if "name" in sent and payload.name is not None else UNSET,
        description=payload.description if "description" in sent else UNSET,
        vocabulary=payload.vocabulary
        if "vocabulary" in sent and payload.vocabulary is not None
        else UNSET,
    )
    count = library.count_by_subject().get(profile.id, 0)
    return SubjectResponse.from_profile(profile, transcription_count=count)


@router.delete(
    "/{subject_id}",
    response_model=SubjectDeleteResponse,
    summary="Enviar una asignatura y sus clases a la papelera",
)
def delete_subject(
    subject_id: str, library: LibraryServiceDep, settings: SettingsDep
) -> SubjectDeleteResponse:
    """Nada se destruye: todo va a la papelera como un lote restaurable."""
    entries = library.delete_subject(subject_id)
    return SubjectDeleteResponse(
        trashed=[
            TrashEntryResponse.from_domain(e, retention_days=settings.trash_retention_days)
            for e in entries
        ]
    )
