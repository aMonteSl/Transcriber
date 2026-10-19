"""Configuracion del logging estandar de Python."""

from __future__ import annotations

import logging
import sys
from typing import Final

from app.core.config import Settings

_LOG_FORMAT: Final = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
_DATE_FORMAT: Final = "%Y-%m-%d %H:%M:%S"

_configured = False


def configure_logging(settings: Settings) -> None:
    """Configura el logging raiz una unica vez por proceso."""
    global _configured
    if _configured:
        return

    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    handler = logging.StreamHandler(stream=sys.stdout)
    handler.setFormatter(logging.Formatter(fmt=_LOG_FORMAT, datefmt=_DATE_FORMAT))

    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()
    root.addHandler(handler)

    # Silencia el ruido de las librerias de terceros mas verbosas.
    logging.getLogger("faster_whisper").setLevel(max(level, logging.INFO))
    logging.getLogger("multipart").setLevel(logging.WARNING)

    _configured = True


def get_logger(name: str) -> logging.Logger:
    """Devuelve un logger con el nombre indicado (normalmente `__name__`)."""
    return logging.getLogger(name)
