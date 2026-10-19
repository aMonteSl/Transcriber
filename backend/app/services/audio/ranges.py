"""Tiempos, puntos de corte y tramos de audio: interpretacion y validacion.

Funciones puras (sin FFmpeg ni disco). Todo lo que llega de la interfaz pasa
por aqui antes de convertirse en un comando: un punto fuera del audio, dos
cortes demasiado juntos o dos tramos solapados se rechazan con
`InvalidAudioRangeError` (422), nunca llegan a FFmpeg.

La duracion de referencia es la de la grabacion medida por ffprobe, no el fin
del ultimo segmento de la transcripcion.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from itertools import pairwise

from app.core.exceptions import InvalidAudioRangeError

#: Tolerancia al comparar con la duracion (ffprobe estima el mp3 con ±0,05 s).
DURATION_TOLERANCE = 0.05

#: Un tramo `[inicio, fin]` en segundos.
Range = tuple[float, float]

Timecode = str | int | float


def parse_timecode(value: Timecode) -> float:
    """Segundos a partir de un numero o de `[[H:]M:]S[.fff]` (coma o punto decimal).

    `"1:02:31.5"` -> 3751.5, `"62:31"` -> 3751.0, `"3751"` -> 3751.0,
    `"00:00:00,500"` -> 0.5. Rechaza vacio, negativos, mas de tres partes y
    valores no finitos.
    """
    if isinstance(value, bool):
        raise InvalidAudioRangeError("Un tiempo no puede ser un booleano.")
    if isinstance(value, int | float):
        seconds = float(value)
    else:
        text = str(value).strip().replace(",", ".")
        if not text:
            raise InvalidAudioRangeError("El tiempo esta vacio.")
        parts = text.split(":")
        if len(parts) > 3:
            raise InvalidAudioRangeError(
                f"Tiempo no valido: '{value}'.", detail="Formato esperado: [[HH:]MM:]SS[.fff]."
            )
        seconds = 0.0
        for index, part in enumerate(parts):
            piece = part.strip()
            if not piece:
                raise InvalidAudioRangeError(f"Tiempo no valido: '{value}'.")
            try:
                number = float(piece)
            except ValueError as exc:
                raise InvalidAudioRangeError(f"Tiempo no valido: '{value}'.") from exc
            is_last = index == len(parts) - 1
            if not is_last and (number != int(number) or number < 0):
                raise InvalidAudioRangeError(f"Tiempo no valido: '{value}'.")
            if not is_last and len(parts) == 3 and index == 1 and number >= 60:
                raise InvalidAudioRangeError(f"Tiempo no valido: '{value}'.")
            seconds = seconds * 60 + number
    if math.isnan(seconds) or math.isinf(seconds):
        raise InvalidAudioRangeError(f"Tiempo no valido: '{value}'.")
    if seconds < 0:
        raise InvalidAudioRangeError(f"Un tiempo no puede ser negativo: '{value}'.")
    return round(seconds, 3)


def format_timecode(seconds: float) -> str:
    """`3751.5` -> `'01:02:31.500'`."""
    total_ms = max(0, round(seconds * 1000))
    hours, rest = divmod(total_ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{millis:03d}"


def validate_cut_points(
    points: Iterable[Timecode],
    *,
    duration: float,
    min_gap: float,
    max_parts: int,
) -> list[float]:
    """Puntos de corte validos, ordenados y sin repetidos.

    Cada punto debe estar en `[min_gap, duracion - min_gap]` y separado al
    menos `min_gap` del anterior; con N puntos salen N+1 partes (`<= max_parts`).
    """
    parsed = sorted(parse_timecode(point) for point in points)
    if not parsed:
        raise InvalidAudioRangeError("Hace falta al menos un punto de corte.")
    if len(parsed) + 1 > max_parts:
        raise InvalidAudioRangeError(
            f"Demasiadas partes: {len(parsed) + 1} (maximo {max_parts}).",
        )
    if duration <= 0:
        raise InvalidAudioRangeError("La grabacion no tiene duracion conocida.")
    previous = 0.0
    for point in parsed:
        if point < min_gap - 1e-9 or point > duration - min_gap + 1e-9:
            raise InvalidAudioRangeError(
                f"El corte en {format_timecode(point)} queda fuera del audio "
                f"(debe estar entre {format_timecode(min_gap)} y "
                f"{format_timecode(max(0.0, duration - min_gap))}).",
            )
        if point - previous < min_gap - 1e-9:
            raise InvalidAudioRangeError(
                f"Los cortes en {format_timecode(previous)} y {format_timecode(point)} "
                f"estan demasiado juntos (minimo {min_gap:g} s).",
            )
        previous = point
    return parsed


def parts_from_points(points: Sequence[float], duration: float) -> list[Range]:
    """`[p1, p2]` sobre una duracion D -> `[(0, p1), (p1, p2), (p2, D)]`."""
    bounds = [0.0, *points, float(duration)]
    return [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1)]


def validate_ranges(
    ranges: Iterable[Sequence[Timecode]],
    *,
    duration: float,
    min_length: float,
    max_ranges: int,
) -> list[Range]:
    """Tramos `[inicio, fin]` validos: dentro del audio, sin solapes, ordenados.

    El fin puede exceder la duracion en `DURATION_TOLERANCE` (se recorta): la
    interfaz redondea y ffprobe estima.
    """
    parsed: list[Range] = []
    for item in ranges:
        if len(item) != 2:
            raise InvalidAudioRangeError("Cada tramo debe tener inicio y fin.")
        start, end = parse_timecode(item[0]), parse_timecode(item[1])
        if end > duration + DURATION_TOLERANCE:
            raise InvalidAudioRangeError(
                f"El tramo termina en {format_timecode(end)}, mas alla del final "
                f"del audio ({format_timecode(duration)}).",
            )
        end = min(end, float(duration))
        if end - start < min_length - 1e-9:
            raise InvalidAudioRangeError(
                f"El tramo {format_timecode(start)} - {format_timecode(end)} es demasiado "
                f"corto (minimo {min_length:g} s).",
            )
        parsed.append((start, end))
    if not parsed:
        raise InvalidAudioRangeError("Hace falta al menos un tramo.")
    if len(parsed) > max_ranges:
        raise InvalidAudioRangeError(f"Demasiados tramos: {len(parsed)} (maximo {max_ranges}).")
    parsed.sort()
    for (_, previous_end), (start, end) in pairwise(parsed):
        if start < previous_end - 1e-9:
            raise InvalidAudioRangeError(
                f"Los tramos se solapan en {format_timecode(start)} - "
                f"{format_timecode(min(previous_end, end))}.",
            )
    return parsed


def complement(ranges: Sequence[Range], duration: float, *, min_length: float) -> list[Range]:
    """Tramos que quedan al quitar `ranges` (ya validados) de `[0, duracion]`.

    Lo que queda debe ser algo (no se puede eliminar todo) y cada tramo
    conservado debe medir al menos `min_length`; si no, el recorte se rechaza.
    """
    kept: list[Range] = []
    cursor = 0.0
    for start, end in sorted(ranges):
        if start - cursor > 1e-9:
            kept.append((cursor, start))
        cursor = max(cursor, end)
    if duration - cursor > 1e-9:
        kept.append((cursor, float(duration)))
    if not kept:
        raise InvalidAudioRangeError("No se puede eliminar la grabacion entera.")
    for start, end in kept:
        if end - start < min_length - 1e-9:
            raise InvalidAudioRangeError(
                f"Quedaria un tramo demasiado corto ({format_timecode(start)} - "
                f"{format_timecode(end)}); minimo {min_length:g} s.",
            )
    return kept


def total_length(ranges: Iterable[Range]) -> float:
    return round(sum(max(0.0, end - start) for start, end in ranges), 3)
