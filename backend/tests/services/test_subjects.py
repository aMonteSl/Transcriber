"""Tests del repositorio de asignaturas."""

from __future__ import annotations

import pytest
import yaml

from app.core.config import Settings
from app.core.exceptions import SubjectAlreadyExistsError, SubjectNotFoundError
from app.services.subjects.repository import SubjectRepository


@pytest.fixture
def repository(settings: Settings) -> SubjectRepository:
    return SubjectRepository(settings)


def test_lists_available_subjects(repository: SubjectRepository) -> None:
    assert repository.list_ids() == ["test_subject"]


def test_loads_vocabulary_ignoring_comments(repository: SubjectRepository) -> None:
    profile = repository.get("test_subject")

    assert profile.vocabulary == ["gradient descent", "backpropagation", "BGP"]
    assert profile.languages == ["es", "en"]


def test_initial_prompt_contains_technical_terms(repository: SubjectRepository) -> None:
    prompt = repository.get("test_subject").initial_prompt

    assert prompt is not None
    assert "gradient descent" in prompt


def test_missing_subject_raises(repository: SubjectRepository) -> None:
    with pytest.raises(SubjectNotFoundError):
        repository.get("no_existe")


@pytest.mark.parametrize("subject_id", ["../secretos", "..", "sub/dir", ".oculto"])
def test_rejects_path_traversal(repository: SubjectRepository, subject_id: str) -> None:
    with pytest.raises(SubjectNotFoundError):
        repository.get(subject_id)


def test_find_returns_none_for_unknown_subject(repository: SubjectRepository) -> None:
    assert repository.find("no_existe") is None
    assert repository.find(None) is None


# -- Escritura ---------------------------------------------------------------


def test_create_writes_config_and_vocabulary(
    repository: SubjectRepository, settings: Settings
) -> None:
    profile = repository.create(
        name="  Sistemas de Comunicación ",
        description="  Señales y sistemas ",
        vocabulary=["OFDM", "", "# nota", "ofdm", " QAM "],
    )

    assert profile.id == "sistemas_de_comunicacion"
    assert profile.name == "Sistemas de Comunicación"
    assert profile.description == "Señales y sistemas"
    assert profile.vocabulary == ["OFDM", "QAM"]
    assert profile.languages == ["es", "en"]
    directory = settings.subjects_dir / "sistemas_de_comunicacion"
    config = yaml.safe_load((directory / "config.yaml").read_text(encoding="utf-8"))
    assert config == {
        "name": "Sistemas de Comunicación",
        "description": "Señales y sistemas",
        "languages": ["es", "en"],
    }
    assert "OFDM\nQAM\n" in (directory / "vocabulary.txt").read_text(encoding="utf-8")
    assert not list(directory.glob("*.tmp"))
    assert repository.list_ids() == ["sistemas_de_comunicacion", "test_subject"]


def test_create_rejects_equivalent_names(repository: SubjectRepository) -> None:
    repository.create(name="Redes")

    with pytest.raises(SubjectAlreadyExistsError):
        repository.create(name="  redés ")

    assert repository.list_ids() == ["redes", "test_subject"]


def test_create_rejects_blank_names(repository: SubjectRepository) -> None:
    with pytest.raises(ValueError):
        repository.create(name="   ")
    assert repository.list_ids() == ["test_subject"]


def test_create_accepts_custom_languages(repository: SubjectRepository) -> None:
    assert repository.create(name="English only", languages=["en"]).languages == ["en"]


def test_update_is_partial_and_keeps_unknown_keys(
    repository: SubjectRepository, settings: Settings
) -> None:
    config = settings.subjects_dir / "test_subject" / "config.yaml"
    config.write_text(
        "name: Asignatura de test\nwhisper_model: medium\nlanguages: [es]\n", encoding="utf-8"
    )

    profile = repository.update("test_subject", name="Asignatura renombrada")

    assert profile.name == "Asignatura renombrada"
    assert profile.whisper_model == "medium"  # no se ha perdido al reescribir
    assert profile.languages == ["es"]
    assert profile.vocabulary == ["gradient descent", "backpropagation", "BGP"]


def test_update_description_none_removes_it(repository: SubjectRepository) -> None:
    assert repository.update("test_subject", description=" Temporal ").description == "Temporal"
    assert repository.update("test_subject", description=None).description is None
    assert repository.update("test_subject", description="   ").description is None


def test_update_vocabulary_rewrites_the_file(
    repository: SubjectRepository, settings: Settings
) -> None:
    profile = repository.update("test_subject", vocabulary=["TCP", "tcp", " UDP "])

    assert profile.vocabulary == ["TCP", "UDP"]
    text = (settings.subjects_dir / "test_subject" / "vocabulary.txt").read_text(encoding="utf-8")
    assert "backpropagation" not in text


def test_update_rejects_blank_names(repository: SubjectRepository) -> None:
    with pytest.raises(ValueError):
        repository.update("test_subject", name=" ")
    assert repository.get("test_subject").name == "Asignatura de test"


def test_update_missing_subject_raises(repository: SubjectRepository) -> None:
    with pytest.raises(SubjectNotFoundError):
        repository.update("no_existe", name="x")


def test_exists_and_directory(repository: SubjectRepository, settings: Settings) -> None:
    assert repository.exists("test_subject") is True
    assert repository.exists("no_existe") is False
    assert repository.exists("../x") is False
    assert repository.directory("nueva") == settings.subjects_dir / "nueva"
    with pytest.raises(SubjectNotFoundError):
        repository.directory("a/b")


def test_list_ids_skips_folders_that_are_not_valid_ids(
    repository: SubjectRepository, settings: Settings
) -> None:
    (settings.subjects_dir / "Mis apuntes").mkdir()
    (settings.subjects_dir / "_privado").mkdir()
    (settings.subjects_dir / ".oculto").mkdir()

    assert repository.list_ids() == ["test_subject"]
    assert [p.id for p in repository.list_profiles()] == ["test_subject"]
