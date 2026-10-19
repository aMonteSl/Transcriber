"""Si el motor de transcripcion se puede cargar de verdad, y si no, por que.

`find_spec("faster_whisper")` solo dice que el paquete esta en disco. No basta:
CTranslate2 (la libreria que hay debajo) es una extension nativa, y Windows
puede negarse a cargarla aunque este instalada. Con el **Control de
aplicaciones inteligente** activado, cualquier DLL sin firma reconocida se
bloquea, y entonces la aplicacion "ve" el paquete instalado pero revienta al
transcribir, y ademas no detecta la GPU (la consulta CUDA pasa por CTranslate2).

Este modulo intenta la importacion real una sola vez y traduce el fallo a un
mensaje accionable que acaba en `/health` y en la interfaz.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass

from app.core.logging import get_logger

logger = get_logger(__name__)

#: El mensaje de Windows cambia con el idioma del sistema.
_APP_CONTROL = re.compile(
    r"control de aplicaciones|application control|code integrity|integridad de c|"
    r"directiva de seguridad|security policy blocked",
    re.IGNORECASE,
)

_APP_CONTROL_DETAIL = (
    "Windows esta bloqueando las librerias del motor (Control de aplicaciones "
    "inteligente): estan instaladas, pero no se pueden cargar por no estar "
    "firmadas. Desactivalo en Seguridad de Windows > Control de aplicaciones y "
    "navegador > Control de aplicaciones inteligente, y reinicia la aplicacion."
)

_lock = threading.Lock()
_cached: EngineProbe | None = None


@dataclass(frozen=True)
class EngineProbe:
    """Resultado de intentar cargar el motor."""

    #: El motor se importa y se puede usar.
    ok: bool
    #: Explicacion accionable cuando no (None si todo bien).
    detail: str | None = None
    #: El paquete esta, pero el sistema operativo impide cargarlo.
    blocked: bool = False


def probe_engine(*, refresh: bool = False) -> EngineProbe:
    """Importa `faster_whisper` (y con el CTranslate2). Cacheado.

    Importar cuesta ~1 s la primera vez y el resultado no cambia mientras el
    proceso vive, asi que se guarda. `refresh=True` lo vuelve a intentar.
    """
    global _cached
    if _cached is not None and not refresh:
        return _cached

    with _lock:
        if _cached is None or refresh:
            _cached = _probe()
    return _cached


def reset_cache() -> None:
    """Olvida el resultado (para los tests)."""
    set_probe(None)


def set_probe(probe: EngineProbe | None) -> None:
    """Fija el resultado sin sondear. Para los tests: que no dependan de si el
    motor se puede cargar en la maquina que los ejecuta."""
    global _cached
    with _lock:
        _cached = probe


def _probe() -> EngineProbe:
    try:
        import faster_whisper  # noqa: F401
    except ImportError as exc:
        message = str(exc)
        if _APP_CONTROL.search(message):
            logger.error("El sistema bloquea las librerias del motor: %s", message)
            return EngineProbe(ok=False, detail=_APP_CONTROL_DETAIL, blocked=True)
        logger.warning("No se pudo importar faster-whisper: %s", message)
        return EngineProbe(
            ok=False,
            detail=(
                "faster-whisper no se puede cargar: "
                f"{message}. Ejecuta scripts\\start.ps1 para reinstalar el entorno."
            ),
        )
    except Exception as exc:  # pragma: no cover - defensivo
        logger.warning("Fallo inesperado al cargar faster-whisper", exc_info=True)
        return EngineProbe(ok=False, detail=f"{type(exc).__name__}: {exc}")
    return EngineProbe(ok=True)
