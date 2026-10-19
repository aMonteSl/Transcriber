"""Implementacion de `DiarizationService` sobre pyannote.audio (local).

Todo ocurre en este equipo: el modelo se descarga una vez de Hugging Face (hace
falta aceptar sus condiciones y un token) y despues se ejecuta sin red.

El audio se pasa al pipeline como forma de onda en memoria (leemos el WAV
normalizado con la biblioteca estandar), asi no dependemos de torchaudio ni de
torchcodec para decodificar.

El pipeline se carga por trabajo y se libera al terminar (`release`) para no
mantener dos modelos grandes en la VRAM de un portatil a la vez.
"""

from __future__ import annotations

import gc
import time
import wave
from collections.abc import Callable
from importlib.util import find_spec
from pathlib import Path
from typing import Any, ClassVar

import numpy as np

from app.core.config import DiarizationDevice, Settings
from app.core.exceptions import DiarizationError
from app.core.logging import get_logger
from app.models.diarization import DiarizationResult, SpeechTurn, has_overlap
from app.models.media import PreparedAudio
from app.services.diarization.base import (
    DiarizationProgress,
    DiarizationProgressCallback,
    DiarizationService,
)
from app.services.hardware.detector import HardwareDetector

logger = get_logger(__name__)

_PIP_HINT = "pip install -r requirements-diarization.txt  (dentro del venv del backend)"

#: Fabrica del pipeline: recibe (modelo, token) y devuelve un objeto invocable.
PipelineLoader = Callable[[str, str | None], Any]


