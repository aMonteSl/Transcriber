"""Configuracion centralizada de la aplicacion.

Todos los parametros globales (rutas, puertos, modelo de Whisper, dispositivo
de inferencia, limites de subida, CORS...) se resuelven aqui y en ningun otro
sitio. El resto del codigo debe obtenerlos siempre mediante `get_settings()`.
"""

from __future__ import annotations

import json
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, SecretStr, computed_field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# backend/app/core/config.py -> backend/app/core -> backend/app -> backend -> raiz
BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent


class AppEnv(StrEnum):
    """Entorno de ejecucion."""

    DEVELOPMENT = "development"
    PRODUCTION = "production"
    TEST = "test"


class TranscriptionDevice(StrEnum):
    """Dispositivo de inferencia para el motor de transcripcion."""

    CUDA = "cuda"
    CPU = "cpu"
    AUTO = "auto"


class DiarizationDevice(StrEnum):
    """Dispositivo para pyannote (PyTorch), independiente del de Whisper."""

    CUDA = "cuda"
    CPU = "cpu"
    AUTO = "auto"


class ComputeType(StrEnum):
    """Precision numerica usada por CTranslate2 / Faster-Whisper."""

    FLOAT16 = "float16"
    FLOAT32 = "float32"
    INT8 = "int8"
    INT8_FLOAT16 = "int8_float16"


