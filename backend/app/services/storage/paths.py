"""Resolucion de rutas por trabajo/transcripcion y guardas de seguridad.

Todo lo que se escribe o se borra en `data/` pasa por aqui. Dos reglas:

1. **Nunca se acepta una ruta que venga de fuera.** Se trabaja siempre por
   identificador, y el identificador se valida contra un formato estricto antes
   de convertirlo en ruta.
2. **Nada se borra fuera de los directorios configurados.** `ensure_within()`
   compara rutas ya resueltas antes de cualquier operacion destructiva.

Una clase (grabacion) tiene un identificador estable que lleva a su audio, su
ficha, su transcripcion activa y sus exports. Los trabajos (transcribir, operar
con el audio) tienen identificador propio y solo escriben en `data/temp/`.

    data/audio/<id>/original.m4a             grabacion tal y como se subio
    data/audio/<id>/recording.json           ficha de la clase (marcador de biblioteca)
    data/audio/<id>/waveform.json            forma de onda cacheada (regenerable)
    data/temp/<job_id>/normalized.wav        conversiones intermedias
    data/temp/<job_id>/products/<pid>/       productos de una operacion antes de confirmarse
    data/transcripts/<id>/transcription.json transcripcion activa (escritura atomica)
    data/transcripts/<id>/summary.json       ficha ligera para la biblioteca
    data/transcripts/<id>/professor.md ...   exports derivados (regenerables)
    data/transcripts/<id>/versions/<vid>/    otras versiones de la transcripcion

    data/trash/<entry_id>/{manifest.json,audio/,transcripts/,subject/}  papelera

Layout anterior (se migra sin destruir): data/transcripts/<id>.json
"""

from __future__ import annotations

import errno
import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from app.core.config import Settings
from app.core.exceptions import (
    InvalidJobIdError,
    StorageBusyError,
    StorageError,
    UnsafePathError,
)
from app.core.logging import get_logger

logger = get_logger(__name__)

#: Los identificadores son hex de uuid4, pero se acepta cualquier cadena
#: alfanumerica corta con guiones para no atarse a esa implementacion.
_JOB_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

#: Sufijos de archivos incompletos que la limpieza puede borrar sin dudar.
PARTIAL_SUFFIXES: tuple[str, ...] = (".tmp", ".part")

ORIGINAL_STEM = "original"
NORMALIZED_AUDIO_NAME = "normalized.wav"
TRANSCRIPTION_DOCUMENT = "transcription.json"
SUMMARY_DOCUMENT = "summary.json"
#: Ficha de la clase y forma de onda cacheada, en `data/audio/<id>/`.
RECORDING_DOCUMENT = "recording.json"
WAVEFORM_DOCUMENT = "waveform.json"
#: Versiones no activas de la transcripcion: `data/transcripts/<id>/versions/<vid>/`.
VERSIONS_DIR_NAME = "versions"
#: Productos de una operacion de audio mientras se generan:
#: `data/temp/<job_id>/products/<product_id>/original.<ext>`.
PRODUCTS_DIR_NAME = "products"
#: Subcarpeta de `data/temp` donde se aparcan grabaciones huerfanas un arranque.
ORPHANS_DIR_NAME = "orphans"

#: Ficha y subcarpetas de una entrada de la papelera (`data/trash/<entry_id>/`).
TRASH_MANIFEST = "manifest.json"
TRASH_AUDIO_DIR = "audio"
TRASH_TRANSCRIPTS_DIR = "transcripts"
TRASH_SUBJECT_DIR = "subject"

#: Reintentos al mover un directorio que Windows puede tener bloqueado (el
#: navegador mantiene abierta la grabacion mientras la reproduce).
_MOVE_ATTEMPTS = 8
_MOVE_RETRY_SECONDS = 0.25