class PyannoteDiarizationService(DiarizationService):
    """Diarizacion con `pyannote/speaker-diarization-*`."""

    engine_name = "pyannote"

    def __init__(
        self,
        settings: Settings,
        detector: HardwareDetector,
        *,
        pipeline_loader: PipelineLoader | None = None,
    ) -> None:
        self._settings = settings
        self._detector = detector
        self._load_pipeline = pipeline_loader or _load_pyannote_pipeline
        self._pipeline: Any | None = None
        self._device: str | None = None

    # -- Disponibilidad -----------------------------------------------------

    @property
    def installed(self) -> bool:
        return find_spec("pyannote.audio") is not None and find_spec("torch") is not None

    @property
    def token_configured(self) -> bool:
        token = self._settings.hf_token
        return token is not None and bool(token.get_secret_value().strip())

    def is_available(self) -> bool:
        return self.runtime_issue() is None

    def runtime_issue(self) -> str | None:
        if not self._settings.diarization_enabled:
            return "La diarizacion esta desactivada (DIARIZATION_ENABLED=false)."
        if not self.installed:
            return f"pyannote.audio no esta instalado. Instalalo con: {_PIP_HINT}"
        if not self.token_configured:
            return (
                "Falta HF_TOKEN en backend/.env: hace falta para descargar el modelo "
                f"'{self._settings.diarization_model}' de Hugging Face (y aceptar antes "
                "sus condiciones en la web)."
            )
        return None

    def resolve_device(self) -> str:
        """`cuda` solo si PyTorch (no CTranslate2) ve la GPU."""
        requested = self._settings.diarization_device
        if requested is DiarizationDevice.CPU:
            return "cpu"
        torch_cuda = self._detector.detect_gpu().torch_cuda_available
        if requested is DiarizationDevice.CUDA and not torch_cuda:
            logger.warning("DIARIZATION_DEVICE=cuda pero PyTorch no ve la GPU; se usara CPU.")
        return "cuda" if torch_cuda else "cpu"

    def describe(self) -> dict[str, object]:
        return {
            "engine": self.engine_name,
            "available": self.is_available(),
            "enabled": self._settings.diarization_enabled,
            "installed": self.installed,
            "token_configured": self.token_configured,
            "model": self._settings.diarization_model,
            "requested_device": self._settings.diarization_device.value,
            "resolved_device": self.resolve_device(),
            "detail": self.runtime_issue(),
        }

    # -- Diarizacion --------------------------------------------------------

    def diarize(
        self,
        audio: PreparedAudio,
        progress: DiarizationProgressCallback | None = None,
    ) -> DiarizationResult:
        issue = self.runtime_issue()
        if issue:
            raise DiarizationError("La diarizacion no esta disponible.", detail=issue)

        started = time.perf_counter()
        pipeline = self._get_pipeline()
        waveform, sample_rate = _load_waveform(audio.path)
        payload = {"waveform": _to_tensor(waveform), "sample_rate": sample_rate}

        logger.info(
            "Diarizando %s (%.1f min) con %s en %s",
            audio.path.name,
            audio.source_info.duration_minutes,
            self._settings.diarization_model,
            self._device,
        )
        try:
            output = pipeline(payload, hook=_ProgressHook(progress))
        except DiarizationError:
            raise
        except Exception as exc:
            raise DiarizationError("El motor de diarizacion fallo.", detail=str(exc)) from exc

        turns, exclusive = _to_turns(output)
        elapsed = time.perf_counter() - started
        result = DiarizationResult(
            turns=turns,
            exclusive_turns=exclusive,
            engine=self.engine_name,
            model=self._settings.diarization_model,
            device=self._device,
            processing_seconds=round(elapsed, 3),
            overlap_detected=has_overlap(turns),
        )
        logger.info(
            "Diarizacion terminada: %d turnos, %d hablantes en %.1f s%s",
            len(turns),
            len(result.speakers),
            elapsed,
            " (con solapamiento)" if result.overlap_detected else "",
        )
        return result

    def release(self) -> None:
        """Descarga el pipeline y devuelve la VRAM antes de cargar Whisper."""
        if self._pipeline is None:
            return
        self._pipeline = None
        gc.collect()
        _empty_cuda_cache()
        logger.info("Pipeline de diarizacion liberado")

    # -- Internos -----------------------------------------------------------

    def _get_pipeline(self) -> Any:
        if self._pipeline is not None:
            return self._pipeline

        token = self._settings.hf_token.get_secret_value() if self._settings.hf_token else None
        self._device = self.resolve_device()
        logger.info(
            "Cargando modelo de diarizacion '%s' en %s",
            self._settings.diarization_model,
            self._device,
        )
        try:
            pipeline = self._load_pipeline(self._settings.diarization_model, token)
        except Exception as exc:
            # El mensaje de Hugging Face puede mencionar el token: se resume.
            raise DiarizationError(
                "No se pudo cargar el modelo de diarizacion.",
                detail=_safe_detail(exc, token),
            ) from exc

        if pipeline is None:
            raise DiarizationError(
                "No se pudo cargar el modelo de diarizacion.",
                detail=(
                    "Hugging Face no devolvio ningun pipeline: comprueba que has aceptado "
                    f"las condiciones de '{self._settings.diarization_model}' con la cuenta "
                    "del token."
                ),
            )

        pipeline = _move_to_device(pipeline, self._device)
        self._pipeline = pipeline
        return pipeline


# -- Funciones auxiliares (sin estado) -----------------------------------------


def _load_pyannote_pipeline(model: str, token: str | None) -> Any:
    """Carga real; solo se importa pyannote cuando de verdad se va a usar."""
    from pyannote.audio import Pipeline

    return Pipeline.from_pretrained(model, token=token)


def _move_to_device(pipeline: Any, device: str) -> Any:
    try:
        import torch
    except ImportError:  # pragma: no cover - solo sin torch (tests)
        return pipeline
    mover = getattr(pipeline, "to", None)
    if callable(mover):
        moved = mover(torch.device(device))
        return moved if moved is not None else pipeline
    return pipeline


