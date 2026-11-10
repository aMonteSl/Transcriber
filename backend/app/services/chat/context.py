"""Convierte una transcripcion en texto que un modelo de lenguaje puede leer.

Tres piezas, todas puras (sin red ni disco):

- **Pasajes**: los segmentos de Whisper se agrupan en parrafos de ~1 minuto
  con su marca de tiempo (`[12:34]`), que es lo que el modelo cita al
  responder. Una marca por segmento gastaria el contexto en numeros.
- **Presupuesto**: no hay tokenizador del modelo a mano, asi que los tokens se
  estiman por exceso a partir de los caracteres.
- **Busqueda**: cuando la clase no cabe entera, BM25 sobre los pasajes elige
  los fragmentos literales mas relacionados con la pregunta.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from app.models.transcription import SpeakerRole, Transcription, TranscriptionSegment

#: Caracteres por token, estimados por lo bajo. Medido con gemma3:4b sobre
#: transcripciones reales en espanol: entre 3,9 y 4,4. Pasarse de prudente solo
#: desaprovecha contexto; quedarse corto hace que Ollama recorte el prompt en
#: silencio, y lo que recorta es el principio de la clase.
CHARS_PER_TOKEN = 3.6

_PASSAGE_SECONDS = 60.0
_PASSAGE_MAX_CHARS = 1500

_ROLE_LABELS = {
    SpeakerRole.PROFESSOR: "Profesor",
    SpeakerRole.OTHER: "Otra voz",
}

_WORD = re.compile(r"[a-z0-9]+")

#: Palabras vacias (ES + EN) que no ayudan a encontrar un fragmento.
_STOPWORDS_TEXT = """
    a al algo ante antes aqui asi aun cada como con contra cual cuales cuando de del desde
    donde dos el ella ellas ellos en entre era eran es esa esas ese eso esos esta estaba estan
    estar este esto estos fue ha habia han hasta hay la las le les lo los mas me mi mientras muy
    nada ni no nos o os otra otro para pero poco por porque que quien se sea ser si sin sobre
    son su sus tambien te tiene tienen todo todos tu un una uno unos y ya yo
    clase clases transcripcion reunion dime dijo dice dicen hablo habla hablan explica explico
    cuenta cuentame puedes podrias quiero
    the an and are as at be by for from has have he in is it its of on or that this to was were
    what when where which who will with you your about
