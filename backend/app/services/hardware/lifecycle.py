"""Ciclo de vida de los modelos en GPU.

Una GPU de portatil no aguanta pyannote y `large-v3` residentes a la vez sin
riesgo de OOM. Este objeto centraliza dos cosas:

1. **Exclusion mutua**: solo un modelo usa la GPU en cada momento, tambien si
   dos trabajos coinciden.
2. **Liberacion**: tras cada fase se devuelve la memoria que ya no hace falta.

La estrategia del pipeline es secuencial: diarizar -> liberar pyannote ->
cargar/ejecutar Whisper (que puede quedarse residente entre trabajos segun
`WHISPER_KEEP_LOADED`).
"""

from __future__ import annotations

import gc
import threading
from collections.abc import Iterator
from contextlib import contextmanager

from app.core.logging import get_logger

logger = get_logger(__name__)


class ModelLifecycle:
    """Serializa el uso de la GPU y libera memoria entre modelos."""

    def __init__(self) -> None:
        self._lock = threading.RLock()

    @contextmanager
    def exclusive(self, label: str) -> Iterator[None]:
        """Seccion en la que un unico modelo puede usar la GPU."""
        acquired = self._lock.acquire(blocking=False)
        if not acquired:
            logger.info("Esperando a que la GPU quede libre para: %s", label)
            self._lock.acquire()
        try:
            yield
        finally:
            self._lock.release()

    def free_gpu_memory(self, reason: str = "") -> None:
        """Recolecta basura y vacia la cache de CUDA de PyTorch si existe."""
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
                logger.debug("Cache CUDA de PyTorch vaciada%s", f" ({reason})" if reason else "")
        except Exception:  # pragma: no cover - sin torch o sin GPU
            return
