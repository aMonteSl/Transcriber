"""Localizacion de las librerias de runtime CUDA (cuBLAS, cuDNN).

CTranslate2 carga cuBLAS y cuDNN dinamicamente en tiempo de ejecucion y las
ruedas de `pip` **no las incluyen**. Se instalan como paquetes aparte
(`nvidia-cublas-cu12`, `nvidia-cudnn-cu12`) dentro de
`site-packages/nvidia/<lib>/bin/` (Windows) o `.../lib/` (Linux), pero ese
directorio no esta en la ruta de busqueda de DLL del proceso: sin registrarlo,
el modelo carga bien y el primer `encode()` revienta con
`Library cublas64_12.dll is not found or cannot be loaded`.

Este modulo hace dos cosas, ambas idempotentes:

1. Registra esos directorios en el proceso (`os.add_dll_directory` + `PATH`).
2. Comprueba que las librerias requeridas se pueden localizar, para que el
   diagnostico aparezca en `/health` y en el arranque, no a mitad de un job.
"""

from __future__ import annotations

import ctypes
import os
import sys
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path

from app.core.logging import get_logger

logger = get_logger(__name__)

#: Librerias que CTranslate2 necesita para ejecutar Whisper en GPU.
_REQUIRED_LIBRARIES: dict[str, tuple[str, ...]] = {
    "win32": ("cublas64_12.dll", "cudnn64_9.dll"),
    "linux": ("libcublas.so.12", "libcudnn.so.9"),
}

_PIP_HINT = "pip install nvidia-cublas-cu12 nvidia-cudnn-cu12  (dentro del venv del backend)"


@dataclass(frozen=True)
class CudaRuntimeStatus:
    """Resultado de localizar el runtime CUDA."""

    ready: bool
    registered_dirs: tuple[Path, ...]
    missing: tuple[str, ...]

    @property
    def detail(self) -> str | None:
        """Explicacion legible cuando falta algo; None si todo esta."""
        if self.ready:
            return None
        return (
            f"Faltan librerias CUDA para transcribir en GPU: {', '.join(self.missing)}. "
            f"Instalalas con: {_PIP_HINT}"
        )


class CudaRuntime:
    """Registra y verifica las librerias CUDA que usa el motor de transcripcion."""

    def __init__(self, *, platform: str | None = None) -> None:
        self._platform = platform or sys.platform
        self._status: CudaRuntimeStatus | None = None
        self._dll_handles: list[object] = []  # mantiene vivos los add_dll_directory

    # -- API publica --------------------------------------------------------

    def ensure(self) -> CudaRuntimeStatus:
        """Registra los directorios de librerias (una vez) y devuelve el estado."""
        if self._status is None:
            dirs = self._register(self.library_dirs())
            missing = tuple(name for name in self.required() if not self._can_locate(name, dirs))
            self._status = CudaRuntimeStatus(
                ready=not missing, registered_dirs=dirs, missing=missing
            )
            if missing:
                logger.warning(self._status.detail)
            else:
                logger.debug("Runtime CUDA localizado en %s", [str(d) for d in dirs])
        return self._status

    def required(self) -> tuple[str, ...]:
        """Librerias requeridas en esta plataforma (vacio si no aplica)."""
        return _REQUIRED_LIBRARIES.get(self._platform, ())

    def library_dirs(self) -> tuple[Path, ...]:
        """Directorios `nvidia/<lib>/bin|lib` instalados por los paquetes de pip."""
        spec = find_spec("nvidia")
        if spec is None or not spec.submodule_search_locations:
            return ()

        subdir = "bin" if self._platform == "win32" else "lib"
        found: list[Path] = []
        for location in spec.submodule_search_locations:
            root = Path(location)
            if not root.is_dir():
                continue
            for package in sorted(root.iterdir()):
                candidate = package / subdir
                if candidate.is_dir():
                    found.append(candidate)
        return tuple(found)

    # -- Internos -----------------------------------------------------------

    def _register(self, dirs: tuple[Path, ...]) -> tuple[Path, ...]:
        """Hace visibles los directorios al cargador de DLL del proceso.

        `os.add_dll_directory` cubre las cargas que hace Python; el `PATH`
        cubre las que hace CTranslate2 por su cuenta con `LoadLibrary`.
        """
        if not dirs:
            return ()

        if self._platform == "win32" and hasattr(os, "add_dll_directory"):
            for directory in dirs:
                try:
                    self._dll_handles.append(os.add_dll_directory(str(directory)))
                except OSError:  # pragma: no cover - depende del SO
                    logger.debug("No se pudo registrar %s", directory, exc_info=True)

        current = os.environ.get("PATH", "")
        entries = current.split(os.pathsep) if current else []
        new_entries = [str(d) for d in dirs if str(d) not in entries]
        if new_entries:
            os.environ["PATH"] = os.pathsep.join([*new_entries, *entries])
        return dirs

    def _can_locate(self, name: str, dirs: tuple[Path, ...]) -> bool:
        """True si la libreria esta en los directorios registrados o en el sistema."""
        if any((directory / name).is_file() for directory in dirs):
            return True
        # Tambien vale un CUDA Toolkit instalado a nivel de sistema.
        try:
            ctypes.CDLL(name)
        except OSError:
            return False
        return True
