"""Implementacion de `TranscriptionService` basada en Faster-Whisper."""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from importlib.util import find_spec
from typing import Any

from app.core.config import Settings
from app.core.exceptions import TranscriptionEngineNotAvailableError, TranscriptionError
from app.core.logging import get_logger
from app.models.media import PreparedAudio
from app.models.transcription import (
    Transcription,
    TranscriptionMetadata,
    TranscriptionSegment,
)
from app.services.hardware.cuda_runtime import CudaRuntime
from app.services.hardware.detector import HardwareDetector
from app.services.transcription.availability import probe_engine
from app.services.transcription.base import (
    ProgressCallback,
    TranscriptionOptions,
    TranscriptionProgress,
    TranscriptionService,
)
from app.services.transcription.device import DeviceSelection, resolve_device
from app.services.transcription.languages import (
    LanguageTracker,
    absorb_short_clips,
    clips_to_refine,
    dominant_language_by_clip,
    normalise_language,
    normalise_languages,
    plan_clips,
)

logger = get_logger(__name__)

#: Frecuencia de muestreo que espera Whisper.
SAMPLE_RATE = 16000
#: Pausa minima que separa dos bloques de habla, y margen alrededor de cada uno.
_VAD_MIN_SILENCE_MS = 500
_VAD_SPEECH_PAD_MS = 200
#: Bloques de refinado mas cortos que esto se unen a su vecino: sin contexto,
#: Whisper detecta mal el idioma y se inventa texto ("Thank you.").
_REFINE_MIN_SECONDS = 2.0


def load_samples(path: Any) -> Any:
    """Audio mono a 16 kHz como `float32` (el WAV normalizado ya lo es)."""
    from faster_whisper.audio import decode_audio

    return decode_audio(str(path), sampling_rate=SAMPLE_RATE)


