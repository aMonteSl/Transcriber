"""Papelera recuperable.

    data/trash/<entry_id>/manifest.json   ficha de la entrada (`TrashEntry`)
    data/trash/<entry_id>/audio/          era data/audio/<id>/
    data/trash/<entry_id>/transcripts/    era data/transcripts/<id>/
    data/trash/<entry_id>/subject/        era subjects/<id>/

Borrar = mover (un rename dentro del mismo volumen: instantaneo y sin copiar
gigabytes). Restaurar = mover de vuelta, solo si el destino sigue libre.
Purgar = borrar la entrada de verdad, a mano o al arrancar pasados
`TRASH_RETENTION_DAYS`.

Toda ruta se deriva de identificadores validados y pasa por `ensure_within`
antes de moverse o borrarse. Si un movimiento falla a medias se deshace lo ya
movido: la biblioteca nunca queda con una clase sin audio o sin documento. La
limpieza de arranque no entra aqui: `CleanupService` solo recorre `audio/`,
`temp/` y `transcripts/`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from app.core.config import Settings
from app.core.exceptions import (
    ClassTranscriberError,
    StorageError,
    SubjectNotFoundError,
    TranscriptionNotFoundError,
    TrashEntryNotFoundError,
    TrashRestoreConflictError,
)
from app.core.logging import get_logger
from app.models.trash import TrashEntry, TrashKind
from app.services.storage.atomic import write_text_atomic
from app.services.storage.paths import (
    TRASH_AUDIO_DIR,
    TRASH_MANIFEST,
    TRASH_SUBJECT_DIR,
    TRASH_TRANSCRIPTS_DIR,
    StoragePaths,
    ensure_within,
    validate_job_id,
)
from app.services.subjects.ids import validate_subject_id

logger = get_logger(__name__)

#: Un movimiento pendiente: (origen, destino, raiz del origen, raiz del destino).
_Move = tuple[Path, Path, Path, Path]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _tree_size(path: Path) -> int:
    try:
        return sum(entry.stat().st_size for entry in path.rglob("*") if entry.is_file())
    except OSError:  # pragma: no cover - depende del SO
        return 0


class TrashService:
    """Mueve clases y asignaturas a la papelera, las lista, restaura y purga."""

    def __init__(self, settings: Settings, *, paths: StoragePaths | None = None) -> None:
        self._settings = settings
        self._paths = paths or StoragePaths(settings)

    @property
    def retention_days(self) -> int:
        return self._settings.trash_retention_days

    # -- Enviar a la papelera -----------------------------------------------

    def trash_recording(
        self,
        recording_id: str,
        *,
        title: str,
        subject: str | None,
        batch_id: str | None = None,
    ) -> TrashEntry:
        """Mueve `audio/<id>` y `transcripts/<id>` (lo que exista) a una entrada nueva.

        Una clase sin transcribir solo tiene grabacion; una clase antigua puede
        no conservar la grabacion. Se mueve lo que hay y la ficha lo recuerda.
        """
        job = self._paths.for_job(recording_id)
        if not job.audio_dir.is_dir() and not job.transcript_dir.is_dir():
            raise TranscriptionNotFoundError(f"No existe la clase '{recording_id}'.")

        entry_dir = self._new_entry_dir()
        moves: list[_Move] = []
        items: list[str] = []
        if job.audio_dir.is_dir():
            # La grabacion va primero: es lo que Windows puede tener bloqueado,
            # y si falla no se ha movido nada todavia.
            moves.append(
                (
                    job.audio_dir,
                    entry_dir / TRASH_AUDIO_DIR,
                    self._paths.audio_root,
                    self._paths.trash_root,
                )
            )
            items.append(TRASH_AUDIO_DIR)
        if job.transcript_dir.is_dir():
            moves.append(
                (
                    job.transcript_dir,
                    entry_dir / TRASH_TRANSCRIPTS_DIR,
                    self._paths.transcripts_root,
                    self._paths.trash_root,
                )
            )
            items.append(TRASH_TRANSCRIPTS_DIR)

        entry = TrashEntry(
            entry_id=entry_dir.name,
            kind=TrashKind.TRANSCRIPTION,
            id=job.job_id,
            title=title,
            subject=subject,
            deleted_at=_utcnow(),
            batch_id=batch_id,
            items=items,
            size_bytes=sum(_tree_size(source) for source, _, _, _ in moves),
        )
        self._execute(entry_dir, entry, moves)
        # Los temporales de un trabajo terminado no valen nada: fuera.
        self._paths.remove_tree(job.temp_dir, root=self._paths.temp_root)
        return entry

    #: Nombre historico (cuando una clase era siempre una transcripcion).
    trash_transcription = trash_recording

    def trash_subject(
        self, subject_id: str, *, name: str, batch_id: str | None = None
    ) -> TrashEntry:
        """Mueve `subjects/<id>` a una entrada nueva."""
        directory = self._subject_dir(subject_id)
        if not directory.is_dir():
            raise SubjectNotFoundError(f"No existe la asignatura '{subject_id}'.")

        entry_dir = self._new_entry_dir()
        moves: list[_Move] = [
            (
                directory,
                entry_dir / TRASH_SUBJECT_DIR,
                self._paths.subjects_root,
                self._paths.trash_root,
            )
        ]
        entry = TrashEntry(
            entry_id=entry_dir.name,
            kind=TrashKind.SUBJECT,
            id=subject_id,
            title=name,
            subject=subject_id,
            deleted_at=_utcnow(),
            batch_id=batch_id,
            items=[TRASH_SUBJECT_DIR],
            size_bytes=_tree_size(directory),
        )
        self._execute(entry_dir, entry, moves)
        return entry

    # -- Consulta -----------------------------------------------------------

    def list(self) -> list[TrashEntry]:
        """Entradas legibles, de la mas reciente a la mas antigua."""
        root = self._paths.trash_root
        if not root.is_dir():
            return []
        entries: list[TrashEntry] = []
        for child in root.iterdir():
            if child.is_dir():
                entry = self._read_manifest(child)
                if entry is not None:
                    entries.append(entry)
        entries.sort(key=lambda e: (e.deleted_at, e.entry_id), reverse=True)
        return entries

    def get(self, entry_id: str) -> TrashEntry:
        entry_dir = self._entry_dir(entry_id)
        entry = self._read_manifest(entry_dir) if entry_dir.is_dir() else None
        if entry is None:
            raise TrashEntryNotFoundError(f"No existe la entrada '{entry_id}' en la papelera.")
        return entry

    # -- Restaurar y purgar -------------------------------------------------

    def restore(self, entry_id: str) -> TrashEntry:
        """Devuelve la entrada a su sitio. Nunca sobrescribe: 409 si el destino existe."""
        entry = self.get(entry_id)
        entry_dir = self._entry_dir(entry.entry_id)
        moves = self._restore_moves(entry, entry_dir)

        for _, destination, _, _ in moves:
            if destination.exists():
                raise TrashRestoreConflictError(
                    f"No se puede restaurar '{entry.title}': ya existe algo con su "
                    f"identificador ('{entry.id}').",
                    detail=str(destination),
                )

        done: list[_Move] = []
        try:
            for move in moves:
                self._move(*move)
                done.append(move)
        except Exception:
            self._undo(done)
            raise

        self._paths.remove_tree(entry_dir, root=self._paths.trash_root)
        logger.info(
            "Restaurado de la papelera: %s '%s' (%s)", entry.kind.value, entry.title, entry.id
        )
        return entry

    def purge(self, entry_id: str) -> None:
        """Borra una entrada para siempre."""
        entry = self.get(entry_id)
        self._paths.remove_tree(self._entry_dir(entry.entry_id), root=self._paths.trash_root)
        logger.info("Purgado de la papelera: %s '%s' (%s)", entry.kind.value, entry.title, entry.id)

    def purge_expired(self, *, now: datetime | None = None) -> int:
        """Borra las entradas que superan la retencion. Devuelve cuantas."""
        days = self.retention_days
        if days <= 0:
            return 0
        reference = now or _utcnow()
        purged = 0
        for entry in self.list():
            expires = entry.expires_at(days)
            if expires is not None and expires <= reference:
                self._paths.remove_tree(
                    self._entry_dir(entry.entry_id), root=self._paths.trash_root
                )
                purged += 1
                logger.info(
                    "Purgado por caducidad (%d dias): %s '%s'", days, entry.kind.value, entry.title
                )
        return purged

    def empty(self) -> int:
        """Vacia la papelera. Devuelve cuantas entradas se han borrado."""
        purged = 0
        for entry in self.list():
            self._paths.remove_tree(self._entry_dir(entry.entry_id), root=self._paths.trash_root)
            purged += 1
        if purged:
            logger.info("Papelera vaciada: %d entradas", purged)
        return purged

    # -- Internos -----------------------------------------------------------

    def _new_entry_dir(self) -> Path:
        return self._paths.for_trash_entry(uuid.uuid4().hex)

    def _entry_dir(self, entry_id: str) -> Path:
        try:
            return self._paths.for_trash_entry(entry_id)
        except ClassTranscriberError as exc:
            raise TrashEntryNotFoundError(
                f"No existe la entrada '{entry_id}' en la papelera."
            ) from exc

    def _subject_dir(self, subject_id: str) -> Path:
        root = self._paths.subjects_root
        return ensure_within(root, root / validate_subject_id(subject_id))

    def _move(
        self, source: Path, destination: Path, source_root: Path, destination_root: Path
    ) -> None:
        self._paths.move_tree(
            source, destination, source_root=source_root, destination_root=destination_root
        )

    def _execute(self, entry_dir: Path, entry: TrashEntry, moves: list[_Move]) -> None:
        """Escribe la ficha y mueve. Si algo falla, deshace y no deja entrada."""
        entry_dir.mkdir(parents=True, exist_ok=False)
        done: list[_Move] = []
        try:
            write_text_atomic(entry_dir / TRASH_MANIFEST, entry.model_dump_json(indent=2))
            for move in moves:
                self._move(*move)
                done.append(move)
        except Exception:
            if self._undo(done):
                self._paths.remove_tree(entry_dir, root=self._paths.trash_root)
            raise
        logger.info(
            "Enviado a la papelera: %s '%s' (%s) -> trash/%s",
            entry.kind.value,
            entry.title,
            entry.id,
            entry_dir.name,
        )

    def _undo(self, done: list[_Move]) -> bool:
        """Deshace movimientos ya hechos. False si algo no pudo volver (se conserva)."""
        for source, destination, source_root, destination_root in reversed(done):
            try:
                self._move(destination, source, destination_root, source_root)
            except Exception:
                logger.error(
                    "No se pudo deshacer el movimiento %s -> %s; se conserva en la papelera",
                    destination,
                    source,
                    exc_info=True,
                )
                return False
        return True

    def _restore_moves(self, entry: TrashEntry, entry_dir: Path) -> list[_Move]:
        if entry.kind is TrashKind.SUBJECT:
            return [
                (
                    entry_dir / TRASH_SUBJECT_DIR,
                    self._subject_dir(entry.id),
                    self._paths.trash_root,
                    self._paths.subjects_root,
                )
            ]

        job = self._paths.for_job(entry.id)
        destinations = {
            TRASH_TRANSCRIPTS_DIR: (job.transcript_dir, self._paths.transcripts_root),
            TRASH_AUDIO_DIR: (job.audio_dir, self._paths.audio_root),
        }
        moves: list[_Move] = []
        for item in entry.items:
            if item not in destinations:
                raise StorageError(
                    f"La ficha de la papelera '{entry.entry_id}' contiene un elemento desconocido.",
                    detail=item,
                )
            source = entry_dir / item
            if not source.is_dir():
                logger.warning(
                    "Falta %s en la entrada %s; se restaura lo demas", item, entry.entry_id
                )
                continue
            target, target_root = destinations[item]
            moves.append((source, target, self._paths.trash_root, target_root))
        return moves

    def _read_manifest(self, entry_dir: Path) -> TrashEntry | None:
        """Ficha de una entrada; None (y aviso) si falta, esta rota o manipulada."""
        manifest = entry_dir / TRASH_MANIFEST
        if not manifest.is_file():
            logger.warning("Entrada de la papelera sin ficha: %s (se ignora)", entry_dir.name)
            return None
        try:
            entry = TrashEntry.model_validate_json(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError, ValidationError) as exc:
            logger.warning("Ficha ilegible en trash/%s: %s", entry_dir.name, type(exc).__name__)
            return None
        try:
            if entry.entry_id != entry_dir.name:
                raise StorageError("La ficha no corresponde a su carpeta.")
            if entry.kind is TrashKind.SUBJECT:
                validate_subject_id(entry.id)
            else:
                validate_job_id(entry.id)
        except ClassTranscriberError as exc:
            logger.warning("Ficha manipulada en trash/%s: %s", entry_dir.name, exc.message)
            return None
        return entry
