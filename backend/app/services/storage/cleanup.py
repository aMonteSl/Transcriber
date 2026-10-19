"""Limpieza de archivos de trabajos.

Dos escenarios:

- **Durante la vida del proceso** (`cleanup_job`): al terminar un trabajo se
  borran sus temporales; si fallo, tambien la grabacion subida y cualquier
  resultado a medio escribir.
- **Al arrancar** (`cleanup_orphans`): el registro de trabajos vive en memoria,
  asi que al reiniciar NO existe ningun trabajo en curso. Todo lo que quede en
  `data/temp/` es basura, y toda carpeta de `data/audio/<id>/` sin su
  transcripcion pertenece a un trabajo que nunca termino. Esa grabacion no se
  borra en el acto: se **pone en cuarentena** en `data/temp/orphans/<id>/` y
  desaparece en el siguiente arranque. Asi un reinicio con codigo a medias
  (p. ej. `--reload` durante una refactorizacion) no destruye nada de forma
  irreversible.

Regla inviolable: **una clase de la biblioteca nunca se borra aqui**. Ni su
ficha (`recording.json`), ni su grabacion, ni ninguna de sus transcripciones
(activa o en `versions/`), ni sus exports. La limpieza solo decide por la
*presencia* de esos marcadores; jamas por si consigue interpretarlos (un cambio
de esquema no puede convertirse en una perdida de datos).

Los trabajos ya no comparten identificador con la clase: un trabajo fallido
solo limpia sus temporales y los productos que el mismo estaba creando (ids
nuevos, todavia sin ficha). `discard_recording` se niega a borrar cualquier
identificador que ya sea una clase.
"""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from app.core.config import Settings
from app.core.exceptions import InvalidJobIdError
from app.core.logging import get_logger
from app.services.storage.paths import (
    ORPHANS_DIR_NAME,
    PARTIAL_SUFFIXES,
    StoragePaths,
    ensure_within,
    has_transcript_documents,
    validate_job_id,
)

logger = get_logger(__name__)

#: Archivos que nunca se borran aunque esten en un directorio gestionado.
_PROTECTED_NAMES = frozenset({".gitkeep"})


@dataclass
class CleanupReport:
    """Resumen de lo que se ha borrado."""

    temp_dirs: int = 0
    audio_dirs: int = 0
    transcript_dirs: int = 0
    partial_files: int = 0
    details: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return self.temp_dirs + self.audio_dirs + self.transcript_dirs + self.partial_files

    def describe(self) -> str:
        return (
            f"{self.temp_dirs} carpetas temporales, "
            f"{self.audio_dirs} carpetas de audio incompletas (en cuarentena), "
            f"{self.transcript_dirs} carpetas de transcripcion incompletas, "
            f"{self.partial_files} archivos parciales"
        )


