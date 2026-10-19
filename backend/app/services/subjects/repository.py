"""Perfiles de asignatura en el directorio `subjects/`: lectura y escritura.

Cada asignatura es una carpeta con:

    subjects/<id>/config.yaml     metadatos y ajustes
    subjects/<id>/vocabulary.txt  un termino tecnico por linea

No hay base de datos: el sistema de archivos es la fuente de verdad. El
identificador es el nombre de la carpeta y lo genera el servidor a partir del
nombre legible (`ids.slugify_subject_name`); el cliente nunca elige rutas.
Borrar una asignatura no ocurre aqui: la mueve a la papelera `TrashService`,
orquestado por `LibraryService`.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

import yaml

from app.core.config import Settings
from app.core.exceptions import (
    SubjectAlreadyExistsError,
    SubjectNotFoundError,
    SubjectProfileError,
)
from app.core.logging import get_logger
from app.models.subject import SubjectProfile
from app.services.storage.atomic import write_text_atomic
from app.services.storage.paths import ensure_within
from app.services.subjects.ids import (
    SUBJECT_ID_PATTERN,
    normalise_vocabulary,
    slugify_subject_name,
    validate_subject_id,
)

logger = get_logger(__name__)

_CONFIG_FILENAME = "config.yaml"
_VOCABULARY_FILENAME = "vocabulary.txt"
_DEFAULT_LANGUAGES: tuple[str, ...] = ("es", "en")
_VOCABULARY_HEADER = "# Un termino tecnico por linea. Las lineas que empiezan por # se ignoran."


class _Unset:
    """Marca "no tocar" en `update`, distinta de None (que significa borrar)."""


UNSET = _Unset()


class SubjectRepository:
    """Lee y escribe los perfiles de asignatura del disco."""

    def __init__(self, settings: Settings) -> None:
        self._root = settings.subjects_dir

    @property
    def root(self) -> Path:
        return self._root

    # -- Lectura ------------------------------------------------------------

    def list_ids(self) -> list[str]:
        """Identificadores de asignatura disponibles, ordenados.

        Solo carpetas con un identificador valido: una carpeta con espacios o
        con punto inicial no es una asignatura (y jamas se convierte en ruta).
        """
        if not self._root.exists():
            return []
        return sorted(
            entry.name
            for entry in self._root.iterdir()
            if entry.is_dir() and SUBJECT_ID_PATTERN.match(entry.name)
        )

    def list_profiles(self) -> list[SubjectProfile]:
        """Todos los perfiles legibles; los defectuosos se registran y omiten."""
        profiles: list[SubjectProfile] = []
        for subject_id in self.list_ids():
            try:
                profiles.append(self.get(subject_id))
            except SubjectProfileError as exc:
                logger.warning("Perfil de asignatura invalido '%s': %s", subject_id, exc.message)
        return profiles

    def get(self, subject_id: str) -> SubjectProfile:
        """Carga un perfil concreto."""
        directory = self._resolve_directory(subject_id)
        config = self._read_config(directory / _CONFIG_FILENAME, subject_id)
        vocabulary = self._read_vocabulary(directory / _VOCABULARY_FILENAME)

        return SubjectProfile(
            id=subject_id,
            name=str(config.get("name") or subject_id.replace("_", " ").title()),
            description=config.get("description"),
            languages=[str(lang) for lang in config.get("languages", list(_DEFAULT_LANGUAGES))],
            vocabulary=vocabulary,
            whisper_model=config.get("whisper_model"),
            path=directory,
        )

    def find(self, subject_id: str | None) -> SubjectProfile | None:
        """Como `get`, pero devuelve None si `subject_id` es vacio o no existe."""
        if not subject_id:
            return None
        try:
            return self.get(subject_id)
        except (SubjectNotFoundError, SubjectProfileError) as exc:
            logger.warning("No se pudo cargar la asignatura '%s': %s", subject_id, exc.message)
            return None

    def exists(self, subject_id: str) -> bool:
        try:
            return self.directory(subject_id).is_dir()
        except SubjectNotFoundError:
            return False

    def directory(self, subject_id: str) -> Path:
        """Carpeta de una asignatura (exista o no), validada y dentro de `subjects/`."""
        return ensure_within(self._root, self._root / validate_subject_id(subject_id))

    # -- Escritura ----------------------------------------------------------

    def create(
        self,
        *,
        name: str,
        description: str | None = None,
        vocabulary: Iterable[str] = (),
        languages: Iterable[str] | None = None,
    ) -> SubjectProfile:
        """Crea `subjects/<slug>/` con su `config.yaml` y su `vocabulary.txt`.

        El identificador sale del nombre; dos nombres equivalentes (acentos,
        mayusculas) son la misma asignatura y el segundo se rechaza.
        """
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("El nombre de la asignatura no puede estar vacio.")
        subject_id = slugify_subject_name(clean_name)
        directory = self.directory(subject_id)
        if directory.exists():
            raise SubjectAlreadyExistsError(
                f"Ya existe una asignatura equivalente a '{clean_name}' (id '{subject_id}').",
                detail=subject_id,
            )

        config: dict[str, Any] = {"name": clean_name}
        if description and description.strip():
            config["description"] = description.strip()
        config["languages"] = [str(lang) for lang in (languages or _DEFAULT_LANGUAGES)]

        directory.mkdir(parents=True)
        self._write_config(directory, config)
        self._write_vocabulary(directory, normalise_vocabulary(vocabulary))
        logger.info("Asignatura creada: '%s' (%s)", clean_name, subject_id)
        return self.get(subject_id)

    def update(
        self,
        subject_id: str,
        *,
        name: str | _Unset = UNSET,
        description: str | _Unset | None = UNSET,
        vocabulary: Iterable[str] | _Unset = UNSET,
    ) -> SubjectProfile:
        """Cambia solo lo indicado; el resto de `config.yaml` se conserva tal cual."""
        directory = self._resolve_directory(subject_id)
        config = self._read_config(directory / _CONFIG_FILENAME, subject_id)

        if not isinstance(name, _Unset):
            clean_name = name.strip()
            if not clean_name:
                raise ValueError("El nombre de la asignatura no puede estar vacio.")
            config["name"] = clean_name
        if not isinstance(description, _Unset):
            if description and description.strip():
                config["description"] = description.strip()
            else:
                config.pop("description", None)
        self._write_config(directory, config)

        if not isinstance(vocabulary, _Unset):
            self._write_vocabulary(directory, normalise_vocabulary(vocabulary))

        logger.info("Asignatura actualizada: %s", subject_id)
        return self.get(subject_id)

    # -- Internos -----------------------------------------------------------

    def _resolve_directory(self, subject_id: str) -> Path:
        directory = self.directory(subject_id)
        if not directory.is_dir():
            raise SubjectNotFoundError(f"No existe la asignatura '{subject_id}'.")
        return directory

    @staticmethod
    def _read_config(path: Path, subject_id: str) -> dict[str, Any]:
        if not path.exists():
            return {}
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError) as exc:
            raise SubjectProfileError(
                f"No se pudo leer la configuracion de '{subject_id}'.", detail=str(exc)
            ) from exc
        if not isinstance(data, dict):
            raise SubjectProfileError(
                f"'{_CONFIG_FILENAME}' de '{subject_id}' debe contener un mapa YAML."
            )
        return data

    @staticmethod
    def _read_vocabulary(path: Path) -> list[str]:
        if not path.exists():
            return []
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            raise SubjectProfileError(
                f"No se pudo leer el vocabulario en {path}.", detail=str(exc)
            ) from exc
        return normalise_vocabulary(lines)

    @staticmethod
    def _write_config(directory: Path, config: dict[str, Any]) -> None:
        text = yaml.safe_dump(config, allow_unicode=True, sort_keys=False, default_flow_style=False)
        write_text_atomic(directory / _CONFIG_FILENAME, text)

    @staticmethod
    def _write_vocabulary(directory: Path, terms: list[str]) -> None:
        content = "\n".join([_VOCABULARY_HEADER, *terms]) + "\n"
        write_text_atomic(directory / _VOCABULARY_FILENAME, content)
