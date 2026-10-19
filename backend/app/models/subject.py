"""Modelo de perfil de asignatura.

Un perfil vive en `subjects/<id>/` y agrupa el vocabulario tecnico y los
ajustes de transcripcion propios de una asignatura.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class SubjectProfile(BaseModel):
    """Perfil de asignatura cargado desde `subjects/<id>/config.yaml`."""

    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    description: str | None = None
    # Idiomas esperados en las grabaciones (p. ej. ["es", "en"]).
    languages: list[str] = Field(default_factory=lambda: ["es", "en"])
    vocabulary: list[str] = Field(default_factory=list)
    # Sobrescribe el modelo global de Whisper si la asignatura lo requiere.
    whisper_model: str | None = None
    path: Path | None = None

    @property
    def initial_prompt(self) -> str | None:
        """Prompt inicial para sesgar a Whisper hacia la terminologia tecnica.

        Whisper usa el `initial_prompt` como contexto previo, no como orden.
        Sirve para que respete la grafia inglesa de terminos tecnicos dentro de
        una clase en espanol.
        """
        if not self.vocabulary:
            return None
        terms = ", ".join(self.vocabulary)
        return f"Terminologia tecnica de la asignatura {self.name}: {terms}."