def speech_stretches(samples: Any, *, max_seconds: float) -> list[tuple[float, float]]:
    """Bloques de habla (segundos) segun el VAD Silero que trae faster-whisper."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    chunks = get_speech_timestamps(
        samples,
        VadOptions(
            min_silence_duration_ms=_VAD_MIN_SILENCE_MS,
            speech_pad_ms=_VAD_SPEECH_PAD_MS,
            max_speech_duration_s=max_seconds,
        ),
        sampling_rate=SAMPLE_RATE,
    )
    return [(chunk["start"] / SAMPLE_RATE, chunk["end"] / SAMPLE_RATE) for chunk in chunks]


class FasterWhisperTranscriptionService(TranscriptionService):
    """Motor de transcripcion sobre `faster-whisper` (CTranslate2).

    El modelo se carga de forma perezosa y se reutiliza entre peticiones: cargar
    `large-v3` cuesta segundos y varios GB de VRAM. Solo hay **un** modelo
    cargado a la vez: si una peticion pide otro (`TranscriptionOptions.model`)
    se libera el anterior antes de cargar el nuevo (en una GPU de portatil no
    caben dos).

    `model.transcribe()` devuelve un generador: los segmentos solo se calculan
    al consumirlos, y es ahi donde se emite el progreso real.

    **Idiomas.** Salvo que se imponga uno, el idioma se detecta en cada ventana
    de 30 s (`multilingual=True`), restringido a los idiomas de la asignatura:
    una clase que empieza en espanol y sigue en ingles queda transcrita en los
    dos idiomas, y cada segmento guarda el suyo (ver `languages.py`).
    """

    engine_name = "faster-whisper"

    def __init__(
        self,
        settings: Settings,
        detector: HardwareDetector | None = None,
        cuda_runtime: CudaRuntime | None = None,
    ) -> None:
        self._settings = settings
        self._detector = detector or HardwareDetector(settings)
        self._cuda_runtime = cuda_runtime or CudaRuntime()
        self._model: Any | None = None
        self._loaded_name: str | None = None
        self._lock = threading.Lock()
        self._selection: DeviceSelection | None = None

    # -- Disponibilidad -----------------------------------------------------

    def is_available(self) -> bool:
        """El motor se puede cargar y, si se va a usar GPU, tiene su runtime CUDA."""
        return self.runtime_issue() is None

    def runtime_issue(self) -> str | None:
        """Explica por que no se puede transcribir.

        No basta con que el paquete este instalado: se intenta cargarlo, porque
        Windows puede bloquear sus librerias nativas (ver `availability.py`).
        """
        if find_spec("faster_whisper") is None:
            return "faster-whisper no esta instalado. Ejecuta scripts\\start.ps1."
        probe = probe_engine()
        if not probe.ok:
            return probe.detail
        if self.device_selection.device == "cuda":
            return self._cuda_runtime.ensure().detail
        return None

    @property
    def device_selection(self) -> DeviceSelection:
        if self._selection is None:
            self._selection = resolve_device(self._settings, self._detector)
        return self._selection

    @property
    def available_models(self) -> list[str]:
        """Modelos que se ofrecen en la interfaz (el configurado siempre incluido)."""
        models = list(self._settings.whisper_available_models)
        if self._settings.whisper_model not in models:
            models.insert(0, self._settings.whisper_model)
        return models

    def describe(self) -> dict[str, object]:
        selection = self.device_selection
        return {
            "engine": self.engine_name,
            "available": self.is_available(),
            "model": self._settings.whisper_model,
            "available_models": self.available_models,
            "requested_device": selection.requested_device,
            "resolved_device": selection.device,
            "compute_type": selection.compute_type,
            "gpu": selection.gpu,
            "model_loaded": self._model is not None,
            "loaded_model": self._loaded_name,
        }

    def warmup(self) -> None:
        """Fuerza la carga del modelo (util al arrancar en produccion)."""
        self._get_model()

    def release(self) -> None:
        """Descarga el modelo de la GPU (se recargara en la siguiente clase)."""
        with self._lock:
            if self._model is None:
                return
            self._model = None
            self._loaded_name = None
        import gc

        gc.collect()
        logger.info("Modelo Whisper liberado")

    # -- Transcripcion ------------------------------------------------------

    def transcribe(
        self,
        audio: PreparedAudio,
        options: TranscriptionOptions | None = None,
        progress: ProgressCallback | None = None,
    ) -> Transcription:
        opts = options or TranscriptionOptions()
        model_name = opts.model or self._settings.whisper_model
        model = self._get_model(model_name)
        selection = self.device_selection

        forced = normalise_language(opts.language) or normalise_language(
            self._settings.transcription_language
        )
        multilingual = forced is None and (
            self._settings.transcription_multilingual
            if opts.multilingual is None
            else opts.multilingual
        )
        tracker = self._tracker_for(model)
        tracker.begin(
            allowed=[] if forced else normalise_languages(opts.allowed_languages),
            min_probability=self._settings.transcription_language_switch_probability,
        )

        started_at = _utcnow()
        started = time.perf_counter()
        logger.info(
            "Transcribiendo %s (%.1f min) con %s en %s; idioma: %s",
            audio.path.name,
            audio.source_info.duration_minutes,
            model_name,
            selection.device,
            forced
            or (
                "automatico por tramo"
                + (f" ({', '.join(tracker.allowed)})" if tracker.allowed else "")
                if multilingual
                else "automatico"
            ),
        )

        try:
            if multilingual and self._vad_filter(opts):
                segments, total, detected, probability = self._transcribe_by_speech(
                    model, tracker, audio, opts, progress
                )
            else:
                raw_segments, info = model.transcribe(
                    str(audio.path),
                    task=opts.task,
                    language=forced,
                    multilingual=multilingual,
                    initial_prompt=opts.initial_prompt,
                    beam_size=opts.beam_size or self._settings.transcription_beam_size,
                    vad_filter=self._vad_filter(opts),
                    word_timestamps=False,
                )
                total = float(
                    getattr(info, "duration", 0.0) or audio.source_info.duration_seconds or 0.0
                )
                detected = getattr(info, "language", None)
                probability = getattr(info, "language_probability", None)

                def language_of() -> str | None:
                    # El generador entrega los segmentos de una ventana justo
                    # despues de detectar su idioma y antes de pasar a la siguiente.
                    if forced:
                        return forced
                    if multilingual and tracker.current:
                        return tracker.current
                    return detected

                segments = self._consume(raw_segments, total, progress, language_of)
        except TranscriptionError:
            raise
        except Exception as exc:  # pragma: no cover - depende del motor
            raise TranscriptionError("El motor de transcripcion fallo.", detail=str(exc)) from exc

        elapsed = time.perf_counter() - started
        logger.info("Transcripcion terminada: %d segmentos en %.1f s", len(segments), elapsed)

        return Transcription(
            filename=audio.source_info.path.name,
            duration_seconds=total or audio.source_info.duration_seconds,
            started_at=started_at,
            completed_at=_utcnow(),
            # El validador de `Transcription` lo sustituye por el idioma dominante
            # de los segmentos y rellena el desglose `languages`.
            detected_language=detected,
            language_probability=_clamp(probability),
            subject=opts.subject,
            lecture=opts.lecture,
            segments=segments,
            metadata=TranscriptionMetadata(
                engine=self.engine_name,
                model=model_name,
                requested_device=selection.requested_device,
                device=selection.device,
                compute_type=selection.compute_type,
                gpu_name=selection.gpu_name,
                beam_size=opts.beam_size or self._settings.transcription_beam_size,
                vad_filter=self._vad_filter(opts),
                language_hint=forced,
                multilingual=multilingual,
                allowed_languages=list(tracker.allowed),
                processing_seconds=round(elapsed, 3),
            ),
        )

    # -- Internos -----------------------------------------------------------

    def _vad_filter(self, options: TranscriptionOptions) -> bool:
        if options.vad_filter is None:
            return self._settings.transcription_vad_filter
        return options.vad_filter

    def _transcribe_by_speech(
        self,
        model: Any,
        tracker: LanguageTracker,
        audio: PreparedAudio,
        opts: TranscriptionOptions,
        progress: ProgressCallback | None,
    ) -> tuple[list[TranscriptionSegment], float, str | None, float | None]:
        """Transcripcion multilingue en dos pasadas sobre bloques de habla.

        1. Los bloques de habla del VAD se agrupan en ventanas de hasta
           `TRANSCRIPTION_LANGUAGE_WINDOW_SECONDS` que empiezan y acaban en una
           pausa; cada ventana detecta su idioma y se transcribe en el. Cuesta
           lo mismo que la transcripcion clasica.
        2. Whisper escribe una ventana en UN idioma: si mezcla dos, la parte
           minoritaria sale traducida o desaparece. Las ventanas junto a un
           cambio de idioma se vuelven a transcribir bloque de habla a bloque
           de habla y sus segmentos sustituyen a los de la primera pasada. Solo
           se repiten esas ventanas: una clase en un solo idioma no paga nada.
        """
        settings = self._settings
        samples = load_samples(audio.path)
        total = float(len(samples)) / SAMPLE_RATE or audio.source_info.duration_seconds
        window = settings.transcription_language_window_seconds
        speech = speech_stretches(samples, max_seconds=window)
        clips = plan_clips(speech, max_seconds=window)
        if not clips:
            logger.info("El VAD no encontro habla en la grabacion")
            return [], total, None, None

        segments, detected, probability = self._run_clips(
            model, tracker, samples, clips, opts, total, progress
        )
        languages = dominant_language_by_clip(
            [(s.start, s.end, s.detected_language) for s in segments], clips
        )
        refine = clips_to_refine(languages) if settings.transcription_language_refine else []
        logger.info(
            "Idioma por ventana: %d ventanas (%s); %d junto a un cambio de idioma",
            len(clips),
            ", ".join(
                f"{code}={languages.count(code)}" for code in sorted({c for c in languages if c})
            ),
            len(refine),
        )

        replaced: list[tuple[float, float]] = []
        sub_clips: list[tuple[float, float]] = []
        for index in refine:
            start, end = clips[index]
            inside = [(s, e) for s, e in speech if start <= (s + e) / 2 <= end]
            # Sin agrupar: dos frases cortas en idiomas distintos no deben
            # acabar en el mismo bloque.
            pieces = absorb_short_clips(
                plan_clips(inside, max_seconds=0), min_seconds=_REFINE_MIN_SECONDS
            )
            if len(pieces) > 1:
                replaced.append((start, end))
                sub_clips.extend(pieces)

        if sub_clips:
            # Arranca con el idioma de la ventana previa a la primera refinada.
            first = refine[0]
            tracker.current = next(
                (languages[i] for i in range(first - 1, -1, -1) if languages[i]), None
            )
            refined, _, _ = self._run_clips(
                model, tracker, samples, sub_clips, opts, total, progress=None
            )
            kept = [
                segment
                for segment in segments
                if not any(s <= (segment.start + segment.end) / 2 <= e for s, e in replaced)
            ]
            added = [
                segment
                for segment in refined
                if any(s <= (segment.start + segment.end) / 2 <= e for s, e in replaced)
            ]
            logger.info(
                "Refinado de idioma: %d ventanas en %d bloques (%d -> %d segmentos)",
                len(replaced),
                len(sub_clips),
                len(segments) - len(kept),
                len(added),
            )
            segments = sorted([*kept, *added], key=lambda segment: (segment.start, segment.end))

        for index, segment in enumerate(segments):
            segment.index = index
        return segments, total, detected, probability

    def _run_clips(
        self,
        model: Any,
        tracker: LanguageTracker,
        samples: Any,
        clips: list[tuple[float, float]],
        opts: TranscriptionOptions,
        total: float,
        progress: ProgressCallback | None,
    ) -> tuple[list[TranscriptionSegment], str | None, float | None]:
        """Transcribe solo las ventanas dadas, detectando el idioma de cada una."""
        raw_segments, info = model.transcribe(
            samples,
            task=opts.task,
            language=None,
            multilingual=True,
            initial_prompt=opts.initial_prompt,
            beam_size=opts.beam_size or self._settings.transcription_beam_size,
            vad_filter=False,
            clip_timestamps=[round(value, 3) for clip in clips for value in clip],
            word_timestamps=False,
        )
        detected = getattr(info, "language", None)
        segments = self._consume(raw_segments, total, progress, lambda: tracker.current or detected)
        return segments, detected, getattr(info, "language_probability", None)

    @staticmethod
    def _tracker_for(model: Any) -> LanguageTracker:
        """Envuelve (una vez por modelo cargado) el modelo de CTranslate2.

        Si el objeto no admite el reemplazo, el rastreador queda suelto: no
        restringe nada y los segmentos toman el idioma detectado al principio.
        """
        inner = getattr(model, "model", None)
        if isinstance(inner, LanguageTracker):
            return inner
        tracker = LanguageTracker(inner)
        try:
            model.model = tracker
        except (AttributeError, TypeError):  # pragma: no cover - defensivo
            logger.warning("No se pudo seguir el idioma por tramo del modelo cargado")
        return tracker

    def _consume(
        self,
        raw_segments: Any,
        total_seconds: float,
        progress: ProgressCallback | None,
        language_of: Callable[[], str | None] | None = None,
    ) -> list[TranscriptionSegment]:
        """Consume el generador de segmentos emitiendo progreso real.

        `segment.end` indica hasta que punto del audio se ha llegado, asi que
        el avance es medible sin inventarse nada. `language_of` da el idioma
        vigente en el momento de recibir cada segmento.
        """
        segments: list[TranscriptionSegment] = []
        for index, raw in enumerate(raw_segments):
            segment = self._to_segment(index, raw)
            if language_of is not None:
                segment.detected_language = language_of()
            segments.append(segment)
            if progress is not None:
                self._notify(
                    progress,
                    TranscriptionProgress(
                        processed_seconds=segment.end,
                        total_seconds=total_seconds or None,
                        segments=len(segments),
                    ),
                )
        return segments

    @staticmethod
    def _notify(progress: ProgressCallback, update: TranscriptionProgress) -> None:
        """Un fallo notificando el progreso nunca debe tumbar la transcripcion."""
        try:
            progress(update)
        except Exception:  # pragma: no cover - defensivo
            logger.warning("Fallo al notificar el progreso de la transcripcion", exc_info=True)

    def _get_model(self, name: str | None = None) -> Any:
        wanted = name or self._settings.whisper_model
        if self._model is not None and self._loaded_name == wanted:
            return self._model

        with self._lock:
            if self._model is not None and self._loaded_name == wanted:  # pragma: no cover
                return self._model
            if self._model is not None:
                # Otro modelo: se libera antes de cargar el nuevo (VRAM).
                logger.info(
                    "Sustituyendo el modelo Whisper '%s' por '%s'", self._loaded_name, wanted
                )
                self._model = None
                self._loaded_name = None
                import gc

                gc.collect()

            selection = self.device_selection
            # Fallar aqui, con un mensaje accionable, y no en el primer
            # `encode()` de una clase de dos horas.
            if selection.device == "cuda":
                runtime = self._cuda_runtime.ensure()
                if not runtime.ready:
                    raise TranscriptionEngineNotAvailableError(
                        "No se puede transcribir en GPU: falta el runtime CUDA.",
                        detail=runtime.detail,
                    )

            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                # Puede estar instalado y aun asi no cargarse (el sistema
                # bloquea sus librerias nativas): el sondeo lo distingue.
                probe = probe_engine(refresh=True)
                raise TranscriptionEngineNotAvailableError(
                    "No se puede cargar el motor de transcripcion.",
                    detail=probe.detail or str(exc),
                ) from exc
            logger.info(
                "Cargando modelo Whisper '%s' en %s (%s)",
                wanted,
                selection.device,
                selection.compute_type,
            )
            try:
                self._model = WhisperModel(
                    wanted,
                    device=selection.device,
                    compute_type=selection.compute_type,
                    download_root=(
                        str(self._settings.whisper_download_root)
                        if self._settings.whisper_download_root
                        else None
                    ),
                )
            except Exception as exc:
                raise TranscriptionEngineNotAvailableError(
                    f"No se pudo cargar el modelo de Whisper '{wanted}'.", detail=str(exc)
                ) from exc
            self._loaded_name = wanted

        return self._model

    @staticmethod
    def _to_segment(index: int, raw: Any) -> TranscriptionSegment:
        return TranscriptionSegment(
            index=index,
            start=float(getattr(raw, "start", 0.0) or 0.0),
            end=float(getattr(raw, "end", 0.0) or 0.0),
            text=(getattr(raw, "text", "") or "").strip(),
            confidence=_logprob_to_confidence(getattr(raw, "avg_logprob", None)),
            no_speech_probability=_clamp(getattr(raw, "no_speech_prob", None)),
        )


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _clamp(value: Any) -> float | None:
    try:
        return min(1.0, max(0.0, float(value)))
    except (TypeError, ValueError):
        return None


def _logprob_to_confidence(avg_logprob: Any) -> float | None:
    """Convierte el `avg_logprob` de Whisper en una confianza aproximada 0-1."""
    try:
        return min(1.0, max(0.0, math.exp(float(avg_logprob))))
    except (TypeError, ValueError, OverflowError):
        return None
