"""Utilidades de formateo de marcas de tiempo."""

from __future__ import annotations


def _split(seconds: float) -> tuple[int, int, int, int]:
    total_ms = max(0, round(seconds * 1000))
    hours, rest = divmod(total_ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, millis = divmod(rest, 1000)
    return hours, minutes, secs, millis


def format_hhmmss(seconds: float) -> str:
    """`3751.2` -> `'01:02:31'`."""
    hours, minutes, secs, _ = _split(seconds)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def format_srt_timestamp(seconds: float) -> str:
    """`3751.2` -> `'01:02:31,200'` (formato SubRip)."""
    hours, minutes, secs, millis = _split(seconds)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def format_vtt_timestamp(seconds: float) -> str:
    """`3751.2` -> `'01:02:31.200'` (formato WebVTT)."""
    hours, minutes, secs, millis = _split(seconds)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{millis:03d}"


def format_duration(seconds: float) -> str:
    """Duracion legible: `'1h 30m 12s'`."""
    hours, minutes, secs, _ = _split(seconds)
    if hours:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"
