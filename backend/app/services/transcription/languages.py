"""Idiomas de una transcripcion: catalogo, restriccion y seguimiento por ventana.

Whisper decide el idioma con un *token* al principio de cada ventana de 30 s y
escribe el texto en ese idioma. `faster-whisper`, por defecto, detecta el idioma
una sola vez (con el principio del audio) y lo impone a toda la grabacion: en
una clase que empieza en espanol y pasa a ingles, el tramo en ingles sale
traducido o deformado. Con `multilingual=True` vuelve a detectar el idioma en
cada ventana, pero no dice cual eligio para cada segmento.

`LanguageTracker` envuelve el modelo de CTranslate2 (`WhisperModel.model`) y
intercepta `detect_language` para:

1. **Restringir** la deteccion a los idiomas permitidos (los de la asignatura):
   en una clase de ES/EN, una ventana con ruido nunca se convierte en gales.
2. **Estabilizar** el cambio: si el idioma ganador de una ventana no alcanza
   `min_probability` se mantiene el de la ventana anterior (un "OK" suelto no
   cambia el idioma de 30 s de explicacion).
3. **Recordar** el idioma vigente, que el servicio asigna a cada segmento a
   medida que el generador de `faster-whisper` los entrega (se entregan justo
   despues de decodificar su ventana y antes de detectar la siguiente).
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Sequence
from itertools import pairwise
from typing import Any

#: Codigos de idioma que entiende Whisper. Se leen del propio `faster-whisper`
#: si esta instalado; la lista fija cubre los tests y los entornos sin motor.
_FALLBACK_CODES: tuple[str, ...] = (
    "af", "am", "ar", "as", "az", "ba", "be", "bg", "bn", "bo", "br", "bs", "ca",
    "cs", "cy", "da", "de", "el", "en", "es", "et", "eu", "fa", "fi", "fo", "fr",
    "gl", "gu", "ha", "haw", "he", "hi", "hr", "ht", "hu", "hy", "id", "is", "it",
    "ja", "jw", "ka", "kk", "km", "kn", "ko", "la", "lb", "ln", "lo", "lt", "lv",
    "mg", "mi", "mk", "ml", "mn", "mr", "ms", "mt", "my", "ne", "nl", "nn", "no",
    "oc", "pa", "pl", "ps", "pt", "ro", "ru", "sa", "sd", "si", "sk", "sl", "sn",
    "so", "sq", "sr", "su", "sv", "sw", "ta", "te", "tg", "th", "tk", "tl", "tr",
    "tt", "uk", "ur", "uz", "vi", "yi", "yo", "yue", "zh",
)  # fmt: skip

#: Probabilidad minima (entre los idiomas permitidos) para cambiar de idioma
#: respecto a la ventana anterior.
DEFAULT_MIN_PROBABILITY = 0.6


def known_languages() -> tuple[str, ...]:
    """Codigos ISO 639-1 (y alguno de 3 letras) que acepta Whisper."""
    try:
        from faster_whisper.tokenizer import _LANGUAGE_CODES
    except ImportError:  # pragma: no cover - depende del entorno
        return _FALLBACK_CODES
    return tuple(_LANGUAGE_CODES)


def normalise_language(code: str | None) -> str | None:
    """`" ES "` -> `"es"`; vacio o `auto` -> None (deteccion automatica)."""
    if code is None:
        return None
    cleaned = code.strip().lower()
    if not cleaned or cleaned == "auto":
        return None
    return cleaned


def normalise_languages(codes: Iterable[str] | None) -> list[str]:
    """Lista sin vacios ni duplicados, en el orden dado. Solo codigos conocidos."""
    known = set(known_languages())
    result: list[str] = []
    for code in codes or ():
        cleaned = normalise_language(code)
        if cleaned and cleaned in known and cleaned not in result:
            result.append(cleaned)
    return result


def _code(token: str) -> str:
    """`"<|es|>"` -> `"es"` (CTranslate2 devuelve los tokens con marcadores)."""
    if token.startswith("<|") and token.endswith("|>"):
        return token[2:-2]
    return token


def constrain_ranking(
    ranking: Sequence[tuple[str, float]],
    *,
    allowed: Sequence[str] | None,
    previous: str | None,
    min_probability: float,
) -> list[tuple[str, float]]:
    """Reordena el ranking de idiomas de una ventana (pura, testeable).

    - Si hay idiomas permitidos y alguno aparece en el ranking, se descartan los
      demas y se renormalizan las probabilidades. Si ninguno aparece (lista mal
      configurada) se deja el ranking original: mejor detectar libremente que
      fallar.
    - Si el ganador no llega a `min_probability` y el idioma anterior esta en el
      ranking, el anterior pasa a primera posicion.
    """
    result = [(token, float(prob)) for token, prob in ranking]
    if not result:
        return result

    if allowed:
        wanted = set(allowed)
        kept = [(token, prob) for token, prob in result if _code(token) in wanted]
        if kept:
            total = sum(prob for _, prob in kept)
            if total > 0:
                kept = [(token, prob / total) for token, prob in kept]
            result = sorted(kept, key=lambda item: item[1], reverse=True)

    top_token, top_prob = result[0]
    if previous and _code(top_token) != previous and top_prob < min_probability:
        for index, (token, _) in enumerate(result):
            if _code(token) == previous:
                result.insert(0, result.pop(index))
                break
    return result


class LanguageTracker:
    """Proxy del modelo de CTranslate2 que restringe y recuerda el idioma.

    Delega todo en el modelo real salvo `detect_language`. Solo hay una
    transcripcion a la vez por modelo, asi que el estado por transcripcion
    (`begin`) es seguro.
    """

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.allowed: list[str] = []
        self.min_probability = DEFAULT_MIN_PROBABILITY
        self.current: str | None = None
        #: Idiomas por ventana, en orden (diagnostico).
        self.detections: list[tuple[str, float]] = []

    @property
    def inner(self) -> Any:
        return self._inner

    def begin(
        self, *, allowed: Sequence[str] | None, min_probability: float = DEFAULT_MIN_PROBABILITY
    ) -> None:
        """Reinicia el estado al empezar una transcripcion."""
        self.allowed = list(allowed or [])
        self.min_probability = min_probability
        self.current = None
        self.detections = []

    def detect_language(self, features: Any) -> list[list[tuple[str, float]]]:
        results = self._inner.detect_language(features)
        constrained = [
            constrain_ranking(
                ranking,
                allowed=self.allowed,
                previous=self.current,
                min_probability=self.min_probability,
            )
            for ranking in results
        ]
        if constrained and constrained[0]:
            token, prob = constrained[0][0]
            self.current = _code(token)
            self.detections.append((self.current, prob))
        return constrained

    def __getattr__(self, name: str) -> Any:
        # Solo se llama para atributos que no existen en el proxy.
        return getattr(self._inner, name)


def plan_clips(
    speech: Sequence[tuple[float, float]], *, max_seconds: float
) -> list[tuple[float, float]]:
    """Agrupa los tramos de voz del VAD en ventanas de como mucho `max_seconds`.

    Cada ventana empieza y acaba en una pausa, asi que el idioma se detecta
    sobre un bloque de habla completo y no sobre 30 s cortados a ciegas: si
    alguien cambia de idioma tras una pausa, el cambio cae entre dos ventanas.
    `max_seconds <= 0` no agrupa (una ventana por tramo). Tramos solapados o
    desordenados se ordenan y se unen.
    """
    clips: list[list[float]] = []
    for start, end in sorted((float(s), float(e)) for s, e in speech if e > s):
        if clips and start <= clips[-1][1]:
            clips[-1][1] = max(clips[-1][1], end)
            continue
        if clips and max_seconds > 0 and end - clips[-1][0] <= max_seconds:
            clips[-1][1] = end
            continue
        clips.append([start, end])
    return [(round(start, 3), round(end, 3)) for start, end in clips]


def absorb_short_clips(
    clips: Sequence[tuple[float, float]], *, min_seconds: float
) -> list[tuple[float, float]]:
    """Une cada ventana mas corta que `min_seconds` a su vecina mas cercana.

    Whisper se inventa texto ("Thank you.") y detecta mal el idioma en ventanas
    de uno o dos segundos sin contexto.
    """
    result = [list(clip) for clip in clips]
    changed = True
    while changed and len(result) > 1:
        changed = False
        for index, (start, end) in enumerate(result):
            if end - start >= min_seconds:
                continue
            gap_before = start - result[index - 1][1] if index > 0 else float("inf")
            gap_after = result[index + 1][0] - end if index + 1 < len(result) else float("inf")
            if gap_before <= gap_after:
                result[index - 1][1] = end
            else:
                result[index + 1][0] = start
            del result[index]
            changed = True
            break
    return [(start, end) for start, end in result]


def dominant_language_by_clip(
    segments: Sequence[tuple[float, float, str | None]],
    clips: Sequence[tuple[float, float]],
) -> list[str | None]:
    """Idioma mayoritario (por segundos) de los segmentos de cada ventana.

    Un segmento pertenece a la ventana que contiene su punto medio; una ventana
    sin segmentos (silencio, ruido) no tiene idioma.
    """
    seconds: list[dict[str, float]] = [{} for _ in clips]
    starts = [start for start, _ in clips]
    for start, end, language in segments:
        if not language:
            continue
        index = _clip_index(starts, clips, (start + end) / 2)
        if index is None:
            continue
        bucket = seconds[index]
        bucket[language] = bucket.get(language, 0.0) + max(end - start, 0.01)
    return [max(bucket, key=lambda code: bucket[code]) if bucket else None for bucket in seconds]


def clips_to_refine(languages: Sequence[str | None]) -> list[int]:
    """Ventanas junto a un cambio de idioma: pueden contener los dos idiomas.

    Se compara cada ventana con la anterior y la siguiente que tienen idioma
    (las ventanas sin idioma no cuentan). Si difieren, las dos se refinan.
    """
    known = [(index, code) for index, code in enumerate(languages) if code]
    marked: set[int] = set()
    for (left, left_code), (right, right_code) in pairwise(known):
        if left_code != right_code:
            marked.update((left, right))
    return sorted(marked)


def _clip_index(
    starts: Sequence[float], clips: Sequence[tuple[float, float]], instant: float
) -> int | None:
    position = bisect_right(starts, instant) - 1
    if position < 0:
        # Antes de la primera ventana: el segmento empezo un poco antes.
        return 0 if clips else None
    return position
