"""Tests de las utilidades transversales (marcas de tiempo y nombres)."""

from __future__ import annotations

import pytest

from app.utils.files import get_extension, human_size, sanitize_filename
from app.utils.timecode import (
    format_duration,
    format_hhmmss,
    format_srt_timestamp,
    format_vtt_timestamp,
)


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(0, "00:00:00"), (751.2, "00:12:31"), (3751.9, "01:02:31"), (5423, "01:30:23")],
)
def test_format_hhmmss(seconds: float, expected: str) -> None:
    assert format_hhmmss(seconds) == expected


def test_srt_and_vtt_differ_only_in_the_decimal_separator() -> None:
    assert format_srt_timestamp(3751.2) == "01:02:31,200"
    assert format_vtt_timestamp(3751.2) == "01:02:31.200"


def test_format_duration_is_human_readable() -> None:
    assert format_duration(5423) == "1h 30m 23s"
    assert format_duration(75) == "1m 15s"
    assert format_duration(9) == "9s"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("clase 01.mp3", "clase_01.mp3"),
        ("../../etc/passwd.mp3", "passwd.mp3"),
        ("C:\\temp\\clase.wav", "clase.wav"),
        ("Sesi\u00f3n 2.m4a", "Sesion_2.m4a"),
    ],
)
def test_sanitize_filename(raw: str, expected: str) -> None:
    assert sanitize_filename(raw) == expected


def test_sanitize_filename_never_returns_empty() -> None:
    assert sanitize_filename("...").startswith("audio")


@pytest.mark.parametrize(
    ("filename", "expected"),
    [("clase.MP3", ".mp3"), ("clase.tar.gz", ".gz"), ("sinextension", "")],
)
def test_get_extension(filename: str, expected: str) -> None:
    assert get_extension(filename) == expected


def test_human_size() -> None:
    assert human_size(512) == "512 B"
    assert human_size(1536) == "1.5 KB"