def validate_job_id(job_id: str) -> str:
    """Valida un identificador antes de usarlo como nombre de carpeta.

    Rechaza rutas, separadores y `..`; es la unica puerta de entrada desde el
    exterior hacia el sistema de archivos.
    """
    if not isinstance(job_id, str) or not _JOB_ID_PATTERN.match(job_id):
        raise InvalidJobIdError(f"Identificador de trabajo invalido: '{job_id}'.")
    return job_id


def is_within(base: Path, candidate: Path) -> bool:
    """True si `candidate` esta dentro de `base` (ambas resueltas, sin symlinks)."""
    try:
        candidate.resolve().relative_to(base.resolve())
    except (ValueError, OSError):
        return False
    return True


def ensure_within(base: Path, candidate: Path) -> Path:
    """Devuelve `candidate` si esta dentro de `base`; si no, lanza."""
    if not is_within(base, candidate):
        raise UnsafePathError(
            "Operacion rechazada sobre una ruta fuera del directorio permitido.",
            detail=f"{candidate} no esta dentro de {base}.",
        )
    return candidate


def has_transcript_documents(transcript_dir: Path) -> bool:
    """Hay algun `transcription.json` en la carpeta: el activo o alguna version.

    Es la unica prueba que usa la limpieza para decidir que una carpeta de
    transcripcion es valiosa: por presencia, nunca por contenido.
    """
    if (transcript_dir / TRANSCRIPTION_DOCUMENT).is_file():
        return True
    versions = transcript_dir / VERSIONS_DIR_NAME
    if not versions.is_dir():
        return False
    return any(
        (candidate / TRANSCRIPTION_DOCUMENT).is_file()
        for candidate in versions.iterdir()
        if candidate.is_dir()
    )


@dataclass(frozen=True)
class JobPaths:
    """Rutas de un trabajo / transcripcion concretos."""

    job_id: str
    audio_dir: Path
    temp_dir: Path
    transcript_dir: Path
    #: Documento del layout anterior (`<id>.json` suelto), para migrarlo.
    legacy_transcript_file: Path

    @property
    def transcript_file(self) -> Path:
        return self.transcript_dir / TRANSCRIPTION_DOCUMENT

    @property
    def summary_file(self) -> Path:
        return self.transcript_dir / SUMMARY_DOCUMENT

    @property
    def normalized_audio(self) -> Path:
        return self.temp_dir / NORMALIZED_AUDIO_NAME

    def export_file(self, name: str) -> Path:
        return self.transcript_dir / name

    def original_audio(self, extension: str) -> Path:
        suffix = extension if extension.startswith(".") else f".{extension}"
        return self.audio_dir / f"{ORIGINAL_STEM}{suffix.lower()}"

    def find_original_audio(self) -> Path | None:
        """Localiza la grabacion original ya guardada, sea cual sea su extension."""
        if not self.audio_dir.is_dir():
            return None
        for entry in sorted(self.audio_dir.iterdir()):
            if entry.is_file() and entry.stem == ORIGINAL_STEM:
                return entry
        return None

    @property
    def has_transcript(self) -> bool:
        """Hay un documento final (nuevo o antiguo) para este identificador."""
        return self.transcript_file.is_file() or self.legacy_transcript_file.is_file()

    @property
    def recording_file(self) -> Path:
        return self.audio_dir / RECORDING_DOCUMENT

    @property
    def waveform_file(self) -> Path:
        return self.audio_dir / WAVEFORM_DOCUMENT

    @property
    def versions_dir(self) -> Path:
        return self.transcript_dir / VERSIONS_DIR_NAME

    def version_dir(self, version_id: str) -> Path:
        """Carpeta de una version no activa. Valida el identificador."""
        return self.versions_dir / validate_job_id(version_id)

    @property
    def has_recording(self) -> bool:
        """Hay ficha de clase (`recording.json`)."""
        return self.recording_file.is_file()

    @property
    def is_library_entry(self) -> bool:
        """Es una clase de la biblioteca: tiene ficha o alguna transcripcion.

        Una grabacion sin ninguna de las dos cosas es un trabajo que murio a
        medias (o un producto que no llego a confirmarse) y la limpieza de
        arranque puede ponerla en cuarentena.
        """
        return (
            self.has_recording
            or self.has_transcript
            or has_transcript_documents(self.transcript_dir)
        )


