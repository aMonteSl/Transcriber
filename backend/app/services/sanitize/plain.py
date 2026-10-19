"""Limpiador de texto plano (.txt, .md, .csv, .json, .srt, .vtt).

El caso facil: todo el archivo es texto. Lo unico delicado es la codificacion,
porque un archivo mal decodificado sale con la mitad de las tildes roidas. Se
intenta UTF-8 (que es lo que escriben los LLM) y solo si falla se prueban las
codificaciones de Windows. La salida es siempre UTF-8 sin BOM.
"""

from __future__ import annotations

from app.models.sanitize import CleanResult, MarkKind, SanitizeOptions
from app.services.sanitize.base import DocumentCleaner
from app.services.sanitize.collector import MarkCollector
from app.services.sanitize.text import clean_text

#: En orden de probabilidad. `cp1252` acepta casi cualquier byte, asi que va
#: al final: si se prueba antes, nunca se detecta un error real.
_ENCODINGS = ("utf-8-sig", "utf-16", "cp1252", "latin-1")


def decode(data: bytes) -> tuple[str, str]:
    """Devuelve `(texto, codificacion usada)`.

    `utf-8-sig` quita el BOM inicial si lo hay: un BOM al principio del archivo
    es legitimo, no una marca. Uno en medio del texto si lo es, y de eso se
    encarga el nucleo de limpieza.
    """
    for encoding in _ENCODINGS:
        try:
            return data.decode(encoding), encoding
        except (UnicodeDecodeError, LookupError):
            continue
    # `latin-1` no puede fallar, pero por si acaso cambia la lista.
    return data.decode("utf-8", errors="replace"), "utf-8 (con perdidas)"


class PlainTextCleaner(DocumentCleaner):
    """Limpia el archivo completo como una sola cadena."""

    extensions = (".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".srt", ".vtt")

    def clean(self, data: bytes, options: SanitizeOptions) -> CleanResult:
        text, encoding = decode(data)
        collector = MarkCollector()
        cleaned = clean_text(text, options, collector)

        notes: list[str] = []
        if encoding not in {"utf-8-sig", "utf-8"}:
            notes.append(f"El archivo estaba en {encoding}; el limpio se devuelve en UTF-8.")
        if data.startswith(b"\xef\xbb\xbf"):
            collector.add(MarkKind.ZERO_WIDTH, sample="U+FEFF (BOM)", count=0)
            notes.append("Se ha quitado la marca de orden de bytes (BOM) del principio.")

        return CleanResult(
            content=cleaned.encode("utf-8"),
            findings=collector.findings(),
            notes=notes,
        )