def _load_waveform(path: Path) -> tuple[np.ndarray, int]:
    """Lee un WAV PCM 16 bits como `(canales, muestras)` float32 en [-1, 1]."""
    with wave.open(str(path), "rb") as handle:
        channels = handle.getnchannels()
        sample_rate = handle.getframerate()
        width = handle.getsampwidth()
        frames = handle.readframes(handle.getnframes())
    if width != 2:
        raise DiarizationError(
            "El audio normalizado no es PCM de 16 bits.", detail=f"sampwidth={width}"
        )
    samples = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    # (canales, muestras): pyannote espera el canal en la primera dimension.
    samples = samples.reshape(-1, channels).T if channels > 1 else samples.reshape(1, -1)
    return np.ascontiguousarray(samples), sample_rate


def _to_tensor(waveform: np.ndarray) -> Any:
    try:
        import torch
    except ImportError:  # pragma: no cover - solo sin torch (tests)
        return waveform
    return torch.from_numpy(waveform)


def _to_turns(output: Any) -> tuple[list[SpeechTurn], list[SpeechTurn] | None]:
    """Adapta la salida de pyannote (3.x o 4.x) a turnos de habla.

    - pyannote.audio 4.x devuelve un objeto con `.speaker_diarization` y
      `.exclusive_speaker_diarization` (sin solapes).
    - pyannote.audio 3.x devuelve directamente una `Annotation`.
    """
    annotation = getattr(output, "speaker_diarization", output)
    exclusive = getattr(output, "exclusive_speaker_diarization", None)
    turns = _annotation_to_turns(annotation)
    exclusive_turns = _annotation_to_turns(exclusive) if exclusive is not None else None
    return turns, exclusive_turns


def _annotation_to_turns(annotation: Any) -> list[SpeechTurn]:
    turns: list[SpeechTurn] = []
    for segment, _track, label in annotation.itertracks(yield_label=True):
        start = float(segment.start)
        end = float(segment.end)
        if end <= start:
            continue
        turns.append(SpeechTurn(start=round(start, 3), end=round(end, 3), speaker=str(label)))
    return sorted(turns, key=lambda t: (t.start, t.end))


class _ProgressHook:
    """Traduce el hook de pyannote a un `DiarizationProgress` (0-1).

    pyannote llama `hook(step_name, artefact, file=None, total=None,
    completed=None)`. Los pasos por trozos (segmentation, embeddings) informan
    de `completed/total`; a cada paso conocido se le reserva un tramo para que
    el avance sea coherente y nunca retroceda.
    """

    _STEP_RANGES: ClassVar[dict[str, tuple[float, float]]] = {
        "segmentation": (0.0, 0.55),
        "speaker_segmentation": (0.0, 0.55),
        "embeddings": (0.55, 0.95),
        "speaker_embeddings": (0.55, 0.95),
    }

    def __init__(self, callback: DiarizationProgressCallback | None) -> None:
        self._callback = callback
        self._last = 0.0

    def __call__(
        self,
        step_name: str,
        step_artefact: Any = None,
        file: Any = None,
        total: int | None = None,
        completed: int | None = None,
    ) -> None:
        if self._callback is None:
            return
        ratio = self._last
        if total:
            start, end = self._STEP_RANGES.get(step_name, (self._last, 0.95))
            ratio = start + (end - start) * min(1.0, max(0.0, (completed or 0) / total))
        ratio = max(self._last, min(1.0, ratio))
        self._last = ratio
        try:
            self._callback(DiarizationProgress(ratio=ratio, step=step_name))
        except Exception:  # pragma: no cover - defensivo
            logger.warning("Fallo al notificar el progreso de la diarizacion", exc_info=True)


def _empty_cuda_cache() -> None:
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:  # pragma: no cover - sin torch o sin GPU
        return


def _safe_detail(exc: Exception, token: str | None) -> str:
    """Detalle del error sin que el token pueda colarse en logs o respuestas."""
    text = str(exc) or type(exc).__name__
    if token:
        text = text.replace(token, "***")
    return text[:500]