class Settings(BaseSettings):
    """Configuracion de Class Transcriber leida de variables de entorno / .env."""

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # -- Aplicacion ---------------------------------------------------------
    app_name: str = "class-transcriber"
    app_env: AppEnv = AppEnv.DEVELOPMENT
    log_level: str = "INFO"

    # -- API ----------------------------------------------------------------
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    api_v1_prefix: str = "/api/v1"
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    # -- Rutas de datos -----------------------------------------------------
    data_dir: Path = PROJECT_ROOT / "data"
    audio_dir: Path = PROJECT_ROOT / "data" / "audio"
    transcripts_dir: Path = PROJECT_ROOT / "data" / "transcripts"
    temp_dir: Path = PROJECT_ROOT / "data" / "temp"
    subjects_dir: Path = PROJECT_ROOT / "subjects"
    # Papelera recuperable: lo que se borra desde la aplicacion se mueve aqui.
    trash_dir: Path = PROJECT_ROOT / "data" / "trash"

    # -- Subida de archivos -------------------------------------------------
    max_upload_size_mb: int = 2048
    allowed_extensions: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [".mp3", ".wav", ".m4a", ".mp4", ".ogg"]
    )

    # -- Audio / FFmpeg -----------------------------------------------------
    ffmpeg_binary: str = "ffmpeg"
    ffprobe_binary: str = "ffprobe"
    ffmpeg_timeout_seconds: int = 3600
    target_sample_rate: int = 16_000
    target_channels: int = 1

    # -- Transcripcion ------------------------------------------------------
    whisper_model: str = "large-v3"
    transcription_device: TranscriptionDevice = TranscriptionDevice.AUTO
    transcription_compute_type: ComputeType = ComputeType.FLOAT16
    transcription_cpu_compute_type: ComputeType = ComputeType.INT8
    transcription_beam_size: int = 5
    transcription_vad_filter: bool = True
    # Vacio => deteccion automatica de idioma (clases mezcladas ES/EN).
    # Un codigo (`es`) impone ese idioma a TODAS las clases.
    transcription_language: str | None = None
    # Detectar el idioma en cada ventana de 30 s (audio que cambia de idioma).
    # Si es False, se detecta una vez con el principio del audio.
    transcription_multilingual: bool = True
    # Probabilidad minima para cambiar de idioma respecto a la ventana anterior
    # (evita que una palabra suelta en otro idioma cambie 30 s de texto).
    transcription_language_switch_probability: float = Field(default=0.6, ge=0.0, le=1.0)
    # Ventanas de deteccion: bloques de habla (VAD) agrupados hasta estos segundos.
    transcription_language_window_seconds: float = Field(default=30.0, gt=0.0, le=30.0)
    # Junto a un cambio de idioma, volver a transcribir la ventana bloque de habla
    # a bloque de habla: recupera lo que Whisper descarta de una ventana que
    # mezcla dos idiomas.
    transcription_language_refine: bool = True
    whisper_download_root: Path | None = None

    # Mantener el modelo de Whisper residente entre trabajos (ahorra la carga
    # de ~10 s por clase a cambio de ~3 GB de VRAM ocupados en reposo).
    whisper_keep_loaded: bool = True
    # Modelos que la interfaz ofrece al transcribir (se descargan al primer uso).
    whisper_available_models: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "tiny",
            "base",
            "small",
            "medium",
            "large-v2",
            "large-v3",
            "distil-large-v3",
        ]
    )

    # -- Operaciones de audio ------------------------------------------------
    # Trabajos de FFmpeg (dividir, unir, recortar, mejorar) simultaneos y en cola.
    audio_edit_max_concurrent: int = Field(default=1, ge=1)
    audio_edit_max_queued: int = Field(default=4, ge=1)
    # Descargas convertidas en streaming simultaneas.
    audio_stream_max_concurrent: int = Field(default=3, ge=1)
    # Tramo minimo (s) y numero maximo de partes al dividir/recortar.
    audio_min_part_seconds: float = Field(default=1.0, gt=0.0)
    audio_max_parts: int = Field(default=20, ge=2)
    audio_max_merge_sources: int = Field(default=10, ge=2)
    # Cubos de la forma de onda que se calcula y cachea por grabacion.
    waveform_buckets: int = Field(default=2000, ge=100, le=20_000)
    download_default_bitrate: str = "160k"

    # -- Diarizacion de hablantes (opcional) ---------------------------------
    # Requiere `pip install -r requirements-diarization.txt`, aceptar las
    # condiciones del modelo en Hugging Face y un token para la descarga
    # inicial. El token es un secreto: nunca se registra ni se expone.
    hf_token: SecretStr | None = None
    diarization_enabled: bool = True
    diarization_model: str = "pyannote/speaker-diarization-community-1"
    diarization_device: DiarizationDevice = DiarizationDevice.AUTO
    # Umbrales del hablante dominante (fraccion del tiempo total de habla).
    dominant_speaker_min_share: float = Field(default=0.5, ge=0.0, le=1.0)
    dominant_speaker_min_margin: float = Field(default=0.2, ge=0.0, le=1.0)
    # Distancia maxima (s) entre un segmento de Whisper sin solape y el turno
    # de habla mas cercano para asignarle ese hablante.
    speaker_assignment_tolerance_seconds: float = Field(default=0.5, ge=0.0)
    # Valor por defecto de "priorizar solo la voz principal" en la interfaz.
    professor_only_default: bool = True

    # -- Chat sobre la transcripcion (opcional) ------------------------------
    # Un modelo de lenguaje LOCAL servido por Ollama responde preguntas sobre
    # la clase. Nada sale del equipo. Requiere tener Ollama arrancado y el
    # modelo descargado (`ollama pull <CHAT_MODEL>`).
    chat_enabled: bool = True
    ollama_base_url: str = "http://127.0.0.1:11434"
    # qwen3.5:9b es el mas preciso de los probados en una GPU de 8 GB; gemma3:4b
    # responde 3-4 veces mas rapido pero rellena e inventa mas en las listas.
    chat_model: str = "qwen3.5:9b"
    # Modo de razonamiento de los modelos que lo tienen. Desactivado: con una
    # clase entera en el contexto gasta la respuesta en pensar.
    chat_think: bool = False
    # Ventana de contexto MAXIMA que se pide a Ollama (tokens). Para cada clase
    # se usa la mas pequena en la que cabe entera (8k, 16k, 32k, 64k...), porque
    # el contexto cuesta VRAM. 65536 ~ 4 horas de clase; lo que no quepa ni asi
    # se resume por tramos (ver services/chat/service.py).
    chat_context_tokens: int = Field(default=65_536, ge=2048)
    chat_max_response_tokens: int = Field(default=1536, ge=128)
    chat_temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    # Mensajes anteriores de la conversacion que se reenvian al modelo.
    chat_history_messages: int = Field(default=8, ge=0)
    # Tiempo que Ollama mantiene el modelo en memoria tras responder.
    chat_keep_alive: str = "10m"
    # Espera maxima entre fragmentos de la respuesta (cargar el modelo y leer
    # una clase larga en CPU puede tardar minutos).
    chat_request_timeout_seconds: float = Field(default=600.0, gt=0.0)

    # -- Deteccion de hardware ----------------------------------------------
    # nvidia-smi solo se usa para obtener el NOMBRE de la GPU; su ausencia
    # jamas impide transcribir (ver services/hardware/detector.py).
    nvidia_smi_binary: str = "nvidia-smi"
    gpu_detection_timeout_seconds: float = 5.0

    # -- Politica de datos ---------------------------------------------------
    # Conservar la grabacion original en data/audio/<job_id>/ al terminar bien.
    # Los temporales se borran siempre; un job fallido no deja nada.
    keep_original_audio: bool = True
    # Dias que una entrada permanece en la papelera antes de purgarse en el
    # arranque. 0 = nunca se purga automaticamente (solo vaciando a mano).
    trash_retention_days: int = Field(default=30, ge=0)

    # -- Limpiador de marcas invisibles --------------------------------------
    # Apartado independiente: el documento se procesa en memoria y no se
    # guarda, asi que el unico coste es la RAM del proceso mientras dura la
    # peticion. De ahi que el limite sea mucho menor que el de las grabaciones.
    sanitize_max_size_mb: int = Field(default=25, ge=1)
    # Defensas contra un ZIP preparado para agotar la memoria (los .docx,
    # .odt y .pptx son ZIP): partes internas y tamano ya descomprimido.
    sanitize_max_zip_entries: int = Field(default=2000, ge=1)
    sanitize_max_expanded_mb: int = Field(default=200, ge=1)

    # -- Comprobaciones y limpieza de arranque ------------------------------
    check_ffmpeg_on_startup: bool = True
    # Al arrancar se borran los temporales y los restos de jobs incompletos de
    # ejecuciones anteriores (el registro de jobs vive en memoria).
    cleanup_on_startup: bool = True

    @field_validator(
        "cors_origins", "allowed_extensions", "whisper_available_models", mode="before"
    )
    @classmethod
    def _split_csv(cls, value: object) -> object:
        """Acepta listas como CSV en el `.env` (`a,b`) ademas de como JSON.

        `NoDecode` desactiva el parseo JSON automatico de pydantic-settings para
        que este validador reciba la cadena original.
        """
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("["):
                return json.loads(text)
            return [item.strip() for item in text.split(",") if item.strip()]
        return value

    @field_validator("allowed_extensions")
    @classmethod
    def _normalise_extensions(cls, value: list[str]) -> list[str]:
        return [ext if ext.startswith(".") else f".{ext}" for ext in (e.lower() for e in value)]

    @field_validator("ollama_base_url")
    @classmethod
    def _strip_base_url(cls, value: str) -> str:
        return value.strip().rstrip("/")

    @field_validator("transcription_language", mode="before")
    @classmethod
    def _empty_language_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @computed_field  # type: ignore[prop-decorator]
    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_development(self) -> bool:
        return self.app_env is AppEnv.DEVELOPMENT

    @property
    def managed_directories(self) -> tuple[Path, ...]:
        """Directorios que la aplicacion crea al arrancar si no existen."""
        return (
            self.data_dir,
            self.audio_dir,
            self.transcripts_dir,
            self.temp_dir,
            self.subjects_dir,
            self.trash_dir,
        )

    def ensure_directories(self) -> None:
        """Crea los directorios de trabajo necesarios (idempotente)."""
        for directory in self.managed_directories:
            directory.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Devuelve la configuracion (cacheada) de la aplicacion."""
    return Settings()
