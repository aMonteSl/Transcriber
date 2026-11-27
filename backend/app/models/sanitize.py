"""Modelos del limpiador de marcas invisibles.

Esta funcionalidad es independiente del resto de la aplicacion: no hay clases,
ni asignaturas, ni trabajos. Un documento entra, se limpia en memoria y sale.
Nada se guarda en disco y nada se envia a ningun servicio externo.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from pydantic import BaseModel, Field


class MarkKind(StrEnum):
    """Familia de marca detectada. El frontend traduce estos codigos."""

    ZERO_WIDTH = "zero_width"
    VARIATION_SELECTOR = "variation_selector"
    TAG = "tag"
    BIDI_CONTROL = "bidi_control"
    SOFT_HYPHEN = "soft_hyphen"
    PRIVATE_USE = "private_use"
    NONCHARACTER = "noncharacter"
    CONTROL = "control"
    EXOTIC_SPACE = "exotic_space"
    LINE_SEPARATOR = "line_separator"
    TYPOGRAPHY = "typography"
    HOMOGLYPH = "homoglyph"
    STYLED_ASCII = "styled_ascii"
    # Marcas que no son caracteres (se detectan por formato, no en el texto).
    METADATA = "metadata"
    HIDDEN_TEXT = "hidden_text"
    WHITE_TEXT = "white_text"
    PROVENANCE = "provenance"
    APPENDED_DATA = "appended_data"
    ANNOTATION = "annotation"
    EMBEDDED_SCRIPT = "embedded_script"


class SanitizeOptions(BaseModel):
    """Que se limpia. Los valores por defecto son los seguros.

    Lo que esta activado por defecto no cambia ni una letra de lo que se lee:
    quita lo invisible y los metadatos. Lo que esta desactivado SI cambia el
    texto visible, asi que se pide expresamente.
    """

    remove_invisible: bool = Field(
        default=True,
        description="Borrar ancho cero, selectores de variacion, etiquetas y controles bidi.",
    )
    normalize_spaces: bool = Field(
        default=True,
        description="Convertir espacios no separables y finos en el espacio normal.",
    )
    normalize_punctuation: bool = Field(
        default=False,
        description="Cambiar comillas tipograficas, guiones largos y puntos suspensivos por ASCII.",
    )
    normalize_homoglyphs: bool = Field(
        default=False,
        description="Devolver a su letra latina los homoglifos cirilicos o griegos.",
    )
    strip_metadata: bool = Field(
        default=True,
        description="Vaciar autor, productor, titulo y propiedades personalizadas del archivo.",
    )
    remove_hidden_content: bool = Field(
        default=True,
        description="Quitar texto oculto, capas invisibles, anotaciones y scripts incrustados.",
    )
    remove_white_text: bool = Field(
        default=False,
        description=(
            "Quitar tambien el texto escrito en blanco. Apagado por defecto porque sobre "
            "un fondo oscuro ese texto se lee perfectamente y no es ninguna marca."
        ),
    )

    @property
    def changes_visible_text(self) -> bool:
        """Si alguna opcion activa altera lo que el lector ve."""
        return self.normalize_punctuation or self.normalize_homoglyphs or self.remove_white_text


class Finding(BaseModel):
    """Una familia de marca encontrada y cuantas veces."""

    kind: MarkKind = Field(description="Codigo estable de la familia de marca.")
    count: int = Field(ge=0, description="Cuantas se han encontrado.")
    samples: list[str] = Field(
        default_factory=list,
        description="Ejemplos concretos: codepoints (`U+200B`) o nombres de campo.",
    )
    removed: bool = Field(
        default=True,
        description="False si solo se ha detectado (la opcion correspondiente estaba apagada).",
    )


class SanitizeReport(BaseModel):
    """Que se ha encontrado en un documento y que se ha hecho con ello."""

    filename: str
    extension: str
    size_bytes: int = Field(ge=0)
    ruleset: str = Field(
        default="v1",
        description="Version de la tabla de reglas aplicada; hace reproducible la limpieza.",
    )
    cleaned_size_bytes: int | None = Field(
        default=None, description="Tamano del documento limpio; null si solo se ha analizado."
    )
    findings: list[Finding] = Field(default_factory=list)
    notes: list[str] = Field(
        default_factory=list,
        description="Avisos sobre los limites de la limpieza en este formato.",
    )

    @property
    def total(self) -> int:
        """Numero total de marcas encontradas."""
        return sum(finding.count for finding in self.findings)

    @property
    def removed(self) -> int:
        """Numero de marcas efectivamente eliminadas."""
        return sum(finding.count for finding in self.findings if finding.removed)

    @property
    def clean(self) -> bool:
        """True si no se ha encontrado ninguna marca."""
        return self.total == 0


@dataclass(slots=True)
class CleanedDocument:
    """Documento limpio en memoria, listo para devolverlo y olvidarlo."""

    content: bytes
    filename: str
    media_type: str
    report: SanitizeReport


@dataclass(slots=True)
class CleanResult:
    """Resultado interno de un limpiador concreto (texto, OOXML, PDF...)."""

    content: bytes
    findings: list[Finding] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
