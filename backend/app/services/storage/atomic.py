"""Escritura atomica de archivos.

Un `Ctrl+C` en mitad de un `write_text()` deja un JSON truncado que parece
valido. Aqui se escribe siempre en `<destino>.tmp`, se fuerza el volcado a
disco y solo entonces se renombra: `os.replace()` es atomico dentro del mismo
volumen, asi que el destino final o no existe o esta completo.

Si el proceso muere antes del rename, queda un `.tmp` que la limpieza de
arranque se encarga de borrar.
"""

from __future__ import annotations

import os
from pathlib import Path

from app.core.exceptions import StorageError
from app.core.logging import get_logger

logger = get_logger(__name__)

TEMP_SUFFIX = ".tmp"


def write_text_atomic(path: Path, content: str, *, encoding: str = "utf-8") -> Path:
    """Escribe `content` en `path` de forma atomica. Devuelve `path`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(path.name + TEMP_SUFFIX)

    try:
        with temp_path.open("w", encoding=encoding, newline="\n") as handle:
            handle.write(content)
            handle.flush()
            # fsync garantiza que los bytes estan en disco antes del rename.
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except OSError as exc:
        # Si algo falla, el destino final nunca llega a existir a medias.
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:  # pragma: no cover - depende del SO
            logger.warning("No se pudo limpiar el temporal %s", temp_path)
        raise StorageError(f"No se pudo escribir {path.name}.", detail=str(exc)) from exc

    return path
