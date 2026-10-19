"""Identificadores y nombres de asignatura.

El id de una asignatura es el nombre de su carpeta en `subjects/`. Lo genera el
servidor a partir del nombre legible (nunca lo elige el cliente) y se valida con
un formato estricto antes de convertirse en ruta, con la misma filosofia que
`validate_job_id`: ningun identificador de fuera llega al disco sin pasar por
aqui.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

from app.core.exceptions import SubjectNotFoundError

#: Mismo formato que los identificadores de trabajo: sin separadores, sin `..`,
#: sin espacios. Se admiten mayusculas por si el usuario creo carpetas a mano.
SUBJECT_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

_MAX_SLUG_LENGTH = 48
_FALLBACK_SLUG = "asignatura"
#: Nombres que Windows reserva como dispositivos: `subjects/con/` no se puede crear.
_WINDOWS_RESERVED = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)
_COMMENT_PREFIX = "#"


def validate_subject_id(subject_id: str) -> str:
    """Valida un identificador antes de usarlo como nombre de carpeta.

    Un identificador malformado se trata como "no existe": el cliente nunca
    envia ids que no haya recibido antes del servidor.
    """
    if not isinstance(subject_id, str) or not SUBJECT_ID_PATTERN.match(subject_id):
        raise SubjectNotFoundError(f"Identificador de asignatura invalido: '{subject_id}'.")
    return subject_id


def slugify_subject_name(name: str) -> str:
    """`Sistemas de Comunicación` -> `sistemas_de_comunicacion`.

    Sin acentos, en minusculas, con `_` entre palabras, acotado en longitud y
    nunca vacio. Dos nombres que solo difieren en acentos o mayusculas dan el
    mismo id: eso es lo que evita duplicados "distintos" de la misma asignatura.
    """
    decomposed = unicodedata.normalize("NFKD", name)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    ascii_only = ascii_only.encode("ascii", "ignore").decode("ascii").casefold()
    slug = re.sub(r"[^a-z0-9]+", "_", ascii_only).strip("_")
    slug = slug[:_MAX_SLUG_LENGTH].strip("_")
    if not slug:
        slug = _FALLBACK_SLUG
    if slug in _WINDOWS_RESERVED:
        slug = f"{slug}_"
    return slug


def normalise_vocabulary(lines: Iterable[str]) -> list[str]:
    """Un termino por linea: sin vacios, sin comentarios y sin repetidos."""
    terms: list[str] = []
    seen: set[str] = set()
    for line in lines:
        term = line.strip()
        if not term or term.startswith(_COMMENT_PREFIX):
            continue
        key = term.casefold()
        if key not in seen:
            seen.add(key)
            terms.append(term)
    return terms
