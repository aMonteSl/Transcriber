"""Biblioteca: transcripciones completadas y persistidas."""

from app.services.library.repository import (
    FileSystemTranscriptionRepository,
    TranscriptionRepository,
)

__all__ = ["FileSystemTranscriptionRepository", "TranscriptionRepository"]
