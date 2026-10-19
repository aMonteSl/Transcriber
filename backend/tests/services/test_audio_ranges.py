"""Tests de la gramatica de tiempos y de la validacion de cortes y tramos."""

from __future__ import annotations

import pytest

from app.core.exceptions import InvalidAudioRangeError
from app.services.audio.ranges import (
    complement,
    format_timecode,
    parse_timecode,
    parts_from_points,
    total_length,
    validate_cut_points,
    validate_ranges,
)

# -- parse_timecode -----------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1:02:31.5", 3751.5),
        ("01:02:31,500", 3751.5),
        ("62:31", 3751.0),
        ("3751", 3751.0),
        ("00:00:00,500", 0.5),
        ("0", 0.0),
        (" 12.25 ", 12.25),
        (3751, 3751.0),
        (12.3456, 12.346),
        ("2:00", 120.0),
    ],
)
def test_parse_timecode_accepts_numbers_and_clock_formats(value: object, expected: float) -> None:
    assert parse_timecode(value) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        "-5",
        -5,
        "1:2:3:4",
        "abc",
        "1:xx",
        "nan",
        "inf",
        float("nan"),
        float("inf"),
        "1::2",
        "1:75:00",
        "1.5:00",
        True,
    ],
)
def test_parse_timecode_rejects_garbage(value: object) -> None:
    with pytest.raises(InvalidAudioRangeError):
        parse_timecode(value)  # type: ignore[arg-type]


def test_format_timecode_round_trips() -> None:
    assert format_timecode(3751.5) == "01:02:31.500"
    assert format_timecode(0) == "00:00:00.000"
    assert parse_timecode(format_timecode(5362.499)) == 5362.499


# -- Puntos de corte ---------------------------------------------------------------


def test_cut_points_are_sorted_and_split_the_audio() -> None:
    points = validate_cut_points(["30:00", "10:00"], duration=3600.0, min_gap=1.0, max_parts=20)

    assert points == [600.0, 1800.0]
    assert parts_from_points(points, 3600.0) == [(0.0, 600.0), (600.0, 1800.0), (1800.0, 3600.0)]


@pytest.mark.parametrize(
    "points",
    [
        [],
        ["0"],  # en el borde
        ["3600"],
        ["3599.5"],  # a menos de min_gap del final
        ["0.5"],
        ["10", "10.5"],  # demasiado juntos
        ["10", "10"],  # repetido
        ["-1"],
        ["1:00:01"],
    ],
)
def test_invalid_cut_points_are_rejected(points: list[str]) -> None:
    with pytest.raises(InvalidAudioRangeError):
        validate_cut_points(points, duration=3600.0, min_gap=1.0, max_parts=20)


def test_too_many_parts_are_rejected() -> None:
    with pytest.raises(InvalidAudioRangeError):
        validate_cut_points(["10", "20", "30"], duration=100.0, min_gap=1.0, max_parts=3)
    assert validate_cut_points(["10", "20"], duration=100.0, min_gap=1.0, max_parts=3) == [
        10.0,
        20.0,
    ]


def test_unknown_duration_is_rejected() -> None:
    with pytest.raises(InvalidAudioRangeError):
        validate_cut_points(["10"], duration=0.0, min_gap=1.0, max_parts=5)


# -- Tramos ---------------------------------------------------------------------------


def test_ranges_are_sorted_and_clamped_to_the_duration() -> None:
    ranges = validate_ranges(
        [["50:00", "60:00.04"], [0, "5:00"]], duration=3600.0, min_length=1.0, max_ranges=10
    )

    assert ranges == [(0.0, 300.0), (3000.0, 3600.0)]
    assert total_length(ranges) == 900.0


@pytest.mark.parametrize(
    "ranges",
    [
        [],
        [[10]],
        [[10, 20, 30]],
        [[20, 10]],
        [[10, 10.5]],  # mas corto que min_length
        [[10, 3601]],  # mas alla de la tolerancia
        [[0, 100], [50, 200]],  # solapados
        [[0, 100], [100, 100.2]],
    ],
)
def test_invalid_ranges_are_rejected(ranges: list[list[float]]) -> None:
    with pytest.raises(InvalidAudioRangeError):
        validate_ranges(ranges, duration=3600.0, min_length=1.0, max_ranges=10)


def test_adjacent_ranges_are_allowed() -> None:
    assert validate_ranges(
        [[0, 100], [100, 200]], duration=3600.0, min_length=1.0, max_ranges=10
    ) == [(0.0, 100.0), (100.0, 200.0)]


def test_too_many_ranges_are_rejected() -> None:
    with pytest.raises(InvalidAudioRangeError):
        validate_ranges([[0, 10], [20, 30]], duration=100.0, min_length=1.0, max_ranges=1)


# -- Complemento -----------------------------------------------------------------------


def test_complement_keeps_what_is_not_removed() -> None:
    kept = complement([(300.0, 600.0), (3000.0, 3600.0)], 3600.0, min_length=1.0)

    assert kept == [(0.0, 300.0), (600.0, 3000.0)]


def test_complement_of_a_middle_range_keeps_both_ends() -> None:
    assert complement([(10.0, 20.0)], 30.0, min_length=1.0) == [(0.0, 10.0), (20.0, 30.0)]


def test_complement_refuses_to_remove_everything_or_leave_crumbs() -> None:
    with pytest.raises(InvalidAudioRangeError):
        complement([(0.0, 3600.0)], 3600.0, min_length=1.0)
    with pytest.raises(InvalidAudioRangeError):
        complement([(0.0, 3599.5)], 3600.0, min_length=1.0)
    with pytest.raises(InvalidAudioRangeError):
        complement([(0.5, 3600.0)], 3600.0, min_length=1.0)
