"""Utilidades de manejo de nombres y rutas de archivo."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

_UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9._-]+")
_MULTIPLE_SEPARATORS = re.compile(r"[-_]{2,}")


def get_extension(filename: str) -> str:
    """Extension en minusculas, incluyendo el punto (`''` si no tiene)."""
    return Path(filename).suffix.lower()


def sanitize_filename(filename: str, *, fallback: str = "audio") -> str:
    """Convierte un nombre de archivo subido en un nombre seguro para disco.

    Elimina rutas, acentos y caracteres no ASCII. Nunca devuelve cadena vacia.
    """
    base = Path(filename.replace("\\", "/")).name
    normalised = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode()
    cleaned = _UNSAFE_CHARS.sub("_", normalised).strip("._-")
    cleaned = _MULTIPLE_SEPARATORS.sub("_", cleaned)
    if not cleaned or cleaned == get_extension(base).lstrip("."):
        suffix = get_extension(base)
        return f"{fallback}{suffix}"
    return cleaned


#: Tipos MIME de los contenedores admitidos (lo que declara el endpoint de audio).
_MEDIA_TYPES: dict[str, str] = {
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".mp4": "video/mp4",
    ".wav": "audio/wav",
    # Vorbis u Opus (las notas de voz de WhatsApp y Telegram son .ogg con Opus).
    ".ogg": "audio/ogg",
}


def media_type_for(filename: str) -> str:
    """Tipo MIME segun la extension; `application/octet-stream` si es desconocida."""
    return _MEDIA_TYPES.get(get_extension(filename), "application/octet-stream")


def human_size(size_bytes: int) -> str:
    """`1536` -> `'1.5 KB'`."""
    size = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} {unit}"
        size /= 1024
    return f"{size:.1f} GB"
