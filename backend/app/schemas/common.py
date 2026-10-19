"""Esquemas compartidos por varias respuestas de la API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    """Cuerpo estandar de error de la API.

    `error` es el codigo estable de la excepcion de dominio (contrato con el
    frontend); `detail` es informacion tecnica adicional, nunca un stack trace.
    """

    error: str = Field(description="Codigo estable del error, p. ej. FILE_TOO_LARGE.")
    message: str = Field(description="Mensaje legible para el usuario.")
    detail: str | None = Field(default=None, description="Informacion tecnica adicional.")
