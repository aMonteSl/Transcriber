"""Fixtures compartidas por los tests de la API."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.container import ServiceContainer
from tests.services.test_library_repository import make_transcription


@pytest.fixture
def library(client: TestClient) -> ServiceContainer:
    """Dos clases persistidas (una con audio) y ninguna en memoria."""
    container: ServiceContainer = client.app.state.container  # type: ignore[attr-defined]
    repository = container.transcription_repository
    base = datetime(2026, 9, 9, 9, 0, tzinfo=UTC)
    repository.save(
        make_transcription("older1", title="OSPF y BGP", created_at=base, subject="redes")
    )
    repository.save(make_transcription("newer1", created_at=base + timedelta(days=1)))

    job = container.storage_paths.create_job_dirs("newer1")
    (job.audio_dir / "original.m4a").write_bytes(b"\x00\x01\x02\x03" * 2500)  # 10 000 bytes
    return container
