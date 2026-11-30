"""Cerrojo de instancia sobre el directorio de datos.

La limpieza de arranque parte de una premisa: "al arrancar no hay ningun
trabajo en curso". Es cierta para ESTE proceso, pero no si ya hay otro backend
vivo sobre los mismos datos (el acceso directo pulsado dos veces, un servidor
de otra ventana que se quedo abierto). En ese caso `data/temp/` contiene los
temporales de la transcripcion que el otro tiene a medias, y vaciarlo la rompe.

Este cerrojo permite distinguir los dos casos: quien lo consigue es el unico
backend sobre esos datos y puede limpiar; quien no, arranca sin tocar nada.

Es un bloqueo del sistema operativo sobre un archivo, no un archivo "pid": si
el proceso muere de cualquier forma (Ctrl+C, cierre de la ventana, un reinicio
de `--reload`), el sistema lo suelta solo. No puede quedarse puesto por error.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from app.core.logging import get_logger

logger = get_logger(__name__)

LOCK_FILE_NAME = ".backend.lock"


class InstanceLock:
    """Bloqueo exclusivo, no bloqueante, de un archivo del directorio de datos."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._fd: int | None = None

    @property
    def held(self) -> bool:
        return self._fd is not None

    def acquire(self) -> bool:
        """Intenta quedarse el cerrojo. True si este proceso lo tiene.

        Nunca lanza ni espera. Ante la duda (no se puede abrir el archivo)
        devuelve False: lo unico que se pierde es una limpieza, y lo que se
        evita es borrar los archivos de otro proceso.
        """
        if self._fd is not None:
            return True
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self._path, os.O_RDWR | os.O_CREAT, 0o644)
        except OSError as exc:
            logger.warning("No se pudo abrir el cerrojo de datos %s: %s", self._path, exc)
            return False
        try:
            _lock(fd)
        except OSError:
            os.close(fd)
            return False
        self._fd = fd
        return True

    def release(self) -> None:
        """Suelta el cerrojo (idempotente). El archivo se deja: es inofensivo."""
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        try:
            _unlock(fd)
        except OSError:  # pragma: no cover - el cierre lo suelta igualmente
            pass
        finally:
            os.close(fd)


if sys.platform == "win32":
    import msvcrt

    def _lock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)
