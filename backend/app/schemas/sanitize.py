"""Esquemas del limpiador de marcas invisibles."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.models.sanitize import Finding, SanitizeReport


class FindingResponse(BaseModel):
    """Una familia de marca encontrada en el documento."""

    kind: str = Field(description="Codigo estable de la familia, p. ej. zero_width.")
    count: int = Field(description="Cuantas se han encontrado.")
    samples: list[str] = Field(description="Ejemplos: codepoints o nombres de campo.")
    removed: bool = Field(description="False si solo se ha detectado, sin eliminarla.")

    @classmethod
    def from_domain(cls, finding: Finding) -> FindingResponse:
        return cls(
            kind=finding.kind.value,
            count=finding.count,
            samples=list(finding.samples),
            removed=finding.removed,
        )


class SanitizeReportResponse(BaseModel):
    """Que se ha encontrado en el documento y que se ha hecho con ello."""

    filename: str = Field(description="Nombre propuesto para el documento limpio.")
    extension: str
    size_bytes: int
    cleaned_size_bytes: int | None = Field(
        default=None, description="Tamano del limpio; null si solo se ha analizado."
    )
    ruleset: str = Field(description="Version de la tabla de reglas aplicada.")
    total: int = Field(description="Marcas encontradas en total.")
    removed: int = Field(description="Marcas efectivamente eliminadas.")
    clean: bool = Field(description="True si el documento no tenia ninguna marca.")
    findings: list[FindingResponse]
    notes: list[str] = Field(description="Avisos sobre los limites de este formato.")

    @classmethod
    def from_domain(
        cls, report: SanitizeReport, *, include_size: bool = True
    ) -> SanitizeReportResponse:
        return cls(
            filename=report.filename,
            extension=report.extension,
            size_bytes=report.size_bytes,
            cleaned_size_bytes=report.cleaned_size_bytes if include_size else None,
            ruleset=report.ruleset,
            total=report.total,
            removed=report.removed,
            clean=report.clean,
            findings=[FindingResponse.from_domain(finding) for finding in report.findings],
            notes=list(report.notes),
        )


class SanitizeCapabilitiesResponse(BaseModel):
    """Limites y formatos del limpiador, para que la interfaz no los repita."""

    extensions: list[str] = Field(description="Extensiones admitidas, con punto.")
    max_size_mb: int = Field(description="Tamano maximo del documento en MB.")
    ruleset: str = Field(description="Version de la tabla de reglas.")
    rewrites_text: list[str] = Field(
        description="Formatos en los que si se limpia el texto, no solo los metadatos."
    )
