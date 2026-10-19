"""Fecha real de una clase a partir de lo que se sabe de la grabacion.

La biblioteca ordena las clases por *cuando se dieron*, no por cuando se
subieron. Ese instante se decide una sola vez, al terminar el trabajo, con
esta cadena de prioridad:

1. **Metadatos del audio** (`creation_time`, `date`...), que escribe la
   aplicacion de grabacion (Voice Memos, un movil, OBS...).
2. **Fecha de modificacion del archivo** en el equipo del usuario, que el
   navegador envia al subir (`File.lastModified`).
3. **Fecha de subida** (el reloj del servidor) si no hay nada mejor.

Todas las funciones son puras: no ejecutan ffprobe ni tocan el disco.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

from app.models.transcription import RecordedAtSource

#: Claves de metadatos que pueden contener el instante de grabacion, por orden
#: de fiabilidad. Se comparan en minusculas (ffprobe respeta la grafia del
#: codificador: `creation_time`, `TDRC`, `com.apple.quicktime.creationdate`).
_DATE_TAGS: tuple[str, ...] = (
    "creation_time",
    "com.apple.quicktime.creationdate",
    "creation_date",
    "date",
    "tdrc",  # ID3v2.4 (MP3): fecha de grabacion
)

#: Ventana de plausibilidad. Antes de 2000 aparecen los "epoch" de MP4
#: (1904-01-01, 1970-01-01) cuando el codificador no escribio nada real.
_MIN_YEAR = 2000
_FUTURE_TOLERANCE = timedelta(days=1)

_DATE_ONLY = re.compile(r"^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?$")


def parse_timestamp(value: str | None) -> datetime | None:
    """Interpreta una fecha de metadatos (UTC). None si no es interpretable.

    Acepta ISO 8601 (`2026-09-10T18:32:48.000000Z`, con offset, con espacio en
    vez de `T`) y fechas parciales (`2026`, `2026-09`, `2026-09-10`). Una fecha
    sin zona horaria se toma como UTC: no hay forma de saber mas.
    """
    if not value:
        return None
    text = value.strip()
    if not text:
        return None

    match = _DATE_ONLY.match(text)
    if match:
        year, month, day = (int(part) if part else 1 for part in match.groups())
        try:
            return datetime(year, month, day, tzinfo=UTC)
        except ValueError:
            return None

    normalised = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(normalised)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def is_plausible(moment: datetime, *, now: datetime | None = None) -> bool:
    """Descarta placeholders (1904/1970) y fechas del futuro."""
    reference = now or datetime.now(UTC)
    return moment.year >= _MIN_YEAR and moment <= reference + _FUTURE_TOLERANCE


def extract_recording_time(
    tags: Mapping[str, str], *, now: datetime | None = None
) -> datetime | None:
    """Instante de grabacion segun los metadatos del contenedor, si es fiable."""
    lowered = {str(key).lower(): str(value) for key, value in tags.items()}
    for key in _DATE_TAGS:
        parsed = parse_timestamp(lowered.get(key))
        if parsed is not None and is_plausible(parsed, now=now):
            return parsed
    return None


def file_modified_to_datetime(
    milliseconds: int | None, *, now: datetime | None = None
) -> datetime | None:
    """`File.lastModified` del navegador (ms desde epoch) -> instante UTC fiable."""
    if milliseconds is None or milliseconds <= 0:
        return None
    try:
        moment = datetime.fromtimestamp(milliseconds / 1000, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None
    return moment if is_plausible(moment, now=now) else None


def resolve_recorded_at(
    tags: Mapping[str, str],
    file_modified_at: datetime | None,
    uploaded_at: datetime,
    *,
    now: datetime | None = None,
) -> tuple[datetime, RecordedAtSource]:
    """Aplica la cadena de prioridad y dice de donde salio la fecha."""
    from_tags = extract_recording_time(tags, now=now)
    if from_tags is not None:
        return from_tags, RecordedAtSource.AUDIO_METADATA

    if file_modified_at is not None:
        candidate = (
            file_modified_at.replace(tzinfo=UTC)
            if file_modified_at.tzinfo is None
            else file_modified_at.astimezone(UTC)
        )
        if is_plausible(candidate, now=now):
            return candidate, RecordedAtSource.FILE_MODIFIED

    return uploaded_at, RecordedAtSource.UPLOAD
