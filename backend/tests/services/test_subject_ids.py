"""Tests de identificadores y vocabulario de asignatura."""

from __future__ import annotations

import pytest

from app.core.exceptions import SubjectNotFoundError
from app.services.subjects.ids import (
    normalise_vocabulary,
    slugify_subject_name,
    validate_subject_id,
)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Sistemas de Comunicación", "sistemas_de_comunicacion"),
        ("  Redes   ", "redes"),
        ("Diseño & Análisis de Algoritmos", "diseno_analisis_de_algoritmos"),
        ("Machine Learning (2026/27)", "machine_learning_2026_27"),
        ("REDES", "redes"),
        ("Redés", "redes"),
        ("Ελληνικά", "asignatura"),  # sin caracteres ascii: nombre de respaldo
        ("", "asignatura"),
        ("___", "asignatura"),
        ("con", "con_"),  # nombre reservado de Windows
        ("LPT1", "lpt1_"),
    ],
)
def test_slugify(name: str, expected: str) -> None:
    slug = slugify_subject_name(name)

    assert slug == expected
    assert validate_subject_id(slug) == slug


def test_slug_is_capped_in_length() -> None:
    slug = slugify_subject_name("a" * 200)

    assert len(slug) <= 48
    assert validate_subject_id(slug) == slug


def test_equivalent_names_share_the_same_id() -> None:
    assert slugify_subject_name("Redes") == slugify_subject_name("redés") == "redes"


@pytest.mark.parametrize("subject_id", ["redes", "machine_learning", "Redes-2026", "a"])
def test_valid_ids(subject_id: str) -> None:
    assert validate_subject_id(subject_id) == subject_id


@pytest.mark.parametrize(
    "subject_id", ["", "..", "../x", "a/b", "a\\b", ".oculto", "_privado", "con espacio", "x" * 70]
)
def test_invalid_ids_look_like_missing_subjects(subject_id: str) -> None:
    with pytest.raises(SubjectNotFoundError):
        validate_subject_id(subject_id)


def test_normalise_vocabulary_strips_comments_blanks_and_duplicates() -> None:
    lines = ["# comentario", "", "  gradient descent ", "Gradient Descent", "BGP", "bgp", "OSPF"]

    assert normalise_vocabulary(lines) == ["gradient descent", "BGP", "OSPF"]
