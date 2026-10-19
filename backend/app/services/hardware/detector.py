"""Deteccion de hardware de inferencia.

Unico modulo que sabe como averiguar si hay GPU y como se llama. Regla de oro:
**nunca lanza**. Si CTranslate2 no esta, si PyTorch no esta, si `nvidia-smi` no
existe o si tarda demasiado, se degrada a "sin GPU" pero la aplicacion sigue.

Hay dos runtimes independientes y se sondean por separado:

- CTranslate2 (Faster-Whisper) -> `GpuInfo.available`
- PyTorch (pyannote)           -> `GpuInfo.torch_cuda_available`

Que uno vea la GPU no garantiza que el otro este bien instalado.
"""

from __future__ import annotations

import shutil
import subprocess
import threading

from app.core.config import Settings
from app.core.logging import get_logger
from app.models.hardware import GpuInfo

logger = get_logger(__name__)


class HardwareDetector:
    """Averigua que GPU hay disponible, con cache en memoria.

    El resultado se cachea porque lanzar `nvidia-smi` cuesta ~100 ms y el
    hardware no cambia mientras el proceso vive. `refresh()` fuerza un nuevo
    sondeo (util en tests).
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._cached: GpuInfo | None = None
        self._lock = threading.Lock()

    # -- API publica --------------------------------------------------------

    def detect_gpu(self) -> GpuInfo:
        """Informacion de GPU, cacheada tras la primera llamada."""
        if self._cached is not None:
            return self._cached
        with self._lock:
            if self._cached is None:
                self._cached = self._detect()
        return self._cached

    def refresh(self) -> GpuInfo:
        """Vuelve a sondear el hardware ignorando la cache."""
        with self._lock:
            self._cached = self._detect()
        return self._cached

    def cuda_available(self) -> bool:
        """True si CTranslate2 puede usar una GPU CUDA en este equipo."""
        return self.detect_gpu().available

    def torch_cuda_available(self) -> bool:
        """True si PyTorch puede usar una GPU CUDA en este equipo."""
        return self.detect_gpu().torch_cuda_available

    # -- Internos -----------------------------------------------------------

    def _detect(self) -> GpuInfo:
        count = self._cuda_device_count()
        torch_installed, torch_cuda, torch_version, torch_name = self._probe_torch()

        if count <= 0 and not torch_cuda:
            return GpuInfo(
                available=False,
                device_count=0,
                torch_installed=torch_installed,
                torch_cuda_available=False,
                torch_version=torch_version,
            )

        name = self._gpu_name_from_nvidia_smi()
        source = "nvidia-smi" if name else None
        if name is None and torch_name:
            name, source = torch_name, "torch"
        if name is None:
            source = "ctranslate2" if count > 0 else None

        return GpuInfo(
            available=count > 0,
            name=name,
            device_count=max(count, 0),
            source=source,
            torch_installed=torch_installed,
            torch_cuda_available=torch_cuda,
            torch_version=torch_version,
        )

    def _cuda_device_count(self) -> int:
        """Numero de GPUs CUDA visibles para el motor de transcripcion."""
        try:
            import ctranslate2

            return int(ctranslate2.get_cuda_device_count())
        except Exception:  # pragma: no cover - depende del equipo
            logger.debug("ctranslate2 no pudo consultar CUDA", exc_info=True)
            return 0

    def _probe_torch(self) -> tuple[bool, bool, str | None, str | None]:
        """(instalado, ve CUDA, version, nombre de la GPU) segun PyTorch."""
        try:
            import torch
        except Exception:
            return False, False, None, None

        version = str(getattr(torch, "__version__", "")) or None
        try:
            if not torch.cuda.is_available():
                return True, False, version, None
            name = str(torch.cuda.get_device_name(0))
            return True, True, version, name
        except Exception:  # pragma: no cover - depende del equipo
            logger.debug("torch no pudo consultar CUDA", exc_info=True)
            return True, False, version, None

    def _gpu_name_from_nvidia_smi(self) -> str | None:
        """Nombre comercial de la GPU segun `nvidia-smi`, o None."""
        binary = self._settings.nvidia_smi_binary
        if shutil.which(binary) is None:
            logger.debug("'%s' no esta en el PATH; no se puede leer el nombre de GPU", binary)
            return None

        try:
            result = subprocess.run(
                [binary, "--query-gpu=name", "--format=csv,noheader"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=True,
                timeout=self._settings.gpu_detection_timeout_seconds,
            )
        except Exception:  # pragma: no cover - depende del equipo
            logger.debug("Fallo al ejecutar nvidia-smi", exc_info=True)
            return None

        for line in (result.stdout or "").splitlines():
            name = line.strip()
            if name:
                return name
        return None