class StoragePaths:
    """Fabrica de rutas y borrados seguros dentro de los directorios de datos."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    # -- Directorios raiz ---------------------------------------------------

    @property
    def audio_root(self) -> Path:
        return self._settings.audio_dir

    @property
    def temp_root(self) -> Path:
        return self._settings.temp_dir

    @property
    def transcripts_root(self) -> Path:
        return self._settings.transcripts_dir

    @property
    def trash_root(self) -> Path:
        return self._settings.trash_dir

    @property
    def subjects_root(self) -> Path:
        return self._settings.subjects_dir

    @property
    def managed_roots(self) -> tuple[Path, ...]:
        return (self.audio_root, self.temp_root, self.transcripts_root, self.trash_root)

    # -- Rutas por trabajo --------------------------------------------------

    def for_job(self, job_id: str) -> JobPaths:
        """Rutas del trabajo indicado. Valida el identificador."""
        safe_id = validate_job_id(job_id)
        return JobPaths(
            job_id=safe_id,
            audio_dir=self.audio_root / safe_id,
            temp_dir=self.temp_root / safe_id,
            transcript_dir=self.transcripts_root / safe_id,
            legacy_transcript_file=self.transcripts_root / f"{safe_id}.json",
        )

    def create_audio_dir(self, recording_id: str) -> JobPaths:
        """Crea (si falta) la carpeta de audio de una grabacion, y solo esa."""
        paths = self.for_job(recording_id)
        paths.audio_dir.mkdir(parents=True, exist_ok=True)
        return paths

    def create_temp_dir(self, job_id: str) -> JobPaths:
        """Crea (si falta) la carpeta temporal de un trabajo, y solo esa.

        Un trabajo tiene id propio, distinto del de la clase: crear tambien
        `data/audio/<job_id>/` dejaria una carpeta vacia que la limpieza de
        arranque pondria en cuarentena en cada reinicio.
        """
        paths = self.for_job(job_id)
        paths.temp_dir.mkdir(parents=True, exist_ok=True)
        return paths

    def create_job_dirs(self, job_id: str) -> JobPaths:
        """Crea (si faltan) las carpetas de audio y temporal de un mismo id.

        Para tests y utilidades. El codigo de produccion usa
        `create_audio_dir` (grabaciones) y `create_temp_dir` (trabajos), que
        tienen identificadores distintos.
        """
        self.create_audio_dir(job_id)
        return self.create_temp_dir(job_id)

    def for_trash_entry(self, entry_id: str) -> Path:
        """Carpeta de una entrada de la papelera. Valida el identificador."""
        return self.trash_root / validate_job_id(entry_id)

    def product_dir(self, job_id: str, product_id: str) -> Path:
        """Carpeta temporal donde una operacion de audio genera un producto.

        Vive bajo `data/temp/<job_id>/`: si el trabajo muere, la limpieza de
        arranque la barre con el resto de temporales.
        """
        return self.for_job(job_id).temp_dir / PRODUCTS_DIR_NAME / validate_job_id(product_id)

    def resolve_audio_file(self, job_id: str) -> Path | None:
        """Grabacion original de un trabajo, verificada dentro de `AUDIO_DIR`.

        Es lo que usa el endpoint de audio: recibe solo un identificador y la
        ruta se resuelve aqui. Un symlink que apunte fuera se rechaza.
        """
        found = self.for_job(job_id).find_original_audio()
        if found is None:
            return None
        resolved = found.resolve()
        if not resolved.is_file() or not is_within(self.audio_root, resolved):
            logger.warning("Grabacion rechazada por salir de AUDIO_DIR: %s", found)
            return None
        return resolved

    # -- Movimiento seguro --------------------------------------------------

    def move_tree(
        self,
        source: Path,
        destination: Path,
        *,
        source_root: Path,
        destination_root: Path,
    ) -> None:
        """Mueve un directorio entre dos raices gestionadas.

        Guardas: el origen cuelga de `source_root`, el destino de
        `destination_root`, ninguno es una raiz y el destino no existe (nunca
        se fusiona ni se sobrescribe). Dentro del mismo volumen es un rename:
        instantaneo y atomico. En Windows, un archivo abierto por otro proceso
        (el reproductor del navegador) bloquea el rename: se reintenta unas
        veces y, si sigue bloqueado, se lanza `StorageBusyError` sin haber
        movido nada.
        """
        ensure_within(source_root, source)
        ensure_within(destination_root, destination)
        for path, root in ((source, source_root), (destination, destination_root)):
            if path.resolve() == root.resolve():
                raise UnsafePathError(
                    "No se puede mover un directorio raiz de datos.", detail=str(path)
                )
        if not source.is_dir():
            raise StorageError(
                f"No existe el directorio que se queria mover: {source.name}.",
                detail=str(source),
            )
        if destination.exists():
            raise StorageError(
                f"El destino ya existe y no se sobrescribe: {destination.name}.",
                detail=str(destination),
            )
        destination.parent.mkdir(parents=True, exist_ok=True)

        # `os.rename`, no `shutil.move`: este ultimo, si el rename falla, cae a
        # copiar el arbol entero (gigabytes de audio) y deja un destino a medias.
        last_error: OSError | None = None
        for attempt in range(1, _MOVE_ATTEMPTS + 1):
            try:
                os.rename(source, destination)
                return
            except PermissionError as exc:
                last_error = exc
                logger.warning(
                    "No se pudo mover %s (intento %d/%d): %s",
                    source,
                    attempt,
                    _MOVE_ATTEMPTS,
                    exc,
                )
                time.sleep(_MOVE_RETRY_SECONDS)
            except OSError as exc:
                if exc.errno == errno.EXDEV:
                    self._move_across_volumes(source, destination)
                    return
                raise StorageError(f"No se pudo mover {source.name}.", detail=str(exc)) from exc

        raise StorageBusyError(
            "Un archivo esta en uso por otro programa (por ejemplo, el reproductor). "
            "Deten la reproduccion e intentalo de nuevo.",
            detail=str(last_error),
        )

    @staticmethod
    def _move_across_volumes(source: Path, destination: Path) -> None:
        """Otro volumen (p. ej. SUBJECTS_DIR en otra unidad): copiar y borrar.

        Si el origen no se puede borrar despues de copiar, se deshace la copia:
        nunca quedan dos versiones ni un destino a medias.
        """
        try:
            shutil.copytree(source, destination)
        except OSError as exc:
            shutil.rmtree(destination, ignore_errors=True)
            raise StorageError(f"No se pudo copiar {source.name}.", detail=str(exc)) from exc
        try:
            shutil.rmtree(source)
        except OSError as exc:
            shutil.rmtree(destination, ignore_errors=True)
            raise StorageBusyError(
                "Un archivo esta en uso por otro programa (por ejemplo, el reproductor). "
                "Deten la reproduccion e intentalo de nuevo.",
                detail=str(exc),
            ) from exc

    # -- Borrado seguro -----------------------------------------------------

    def remove_file(self, path: Path, *, root: Path) -> bool:
        """Borra un archivo comprobando antes que cuelga de `root`."""
        ensure_within(root, path)
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:  # pragma: no cover - depende del SO
            logger.warning("No se pudo borrar %s: %s", path, exc)
            return False
        return True

    def remove_tree(self, path: Path, *, root: Path) -> bool:
        """Borra un directorio completo comprobando antes que cuelga de `root`.

        Se niega ademas a borrar el propio `root`: solo subdirectorios.
        """
        ensure_within(root, path)
        if path.resolve() == root.resolve():
            raise UnsafePathError(
                "No se puede borrar el directorio raiz de datos.",
                detail=str(path),
            )
        if not path.exists():
            return False
        shutil.rmtree(path, ignore_errors=True)
        return not path.exists()
