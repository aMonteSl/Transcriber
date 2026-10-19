"""Limpieza de una cadena de texto: el nucleo de todo el limpiador.

Todos los formatos acaban aqui. Un .txt pasa su contenido entero; un .docx
pasa el texto de cada nodo de texto de cada parte del ZIP. Asi la definicion
de marca es una sola para todo el programa.

Dos reglas de diseno que explican por que el codigo es como es:

1. **Conservador por defecto.** Se recorre caracter a caracter y solo se toca
   lo que esta en las tablas de `charsets`. Un documento en espanol sale con
   sus tildes, su enie, sus comillas angulares y sus rayas de dialogo intactas.

2. **El contexto manda.** Hay invisibles que son legitimos segun lo que tienen
   al lado: el ZWJ que une dos emoji en uno, el selector de variacion que
   decide si un simbolo se dibuja como emoji o como texto, y las etiquetas que
   forman las banderas subnacionales. Borrarlos rompe caracteres visibles, asi
   que se comprueba el vecindario antes de quitar nada.
"""

from __future__ import annotations

import re
import unicodedata

from app.models.sanitize import MarkKind, SanitizeOptions
from app.services.sanitize.charsets import (
    EMOJI_VARIATION_SELECTORS,
    EXOTIC_SPACES,
    FLAG_BASE,
    HOMOGLYPHS,
    LINE_SEPARATORS,
    STYLED_ASCII,
    TYPOGRAPHY,
    deletable_kind,
    is_emoji_like,
)
from app.services.sanitize.collector import MarkCollector

#: Palabras: letras unicode seguidas, sin digitos ni subrayados.
_WORD = re.compile(r"[^\W\d_]+")

#: Maximo de intrusos de otro alfabeto que se consideran una marca dentro de
#: una palabra latina. Mas que eso ya no es una marca: es otro idioma.
MAX_INTRUDERS_PER_WORD = 2

#: Union invisible de emoji (ZWJ): valida entre dos emoji.
_ZWJ = 0x200D


def _is_latin(char: str) -> bool:
    """True si la letra pertenece al alfabeto latino (incluidas las acentuadas)."""
    try:
        return "LATIN" in unicodedata.name(char)
    except ValueError:
        return False


def _keeps_meaning(text: str, index: int) -> bool:
    """Si el invisible de `text[index]` es legitimo por su contexto.

    Tres casos, todos reales y todos faciles de romper:

    - ZWJ entre dos emoji: forma un emoji compuesto (la familia, la bandera
      arcoiris). Sin el salen dos o tres emoji sueltos.
    - selector de variacion 15 o 16 detras de un emoji: elige la presentacion
      de texto o de color. Sin el, el corazon negro deja de ser rojo.
    - etiquetas detras de la base de bandera: son la bandera de Escocia o la
      de Gales. Sin ellas queda una bandera negra.
    """
    codepoint = ord(text[index])
    previous = text[index - 1] if index > 0 else ""
    following = text[index + 1] if index + 1 < len(text) else ""

    if codepoint == _ZWJ:
        return (
            bool(previous)
            and is_emoji_like(previous)
            and bool(following)
            and is_emoji_like(following)
        )
    if codepoint in EMOJI_VARIATION_SELECTORS:
        return bool(previous) and is_emoji_like(previous)
    if 0xE0000 <= codepoint <= 0xE007F:
        # La base de la bandera puede quedar varias etiquetas atras.
        return FLAG_BASE in (ord(char) for char in text[max(0, index - 8) : index])
    return False


def clean_text(text: str, options: SanitizeOptions, collector: MarkCollector) -> str:
    """Devuelve el texto sin marcas, anotando en `collector` lo encontrado.

    Lo que una opcion desactivada protege se cuenta igualmente: el informe dice
    lo que hay, no solo lo que se ha quitado.
    """
    if not text:
        return text

    # NFC antes de nada: en los archivos que vienen de macOS la enie y las
    # vocales acentuadas llegan descompuestas (letra + tilde suelta). Si no se
    # recomponen primero, cualquier regla sobre marcas combinantes las
    # destruiria. NFC es equivalente a la vista; NFKC no, y no se usa.
    text = unicodedata.normalize("NFC", text)

    out: list[str] = []
    for index, char in enumerate(text):
        codepoint = ord(char)

        kind = deletable_kind(codepoint)
        if kind is not None:
            if _keeps_meaning(text, index):
                out.append(char)
                continue
            collector.add_codepoint(kind, codepoint, removed=options.remove_invisible)
            if not options.remove_invisible:
                out.append(char)
            continue

        space = EXOTIC_SPACES.get(codepoint)
        if space is not None:
            collector.add_codepoint(
                MarkKind.EXOTIC_SPACE, codepoint, removed=options.normalize_spaces
            )
            out.append(space if options.normalize_spaces else char)
            continue

        separator = LINE_SEPARATORS.get(codepoint)
        if separator is not None:
            collector.add_codepoint(
                MarkKind.LINE_SEPARATOR, codepoint, removed=options.normalize_spaces
            )
            out.append(separator if options.normalize_spaces else char)
            continue

        ascii_form = TYPOGRAPHY.get(codepoint)
        if ascii_form is not None:
            collector.add_codepoint(
                MarkKind.TYPOGRAPHY, codepoint, removed=options.normalize_punctuation
            )
            out.append(ascii_form if options.normalize_punctuation else char)
            continue

        styled = STYLED_ASCII.get(codepoint)
        if styled is not None:
            collector.add_codepoint(
                MarkKind.STYLED_ASCII, codepoint, removed=options.normalize_homoglyphs
            )
            out.append(styled if options.normalize_homoglyphs else char)
            continue

        out.append(char)

    return _replace_homoglyphs("".join(out), options, collector)


def _replace_homoglyphs(text: str, options: SanitizeOptions, collector: MarkCollector) -> str:
    """Devuelve a su letra latina los homoglifos infiltrados en palabras latinas.

    Heuristica de escritura mixta: solo se actua si la palabra es latina salvo
    dos letras como maximo. Asi una palabra escrita de verdad en ruso o en
    griego no se toca, y una palabra que sea solo un homoglifo tampoco: no hay
    contexto suficiente para decidir.
    """
    if not any(ord(char) in HOMOGLYPHS for char in text):
        return text

    def replace(match: re.Match[str]) -> str:
        word = match.group()
        intruders = [char for char in word if ord(char) in HOMOGLYPHS]
        if not intruders or len(intruders) > MAX_INTRUDERS_PER_WORD:
            return word
        rest = [char for char in word if ord(char) not in HOMOGLYPHS]
        if not rest or not all(_is_latin(char) for char in rest):
            return word

        for char in intruders:
            collector.add_codepoint(
                MarkKind.HOMOGLYPH, ord(char), removed=options.normalize_homoglyphs
            )
        if not options.normalize_homoglyphs:
            return word
        return "".join(HOMOGLYPHS.get(ord(char), char) for char in word)

    return _WORD.sub(replace, text)


def has_marks(text: str) -> bool:
    """Si el texto contiene alguna marca de cualquier familia."""
    tables = (EXOTIC_SPACES, LINE_SEPARATORS, TYPOGRAPHY, STYLED_ASCII, HOMOGLYPHS)
    return any(
        deletable_kind(ord(char)) is not None or any(ord(char) in table for table in tables)
        for char in text
    )
