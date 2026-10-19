"""Esquemas de perfiles de asignatura."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from app.models.subject import SubjectProfile
from app.schemas.trash import TrashEntryResponse

_MAX_TERM_LENGTH = 200


class SubjectResponse(BaseModel):
    """Asignatura tal y como la consume el frontend."""

    id: str
    name: str
    description: str | None = None
    languages: list[str]
    vocabulary_size: int
    #: Terminos completos: la interfaz los edita en un area de texto.
    vocabulary: list[str] = Field(default_factory=list)
    transcription_count: int = Field(
        default=0, description="Clases de la biblioteca asignadas a esta asignatura."
    )

    @classmethod
    def from_profile(
        cls, profile: SubjectProfile, *, transcription_count: int = 0
    ) -> SubjectResponse:
        return cls(
            id=profile.id,
            name=profile.name,
            description=profile.description,
            languages=profile.languages,
            vocabulary_size=len(profile.vocabulary),
            vocabulary=list(profile.vocabulary),
            transcription_count=transcription_count,
        )


class SubjectListResponse(BaseModel):
    """Respuesta de `GET /api/v1/subjects`."""

    subjects: list[SubjectResponse]


# -- Escritura ---------------------------------------------------------------


def _clean_name(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("El nombre de la asignatura no puede estar vacio.")
    return cleaned


def _clean_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    return value.strip() or None


def _clean_terms(value: list[str]) -> list[str]:
    return [term.strip()[:_MAX_TERM_LENGTH] for term in value if term and term.strip()]


def _clean_languages(value: list[str] | None) -> list[str] | None:
    if value is None:
        return None
    return [lang.strip().lower() for lang in value if lang and lang.strip()] or None


class SubjectCreateRequest(BaseModel):
    """Cuerpo de `POST /api/v1/subjects`. El identificador lo genera el servidor."""

    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    vocabulary: list[str] = Field(default_factory=list, max_length=5000)
    languages: list[str] | None = Field(default=None, max_length=10)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        return _clean_name(value)

    @field_validator("description")
    @classmethod
    def _validate_description(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    @field_validator("vocabulary")
    @classmethod
    def _validate_vocabulary(cls, value: list[str]) -> list[str]:
        return _clean_terms(value)

    @field_validator("languages")
    @classmethod
    def _validate_languages(cls, value: list[str] | None) -> list[str] | None:
        return _clean_languages(value)


class SubjectUpdateRequest(BaseModel):
    """Cuerpo de `PATCH /api/v1/subjects/{id}`: solo se aplica lo que se envia.

    `description: null` borra la descripcion; omitirla la deja como esta.
    """

    name: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    vocabulary: list[str] | None = Field(default=None, max_length=5000)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("El nombre de la asignatura no puede ser nulo.")
        return _clean_name(value)

    @field_validator("description")
    @classmethod
    def _validate_description(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    @field_validator("vocabulary")
    @classmethod
    def _validate_vocabulary(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else _clean_terms(value)


class SubjectDeleteResponse(BaseModel):
    """Lo que se ha movido a la papelera al borrar una asignatura: ella y sus clases."""

    trashed: list[TrashEntryResponse]
