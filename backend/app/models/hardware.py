"""Modelos de dominio de la deteccion de hardware."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class GpuInfo(BaseModel):
    """Informacion de la GPU disponible para los motores de inferencia.

    Hay dos runtimes independientes y se detectan por separado:

    - `available`: CTranslate2 (Faster-Whisper) ve una GPU CUDA.
    - `torch_cuda_available`: PyTorch (pyannote) ve una GPU CUDA. Que uno
      funcione no implica que el otro este bien configurado.

    `name` es informativo y puede ser `None` aunque haya GPU.
    """

    model_config = ConfigDict(frozen=True)

    available: bool = False
    name: str | None = None
    device_count: int = Field(default=0, ge=0)
    #: De donde salio el nombre: "nvidia-smi", "torch", "ctranslate2", None.
    source: str | None = None

    torch_installed: bool = False
    torch_cuda_available: bool = False
    torch_version: str | None = None

    @property
    def display_name(self) -> str:
        """Nombre legible, con respaldo cuando no se pudo averiguar."""
        if self.name:
            return self.name
        return "GPU NVIDIA" if self.available or self.torch_cuda_available else "CPU"