"""
_STOPWORDS = frozenset(_STOPWORDS_TEXT.split())


def estimate_tokens(text: str) -> int:
    """Tokens aproximados (por exceso) de un texto."""
    return math.ceil(len(text) / CHARS_PER_TOKEN) if text else 0


def format_timestamp(seconds: float) -> str:
    """`754.2` -> `'12:34'`; a partir de una hora, `'1:02:31'`."""
    total = max(0, int(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


@dataclass(frozen=True)
class Passage:
    """Parrafo de la clase con su marca de tiempo."""

    index: int
    start: float
    end: float
    #: Texto listo para el prompt: `[12:34] Profesor: ...`.
    text: str

    @property
    def tokens(self) -> int:
        return estimate_tokens(self.text) + 1  # + salto de linea


def build_passages(transcription: Transcription) -> list[Passage]:
    """Agrupa los segmentos (todas las voces) en parrafos con marca de tiempo.

    Se usa la vista completa: en una reunion, lo que se acuerda lo dice
    cualquiera. Cuando la deteccion del profesor fue fiable, cada parrafo dice
    de quien es la voz y un cambio de voz abre parrafo nuevo.

    Un segmento identico al anterior se salta: en los silencios Whisper repite
    la misma muletilla («Gracias.») decenas de veces y solo gasta contexto.
    """
    labelled = transcription.has_professor_view
    passages: list[Passage] = []
    bucket: list[TranscriptionSegment] = []
    bucket_chars = 0

    def flush() -> None:
        nonlocal bucket, bucket_chars
        if not bucket:
            return
        first = bucket[0]
        body = " ".join(segment.text.strip() for segment in bucket)
        label = _ROLE_LABELS.get(first.speaker_role) if labelled and first.speaker_role else None
        prefix = f"[{format_timestamp(first.start)}] " + (f"{label}: " if label else "")
        passages.append(
            Passage(index=len(passages), start=first.start, end=bucket[-1].end, text=prefix + body)
        )
        bucket = []
        bucket_chars = 0

    previous_text = ""
    for segment in transcription.segments:
        text = segment.text.strip()
        if not text or text.casefold() == previous_text:
            continue
        previous_text = text.casefold()
        if bucket:
            first = bucket[0]
            role_changed = labelled and segment.speaker_role != first.speaker_role
            too_long = segment.end - first.start > _PASSAGE_SECONDS
            too_big = bucket_chars + len(text) > _PASSAGE_MAX_CHARS
            if role_changed or too_long or too_big:
                flush()
        bucket.append(segment)
        bucket_chars += len(text) + 1
    flush()
    return passages


def render(passages: Iterable[Passage]) -> str:
    return "\n".join(passage.text for passage in passages)


def total_tokens(passages: Iterable[Passage]) -> int:
    return sum(passage.tokens for passage in passages)


def split_sections(passages: Sequence[Passage], max_tokens: int) -> list[list[Passage]]:
    """Trocea la clase en tramos consecutivos de como mucho `max_tokens`."""
    sections: list[list[Passage]] = []
    current: list[Passage] = []
    used = 0
    for passage in passages:
        if current and used + passage.tokens > max_tokens:
            sections.append(current)
            current, used = [], 0
        current.append(passage)
        used += passage.tokens
    if current:
        sections.append(current)
    return sections


def tail_passages(passages: Sequence[Passage], max_tokens: int) -> list[Passage]:
    """Los ultimos parrafos de la clase que caben en `max_tokens`."""
    chosen: list[Passage] = []
    used = 0
    for passage in reversed(passages):
        if used + passage.tokens > max_tokens:
            break
        chosen.append(passage)
        used += passage.tokens
    return list(reversed(chosen))


def tokenize(text: str) -> list[str]:
    """Palabras en minusculas y sin tildes, sin palabras vacias."""
    folded = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(char for char in folded if not unicodedata.combining(char))
    return [word for word in _WORD.findall(plain) if len(word) > 1 and word not in _STOPWORDS]


class PassageIndex:
    """BM25 sobre los parrafos de una clase."""

    _K1 = 1.5
    _B = 0.75

    def __init__(self, passages: Sequence[Passage]) -> None:
        self._passages = list(passages)
        self._terms = [Counter(tokenize(passage.text)) for passage in self._passages]
        self._lengths = [sum(counter.values()) for counter in self._terms]
        self._average = (sum(self._lengths) / len(self._lengths)) if self._lengths else 0.0
        self._document_frequency: Counter[str] = Counter()
        for counter in self._terms:
            self._document_frequency.update(counter.keys())

    def search(self, query: str, *, max_tokens: int, exclude: Iterable[int] = ()) -> list[Passage]:
        """Parrafos mas relacionados con `query` que caben en `max_tokens`.

        Se devuelven en orden cronologico. Sin terminos utiles en la pregunta
        («hazme un resumen») no devuelve nada: para eso estan las notas.
        """
        terms = set(tokenize(query))
        if not terms or not self._passages or max_tokens <= 0:
            return []
        skipped = set(exclude)
        count = len(self._passages)
        scored: list[tuple[float, int]] = []
        for position, counter in enumerate(self._terms):
            if self._passages[position].index in skipped:
                continue
            score = 0.0
            for term in terms:
                frequency = counter.get(term, 0)
                if not frequency:
                    continue
                found_in = self._document_frequency[term]
                idf = math.log(1 + (count - found_in + 0.5) / (found_in + 0.5))
                norm = 1 - self._B + self._B * (self._lengths[position] / (self._average or 1.0))
                score += idf * frequency * (self._K1 + 1) / (frequency + self._K1 * norm)
            if score > 0:
                scored.append((score, position))

        chosen: list[Passage] = []
        used = 0
        for _, position in sorted(scored, key=lambda item: (-item[0], item[1])):
            passage = self._passages[position]
            if used + passage.tokens > max_tokens:
                continue
            chosen.append(passage)
            used += passage.tokens
        return sorted(chosen, key=lambda passage: passage.index)
