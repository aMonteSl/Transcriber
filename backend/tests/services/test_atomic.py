"""Tests de la escritura atomica del resultado."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.exceptions import StorageError
from app.services.storage import atomic
from app.services.storage.atomic import write_text_atomic


def test_writes_the_full_content(tmp_path: Path) -> None:
    target = tmp_path / "abc123.json"

    write_text_atomic(target, json.dumps({"id": "abc123"}))

    assert json.loads(target.read_text(encoding="utf-8")) == {"id": "abc123"}


def test_creates_missing_directories(tmp_path: Path) -> None:
    target = tmp_path / "transcripts" / "abc123.json"

    write_text_atomic(target, "{}")

    assert target.exists()


def test_leaves_no_temporary_behind(tmp_path: Path) -> None:
    target = tmp_path / "abc123.json"

    write_text_atomic(target, "{}")

    assert list(tmp_path.iterdir()) == [target]


def test_overwrites_atomically(tmp_path: Path) -> None:
    target = tmp_path / "abc123.json"
    write_text_atomic(target, '{"version": 1}')

    write_text_atomic(target, '{"version": 2}')

    assert json.loads(target.read_text(encoding="utf-8"))["version"] == 2


def test_a_crash_before_rename_leaves_the_previous_file_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si el proceso muere antes del rename, el archivo anterior sigue valido."""
    target = tmp_path / "abc123.json"
    write_text_atomic(target, '{"version": 1}')

    def _die(*_args: object, **_kwargs: object) -> None:
        raise OSError("el proceso muere justo antes del rename")

    monkeypatch.setattr(atomic.os, "replace", _die)

    with pytest.raises(StorageError):
        write_text_atomic(target, '{"version": 2}')

    # El contenido antiguo sigue intacto y no queda ningun .tmp suelto.
    assert json.loads(target.read_text(encoding="utf-8"))["version"] == 1
    assert list(tmp_path.iterdir()) == [target]


def test_the_final_file_never_appears_half_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un fallo a mitad de escritura no debe crear el archivo final."""
    target = tmp_path / "abc123.json"
    original_replace = atomic.os.replace
    seen: list[bool] = []

    def _check_then_replace(src: object, dst: object) -> None:
        # En el momento del rename, el destino todavia no existe: nunca hubo un
        # JSON parcial con nombre definitivo.
        seen.append(target.exists())
        original_replace(src, dst)  # type: ignore[arg-type]

    monkeypatch.setattr(atomic.os, "replace", _check_then_replace)

    write_text_atomic(target, '{"segments": []}')

    assert seen == [False]
    assert target.exists()
