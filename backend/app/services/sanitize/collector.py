"""Acumulador de hallazgos.

Los limpiadores no construyen informes: van anotando lo que encuentran en un
colector y este produce la lista de `Finding` ordenada por frecuencia.
"""

from __future__ import annotations

from collections import Counter

from app.models.sanitize import Finding, MarkKind
from app.services.sanitize.charsets import describe

#: Ejemplos guardados por familia. Suficientes para que el usuario entienda
#: que se le ha quitado sin convertir el informe en un volcado.
MAX_SAMPLES = 6


class MarkCollector:
    """Cuenta marcas por familia y guarda unos pocos ejemplos de cada una."""

    def __init__(self) -> None:
        self._counts: Counter[MarkKind] = Counter()
        self._samples: dict[MarkKind, list[str]] = {}
        self._removed: dict[MarkKind, bool] = {}

    def add(
        self,
        kind: MarkKind,
        *,
        sample: str | None = None,
        count: int = 1,
        removed: bool = True,
    ) -> None:
        """Anota `count` marcas de una familia (`count=0` solo aporta el ejemplo)."""
        if count < 0:
            return
        self._counts[kind] += count
        samples = self._samples.setdefault(kind, [])
        if sample is not None and sample not in samples and len(samples) < MAX_SAMPLES:
            samples.append(sample)
        # Una familia se considera eliminada solo si se ha eliminado siempre.
        self._removed[kind] = self._removed.get(kind, True) and removed

    def add_codepoint(self, kind: MarkKind, codepoint: int, *, removed: bool = True) -> None:
        """Anota una marca identificandola por su codepoint (`U+200B`)."""
        self.add(kind, sample=describe(codepoint), count=1, removed=removed)

    def merge(self, other: MarkCollector) -> None:
        """Incorpora los hallazgos de otro colector (p. ej. de una parte del ZIP)."""
        for kind, count in other.counts.items():
            removed = other.was_removed(kind)
            for sample in other.samples(kind):
                self.add(kind, sample=sample, count=0, removed=removed)
            self.add(kind, count=count, removed=removed)

    # -- Lectura ------------------------------------------------------------

    @property
    def counts(self) -> dict[MarkKind, int]:
        return dict(self._counts)

    def samples(self, kind: MarkKind) -> list[str]:
        return list(self._samples.get(kind, []))

    def was_removed(self, kind: MarkKind) -> bool:
        return self._removed.get(kind, True)

    def __bool__(self) -> bool:
        return bool(self._counts)

    @property
    def total(self) -> int:
        return sum(self._counts.values())

    def findings(self) -> list[Finding]:
        """Hallazgos de mas frecuente a menos (y por nombre, para ser estable)."""
        ordered = sorted(self._counts.items(), key=lambda item: (-item[1], item[0].value))
        return [
            Finding(
                kind=kind,
                count=count,
                samples=self.samples(kind),
                removed=self.was_removed(kind),
            )
            for kind, count in ordered
        ]