class CleanupService:
    """Borra restos de trabajos, siempre dentro de los directorios de datos."""

    def __init__(self, settings: Settings, *, paths: StoragePaths | None = None) -> None:
        self._settings = settings
        self._paths = paths or StoragePaths(settings)

    # -- Limpieza de un trabajo concreto ------------------------------------

    def cleanup_job(
        self,
        job_id: str,
        *,
        failed: bool = False,
        product_ids: Sequence[str] = (),
    ) -> CleanupReport:
        """Limpia los archivos de un trabajo.

        Siempre borra sus temporales. Si `failed`, descarta ademas los
        productos que el trabajo estaba creando (`product_ids`) y cualquier
        resto bajo su propio identificador, **siempre que no sean ya una clase
        de la biblioteca** (ficha o transcripcion presentes).
        """
        report = CleanupReport()
        try:
            paths = self._paths.for_job(job_id)
        except InvalidJobIdError:
            logger.warning("Se ignora la limpieza de un job_id invalido: %r", job_id)
            return report

        if self._paths.remove_tree(paths.temp_dir, root=self._paths.temp_root):
            report.temp_dirs += 1
            report.details.append(f"temp/{job_id}")

        if not failed:
            # Trabajo completado: la grabacion y el documento son ahora parte
            # de la biblioteca. Solo si la politica lo pide se descarta el audio.
            if not self._settings.keep_original_audio and self._paths.remove_tree(
                paths.audio_dir, root=self._paths.audio_root
            ):
                report.audio_dirs += 1
                report.details.append(f"audio/{job_id}")
            self._log(job_id, report)
            return report

        # Trabajo fallido: no queda nada de lo que el mismo creo.
        for product_id in product_ids:
            self._discard(product_id, report)
        self._discard(job_id, report)
        report.partial_files += self._remove_partials_for(job_id)

        self._log(job_id, report)
        return report

    def discard_recording(self, recording_id: str) -> bool:
        """Borra `audio/`, `temp/` y `transcripts/` de un identificador que NO es una clase.

        Es lo que se usa cuando una subida se rechaza a medias o un producto de
        una operacion no llega a confirmarse. Si el identificador ya tiene
        ficha o transcripcion se niega a tocarlo (y avisa): nunca se destruye
        una clase por esta via.
        """
        report = CleanupReport()
        try:
            paths = self._paths.for_job(recording_id)
        except InvalidJobIdError:
            return False
        if self._paths.remove_tree(paths.temp_dir, root=self._paths.temp_root):
            report.temp_dirs += 1
        self._discard(recording_id, report)
        self._log(recording_id, report)
        return report.total > 0

    # -- Limpieza de arranque ------------------------------------------------

    def cleanup_orphans(self) -> CleanupReport:
        """Borra los restos de ejecuciones anteriores.

        Se llama al arrancar la aplicacion, cuando por definicion no hay ningun
        trabajo en curso.
        """
        report = CleanupReport()
        self._clean_temp_root(report)
        self._clean_orphan_audio(report)
        self._clean_transcripts_root(report)

        if report.total:
            logger.info("Limpieza de arranque: %s", report.describe())
        else:
            logger.debug("Limpieza de arranque: no habia restos.")
        return report

    # -- Internos -----------------------------------------------------------

    def _discard(self, recording_id: str, report: CleanupReport) -> None:
        """Borra audio y transcripcion de un id solo si NO es una clase de la biblioteca."""
        try:
            paths = self._paths.for_job(recording_id)
        except InvalidJobIdError:
            return
        if paths.is_library_entry:
            logger.warning(
                "No se descarta %s: es una clase de la biblioteca (ficha o transcripcion)",
                recording_id,
            )
            return
        if self._paths.remove_tree(paths.audio_dir, root=self._paths.audio_root):
            report.audio_dirs += 1
            report.details.append(f"audio/{recording_id}")
        if self._paths.remove_tree(paths.transcript_dir, root=self._paths.transcripts_root):
            report.transcript_dirs += 1
            report.details.append(f"transcripts/{recording_id}/")

    def _clean_temp_root(self, report: CleanupReport) -> None:
        """`data/temp` se vacia por completo: nada de ahi sobrevive a un reinicio."""
        root = self._paths.temp_root
        for entry in self._iter_entries(root):
            if entry.is_dir():
                if self._paths.remove_tree(entry, root=root):
                    report.temp_dirs += 1
            elif self._paths.remove_file(entry, root=root):
                report.partial_files += 1

    def _clean_orphan_audio(self, report: CleanupReport) -> None:
        """Pone en cuarentena `data/audio/<id>/` que no es una clase de la biblioteca.

        Solo se tocan carpetas cuyo nombre es un identificador valido: un
        archivo suelto que el usuario haya dejado ahi no se toca. Una carpeta
        con ficha (`recording.json`) o con transcripcion es una clase y se
        conserva aunque no tenga lo otro.
        """
        root = self._paths.audio_root
        for entry in self._iter_entries(root):
            if not entry.is_dir():
                continue
            try:
                job_id = validate_job_id(entry.name)
            except InvalidJobIdError:
                logger.debug("Se conserva %s: no parece una carpeta de trabajo", entry)
                continue

            if self._paths.for_job(job_id).is_library_entry:
                continue  # clase de la biblioteca: intocable

            if self._quarantine(entry, job_id):
                report.audio_dirs += 1
                logger.info(
                    "Grabacion huerfana del job %s puesta en cuarentena (temp/%s/)",
                    job_id,
                    ORPHANS_DIR_NAME,
                )

    def _clean_transcripts_root(self, report: CleanupReport) -> None:
        """Borra parciales y carpetas de transcripcion que nunca se completaron.

        - `*.tmp` / `*.part` sueltos o dentro de una carpeta -> se borran.
        - carpeta `<id>/` sin ningun `transcription.json` (ni activo ni en
          `versions/`) -> el trabajo murio antes de guardar: se borra entera.
        - carpeta `<id>/` con alguna transcripcion -> intocable.
        - `<id>.json` del layout antiguo -> intocable (lo migra el repositorio).
        """
        root = self._paths.transcripts_root
        for entry in self._iter_entries(root):
            if entry.is_file():
                if entry.name.endswith(PARTIAL_SUFFIXES) and self._paths.remove_file(
                    entry, root=root
                ):
                    report.partial_files += 1
                    logger.info("Eliminado resultado incompleto %s", entry.name)
                continue

            if not entry.is_dir():
                continue
            try:
                validate_job_id(entry.name)
            except InvalidJobIdError:
                continue

            if not has_transcript_documents(entry):
                if self._paths.remove_tree(entry, root=root):
                    report.transcript_dirs += 1
                    logger.info("Eliminada la transcripcion incompleta %s/", entry.name)
                continue

            for partial in entry.iterdir():
                is_partial = partial.is_file() and partial.name.endswith(PARTIAL_SUFFIXES)
                if is_partial and self._paths.remove_file(partial, root=root):
                    report.partial_files += 1

    def _quarantine(self, audio_dir: Path, job_id: str) -> bool:
        """Mueve una grabacion huerfana a `temp/orphans/<id>/` (mismo volumen: rename).

        `data/temp` se vacia en cada arranque, asi que la cuarentena dura
        exactamente un reinicio: tiempo de sobra para recuperar un archivo si
        la limpieza se equivoco.
        """
        ensure_within(self._paths.audio_root, audio_dir)
        target = self._paths.temp_root / ORPHANS_DIR_NAME / job_id
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                self._paths.remove_tree(target, root=self._paths.temp_root)
            shutil.move(str(audio_dir), str(target))
        except OSError as exc:
            logger.warning("No se pudo poner en cuarentena %s: %s", audio_dir, exc)
            return False
        return not audio_dir.exists()

    def _remove_partials_for(self, job_id: str) -> int:
        """Borra los `.tmp`/`.part` del layout antiguo asociados a un trabajo."""
        root = self._paths.transcripts_root
        removed = 0
        for suffix in PARTIAL_SUFFIXES:
            candidate = root / f"{job_id}.json{suffix}"
            if candidate.exists() and self._paths.remove_file(candidate, root=root):
                removed += 1
        return removed

    @staticmethod
    def _log(job_id: str, report: CleanupReport) -> None:
        if report.details:
            logger.info("Limpieza del job %s: %s", job_id, ", ".join(report.details))

    @staticmethod
    def _iter_entries(root: Path) -> list[Path]:
        if not root.is_dir():
            return []
        return [entry for entry in root.iterdir() if entry.name not in _PROTECTED_NAMES]
