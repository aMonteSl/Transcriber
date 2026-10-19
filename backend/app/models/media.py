"""Modelos de dominio relacionados con el archivo multimedia de entrada."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class MediaInfo(BaseModel):
    """Informacion tecnica de un archivo de audio/video obtenida con ffprobe."""

    model_config = ConfigDict(frozen=True)

    path: Path
    duration_seconds: float = Field(ge=0.0)
    sample_rate: int | None = None
    channels: int | None = None
    codec: str | None = None
    #: Perfil del codec (p. ej. `LC` en AAC): dos AAC con perfiles distintos no
    #: se pueden unir sin recodificar.
    profile: str | None = None
    format_name: str | None = None
    size_bytes: int = Field(default=0, ge=0)
    has_audio_stream: bool = True
    #: Metadatos del contenedor/pista (claves en minusculas): `creation_time`,
    #: `date`, `encoder`... De aqui sale la fecha real de la clase.
    tags: dict[str, str] = Field(default_factory=dict)

    @property
    def duration_minutes(self) -> float:
        return self.duration_seconds / 60.0


class PreparedAudio(BaseModel):
    """Audio ya normalizado y listo para el motor de transcripcion."""

    model_config = ConfigDict(frozen=True)

    path: Path
    source_info: MediaInfo
    sample_rate: int
    channels: int
    # True si `path` es un archivo temporal que debe limpiarse tras usarlo.
    is_temporary: bool = True


class Waveform(BaseModel):
    """Forma de onda resumida de una grabacion (picos 0-1 por cubo)."""

    model_config = ConfigDict(frozen=True)

    buckets: int = Field(ge=0)
    duration: float = Field(ge=0.0, description="Segundos de audio decodificados.")
    sample_rate: int = Field(default=4000, gt=0)
    peaks: list[float] = Field(default_factory=list)
