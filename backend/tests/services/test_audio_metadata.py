"""Tests de la fecha real de la clase: metadatos del audio > archivo > subida."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.models.transcription import RecordedAtSource
from app.services.audio.metadata import (
    extract_recording_time,
    file_modified_to_datetime,
    parse_timestamp,
    resolve_recorded_at,
)

NOW = datetime(2026, 9, 11, 12, 0, tzinfo=UTC)
UPLOADED = datetime(2026, 9, 11, 11, 30, tzinfo=UTC)
RECORDED = datetime(2026, 9, 10, 18, 32, 48, tzinfo=UTC)


# -- parse_timestamp -------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2026-09-10T18:32:48.000000Z", RECORDED),
        ("2026-09-10T20:32:48+02:00", RECORDED),
        ("2026-09-10T20:32:48+0200", RECORDED),  # Apple QuickTime
        ("2026-09-10 18:32:48", RECORDED),  # sin zona: se toma como UTC
        ("2026-09-10", datetime(2026, 9, 10, tzinfo=UTC)),
        ("2026-09", datetime(2026, 9, 1, tzinfo=UTC)),
        ("2026", datetime(2026, 1, 1, tzinfo=UTC)),
    ],
)
def test_parse_timestamp_accepts_what_encoders_write(raw: str, expected: datetime) -> None:
    assert parse_timestamp(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "   ", "ayer", "2026-13-45", "10/09/2026", "2026-00"])
def test_parse_timestamp_rejects_garbage(raw: str | None) -> None:
    assert parse_timestamp(raw) is None


# -- extract_recording_time ------------------------------------------------------


def test_creation_time_wins_over_date() -> None:
    tags = {"creation_time": "2026-09-10T18:32:48.000000Z", "date": "2020-01-01"}

    assert extract_recording_time(tags, now=NOW) == RECORDED


def test_tag_keys_are_case_insensitive() -> None:
    assert extract_recording_time({"CREATION_TIME": "2026-09-10T18:32:48Z"}, now=NOW) == RECORDED


def test_apple_and_id3_tags_are_understood() -> None:
    apple = {"com.apple.quicktime.creationdate": "2026-09-10T20:32:48+0200"}
    id3 = {"tdrc": "2026-09-10"}

    assert extract_recording_time(apple, now=NOW) == RECORDED
    assert extract_recording_time(id3, now=NOW) == datetime(2026, 9, 10, tzinfo=UTC)


@pytest.mark.parametrize(
    "placeholder", ["1904-01-01T00:00:00.000000Z", "1970-01-01T00:00:00Z", "1999-12-31"]
)
def test_epoch_placeholders_are_ignored(placeholder: str) -> None:
    assert extract_recording_time({"creation_time": placeholder}, now=NOW) is None


def test_future_dates_are_ignored_but_clock_skew_is_tolerated() -> None:
    far = (NOW + timedelta(days=3)).isoformat()
    near = (NOW + timedelta(hours=2)).isoformat()

    assert extract_recording_time({"creation_time": far}, now=NOW) is None
    assert extract_recording_time({"creation_time": near}, now=NOW) == NOW + timedelta(hours=2)


def test_falls_through_to_the_next_tag_when_the_first_is_bad() -> None:
    tags = {"creation_time": "1970-01-01T00:00:00Z", "date": "2026-09-10"}

    assert extract_recording_time(tags, now=NOW) == datetime(2026, 9, 10, tzinfo=UTC)


def test_no_tags_means_no_date() -> None:
    assert extract_recording_time({}, now=NOW) is None
    assert extract_recording_time({"encoder": "Lavf61"}, now=NOW) is None


# -- file_modified_to_datetime ---------------------------------------------------


def test_file_modified_converts_milliseconds_since_epoch() -> None:
    milliseconds = int(RECORDED.timestamp() * 1000)

    assert file_modified_to_datetime(milliseconds, now=NOW) == RECORDED


@pytest.mark.parametrize("value", [None, 0, -5])
def test_file_modified_rejects_missing_values(value: int | None) -> None:
    assert file_modified_to_datetime(value, now=NOW) is None


def test_file_modified_rejects_implausible_dates() -> None:
    year_1980 = int(datetime(1980, 1, 1, tzinfo=UTC).timestamp() * 1000)
    next_month = int((NOW + timedelta(days=30)).timestamp() * 1000)

    assert file_modified_to_datetime(year_1980, now=NOW) is None
    assert file_modified_to_datetime(next_month, now=NOW) is None
    assert file_modified_to_datetime(10**18, now=NOW) is None  # desborda


# -- resolve_recorded_at ---------------------------------------------------------


def test_audio_metadata_has_priority() -> None:
    tags = {"creation_time": "2026-09-10T18:32:48Z"}
    file_modified = datetime(2026, 9, 11, 9, 0, tzinfo=UTC)

    assert resolve_recorded_at(tags, file_modified, UPLOADED, now=NOW) == (
        RECORDED,
        RecordedAtSource.AUDIO_METADATA,
    )


def test_file_modified_is_the_second_option() -> None:
    file_modified = datetime(2026, 9, 11, 9, 0, tzinfo=UTC)

    assert resolve_recorded_at({}, file_modified, UPLOADED, now=NOW) == (
        file_modified,
        RecordedAtSource.FILE_MODIFIED,
    )


def test_upload_time_is_the_last_resort() -> None:
    assert resolve_recorded_at({}, None, UPLOADED, now=NOW) == (UPLOADED, RecordedAtSource.UPLOAD)


def test_implausible_file_modified_falls_back_to_upload() -> None:
    ancient = datetime(1990, 5, 1, tzinfo=UTC)

    assert resolve_recorded_at({}, ancient, UPLOADED, now=NOW) == (
        UPLOADED,
        RecordedAtSource.UPLOAD,
    )


def test_naive_file_modified_is_treated_as_utc() -> None:
    naive = datetime(2026, 9, 11, 9, 0)

    recorded, source = resolve_recorded_at({}, naive, UPLOADED, now=NOW)

    assert source is RecordedAtSource.FILE_MODIFIED
    assert recorded == datetime(2026, 9, 11, 9, 0, tzinfo=UTC)
