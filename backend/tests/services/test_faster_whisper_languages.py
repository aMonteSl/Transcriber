"""Tests del idioma por tramo en `FasterWhisperTranscriptionService`.

No carga Whisper. Un modelo falso imita el contrato de `faster-whisper`:

- `transcribe` devuelve un generador que, por cada ventana, detecta el idioma
  a traves de `model.model.detect_language` y entrega sus segmentos antes de
  pasar a la siguiente;
- igual que el Whisper real, una ventana se escribe en UN idioma: lo que se
  dice en el otro idioma se pierde.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from app.core.config import Settings
from app.models.hardware import GpuInfo
from app.models.media import MediaInfo, PreparedAudio
from app.services.transcription import faster_whisper_service as service_module
from app.services.transcription.base import TranscriptionOptions
from app.services.transcription.device import DeviceSelection
from app.services.transcription.faster_whisper_service import FasterWhisperTranscriptionService
from app.services.transcription.languages import LanguageTracker


@dataclass
class RawSegment:
    start: float
    end: float
    text: str
    avg_logprob: float = -0.1
    no_speech_prob: float = 0.01


@dataclass
class Info:
    language: str | None
    language_probability: float
    duration: float


@dataclass(frozen=True)
class Utterance:
    start: float
    end: float
    language: str
    text: str

    @property
    def middle(self) -> float:
        return (self.start + self.end) / 2


class FakeCt2:
    """Lo que `WhisperModel.model` es de verdad: el modelo de CTranslate2.

    `features` es la ventana `(inicio, fin)`: el ranking sale del idioma con mas
    segundos de habla dentro, salvo que se fuerce un ranking concreto.
    """

    is_multilingual = True

    def __init__(self, script: list[Utterance]) -> None:
        self.script = script
        self.forced: dict[tuple[float, float], list[tuple[str, float]]] = {}
        self.windows: list[tuple[float, float]] = []

    def detect_language(self, features: Any) -> list[list[tuple[str, float]]]:
        window = tuple(features)
        self.windows.append(window)
        if window in self.forced:
            return [self.forced[window]]
        seconds: dict[str, float] = {}
        for utterance in self.script:
            if window[0] <= utterance.middle <= window[1]:
                seconds[utterance.language] = seconds.get(utterance.language, 0.0) + (
                    utterance.end - utterance.start
                )
        if not seconds:
            return [[("<|es|>", 0.5), ("<|en|>", 0.5)]]
        total = sum(seconds.values())
        ranking = sorted(((f"<|{c}|>", s / total) for c, s in seconds.items()), key=lambda x: -x[1])
        return [ranking]


class FakeWhisperModel:
    def __init__(self, script: list[Utterance], duration: float = 150.0) -> None:
        self.model: Any = FakeCt2(script)
        self.script = script
        self.duration = duration
        self.calls: list[dict[str, Any]] = []

    def transcribe(self, audio: Any, **kwargs: Any) -> tuple[Iterator[RawSegment], Info]:
        self.calls.append(kwargs)
        forced = kwargs.get("language")
        flat = kwargs.get("clip_timestamps")
        if flat:
            windows = [(flat[i], flat[i + 1]) for i in range(0, len(flat), 2)]
        else:
            windows = [(float(s), float(s) + 30.0) for s in range(0, int(self.duration), 30)]

        language = forced
        if language is None:
            language = self.model.detect_language(windows[0])[0][0][0][2:-2]

        def generate() -> Iterator[RawSegment]:
            current = language
            for window in windows:
                if kwargs.get("multilingual"):
                    current = self.model.detect_language(window)[0][0][0][2:-2]
                for utterance in self.script:
                    if not window[0] <= utterance.middle <= window[1]:
                        continue
                    # Una ventana se escribe en un solo idioma: lo demas se pierde.
                    if utterance.language != current:
                        continue
                    yield RawSegment(utterance.start, utterance.end, utterance.text)

        return generate(), Info(language=language, language_probability=0.98, duration=150.0)


#: Clase de 150 s: espanol, pausa de 0.7 s, ingles, pausa, espanol.
SCRIPT = [
    Utterance(0.0, 12.0, "es", "Hoy vemos redes."),
    Utterance(12.5, 29.0, "es", "Empezamos por el perceptron."),
    Utterance(29.6, 48.0, "es", "Y seguimos con las capas."),
    Utterance(48.6, 60.0, "es", "Ahora cambio de idioma."),
    Utterance(60.7, 75.0, "en", "Now in English."),
    Utterance(75.6, 90.0, "en", "Gradient descent."),
    Utterance(90.6, 105.7, "en", "The learning rate."),
    Utterance(106.4, 120.0, "es", "Volvemos al espanol."),
    Utterance(120.6, 135.0, "es", "Plano de datos."),
    Utterance(135.6, 150.0, "es", "Plano de control."),
]


def speech_of(script: list[Utterance]) -> list[tuple[float, float]]:
    return [(u.start, u.end) for u in script]


def audio(tmp_path: Path) -> PreparedAudio:
    path = tmp_path / "normalized.wav"
    path.write_bytes(b"")
    return PreparedAudio(
        path=path,
        source_info=MediaInfo(path=tmp_path / "original.m4a", duration_seconds=150.0),
        sample_rate=16000,
        channels=1,
    )


def service_with(settings: Settings, model: FakeWhisperModel) -> FasterWhisperTranscriptionService:
    service = FasterWhisperTranscriptionService(settings)
    service._selection = DeviceSelection(
        requested_device="cpu", device="cpu", compute_type="int8", gpu=GpuInfo(available=False)
    )
    service._model = model
    service._loaded_name = settings.whisper_model
    return service


@pytest.fixture(autouse=True)
def _fake_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    # Nunca cargar faster-whisper ni decodificar audio de verdad.
    def _refuse(self: FasterWhisperTranscriptionService, name: str | None = None) -> Any:
        if self._model is None:
            raise AssertionError("el test intento cargar un modelo real")
        return self._model

    monkeypatch.setattr(FasterWhisperTranscriptionService, "_get_model", _refuse)
    monkeypatch.setattr(service_module, "load_samples", lambda path: [0.0] * (150 * 16000))
    monkeypatch.setattr(
        service_module, "speech_stretches", lambda samples, max_seconds: speech_of(SCRIPT)
    )


def texts(result: Any) -> list[tuple[str, str | None]]:
    return [(segment.text, segment.detected_language) for segment in result.segments]


# -- Ruta por bloques de habla (por defecto) --------------------------------------


def test_mixed_class_is_transcribed_in_both_languages(settings: Settings, tmp_path: Path) -> None:
    model = FakeWhisperModel(SCRIPT)
    service = service_with(settings, model)

    result = service.transcribe(
        audio(tmp_path), TranscriptionOptions(allowed_languages=["es", "en"])
    )

    # Nada se pierde: el refinado recupera lo que cada ventana mixta descarta.
    assert texts(result) == [(u.text, u.language) for u in SCRIPT]
    assert [s.index for s in result.segments] == list(range(len(SCRIPT)))
    assert result.is_multilingual
    assert [share.code for share in result.languages] == ["es", "en"]
    assert result.metadata.multilingual is True
    assert result.metadata.allowed_languages == ["es", "en"]
    assert result.metadata.language_hint is None
    assert isinstance(model.model, LanguageTracker)

    first, refine = model.calls
    assert first["multilingual"] is True
    assert first["vad_filter"] is False
    # Primera pasada: bloques de habla agrupados hasta 30 s, cortados en pausas.
    flat = first["clip_timestamps"]
    windows = list(zip(flat[::2], flat[1::2], strict=True))
    starts, ends = {u.start for u in SCRIPT}, {u.end for u in SCRIPT}
    assert all(end - start <= 30 for start, end in windows)
    assert all(start in starts and end in ends for start, end in windows)
    assert windows[0][0] == 0.0 and windows[-1][1] == 150.0
    # Refinado: solo las ventanas junto a los cambios de idioma, bloque a bloque.
    refined = refine["clip_timestamps"]
    assert len(refined) < len(flat) * 2
    assert refined[0] > 0.0  # la primera ventana, sin cambio al lado, no se repite


def test_without_refinement_the_minority_language_is_lost(
    settings: Settings, tmp_path: Path
) -> None:
    # Documenta por que existe el refinado.
    settings.transcription_language_refine = False
    model = FakeWhisperModel(SCRIPT)
    service = service_with(settings, model)

    result = service.transcribe(audio(tmp_path), TranscriptionOptions())

    assert len(model.calls) == 1
    assert len(result.segments) < len(SCRIPT)


def test_single_language_class_costs_a_single_pass(settings: Settings, tmp_path: Path) -> None:
    spanish = [Utterance(u.start, u.end, "es", u.text) for u in SCRIPT]
    model = FakeWhisperModel(spanish)
    service = service_with(settings, model)

    result = service.transcribe(
        audio(tmp_path), TranscriptionOptions(allowed_languages=["es", "en"])
    )

    assert len(model.calls) == 1
    assert {s.detected_language for s in result.segments} == {"es"}
    assert len(result.segments) == len(spanish)
    assert not result.is_multilingual


def test_detection_is_limited_to_the_subject_languages(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spanish = [Utterance(u.start, u.end, "es", u.text) for u in SCRIPT]
    model = FakeWhisperModel(spanish)
    # Una ventana con ruido "parece" galesa: entre es/en gana el espanol.
    model.model.forced[(48.6, 75.0)] = [("<|cy|>", 0.7), ("<|es|>", 0.2), ("<|en|>", 0.1)]
    service = service_with(settings, model)

    result = service.transcribe(
        audio(tmp_path), TranscriptionOptions(allowed_languages=["es", "en"])
    )

    assert {s.detected_language for s in result.segments} == {"es"}
    assert len(result.segments) == len(spanish)


def test_silent_recording_has_no_segments(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_module, "speech_stretches", lambda samples, max_seconds: [])
    model = FakeWhisperModel(SCRIPT)
    service = service_with(settings, model)

    result = service.transcribe(audio(tmp_path), TranscriptionOptions())

    assert result.segments == []
    assert model.calls == []


def test_progress_is_reported_during_the_first_pass(settings: Settings, tmp_path: Path) -> None:
    model = FakeWhisperModel(SCRIPT)
    service = service_with(settings, model)
    seen: list[float] = []

    service.transcribe(
        audio(tmp_path),
        TranscriptionOptions(),
        progress=lambda update: seen.append(update.processed_seconds),
    )

    assert seen
    assert seen == sorted(seen)


# -- Otras rutas ------------------------------------------------------------------


def test_forced_language_disables_detection(settings: Settings, tmp_path: Path) -> None:
    model = FakeWhisperModel(SCRIPT)
    service = service_with(settings, model)

    result = service.transcribe(
        audio(tmp_path), TranscriptionOptions(language="EN", allowed_languages=["es", "en"])
    )

    (call,) = model.calls
    assert call["language"] == "en"
    assert call["multilingual"] is False
    assert "clip_timestamps" not in call
    assert {s.detected_language for s in result.segments} == {"en"}
    assert result.metadata.language_hint == "en"
    assert result.metadata.multilingual is False
    assert result.metadata.allowed_languages == []


def test_multilingual_can_be_disabled_in_settings(settings: Settings, tmp_path: Path) -> None:
    settings.transcription_multilingual = False
    model = FakeWhisperModel(SCRIPT)
    service = service_with(settings, model)

    result = service.transcribe(audio(tmp_path), TranscriptionOptions())

    (call,) = model.calls
    assert call["multilingual"] is False
    # Comportamiento anterior: un solo idioma, el detectado al principio.
    assert {s.detected_language for s in result.segments} == {"es"}


def test_without_vad_the_language_is_detected_every_30_seconds(
    settings: Settings, tmp_path: Path
) -> None:
    settings.transcription_vad_filter = False
    model = FakeWhisperModel(SCRIPT)
    service = service_with(settings, model)

    result = service.transcribe(audio(tmp_path), TranscriptionOptions())

    (call,) = model.calls
    assert call["multilingual"] is True
    assert "clip_timestamps" not in call
    assert {"es", "en"} == {s.detected_language for s in result.segments}


def test_the_tracker_is_reused_across_transcriptions(settings: Settings, tmp_path: Path) -> None:
    model = FakeWhisperModel(SCRIPT)
    service = service_with(settings, model)

    service.transcribe(audio(tmp_path), TranscriptionOptions())
    tracker = model.model
    second = service.transcribe(audio(tmp_path), TranscriptionOptions())

    assert model.model is tracker
    assert tracker.inner.__class__ is FakeCt2
    assert texts(second) == [(u.text, u.language) for u in SCRIPT]
