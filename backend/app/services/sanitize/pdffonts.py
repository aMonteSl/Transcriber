"""Lectura de la codificacion de las fuentes de un PDF.

Para poder quitar un caracter invisible del texto de un PDF hay que saber
antes QUE caracter dibuja cada codigo del flujo de contenido, y eso depende de
la fuente. Dos casos:

- **Fuentes compuestas** (Type0, las normales hoy): los codigos son de dos
  bytes y el unico mapa fiable a Unicode es el `/ToUnicode`, un CMap que el
  generador del PDF incrusta precisamente para que el texto se pueda copiar.
- **Fuentes simples** (Type1, TrueType): un byte por codigo, y la codificacion
  es una de las estandar (`WinAnsi`, `MacRoman`...), que se corresponden con
  codecs que Python ya trae.

Si una fuente no cae en ninguno de los dos casos, se deja intacta: es
preferible no tocar su texto a adivinar y corromperlo.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pikepdf

#: Codecs equivalentes a las codificaciones estandar de las fuentes simples.
_SIMPLE_ENCODINGS: dict[str, str] = {
    "/WinAnsiEncoding": "cp1252",
    "/MacRomanEncoding": "mac_roman",
    "/StandardEncoding": "latin-1",
    "/PDFDocEncoding": "latin-1",
}

#: `<0041> <0042>` y demas: los CMap escriben los codigos en hexadecimal.
_HEX = re.compile(rb"<([0-9A-Fa-f]*)>")
_BFCHAR = re.compile(rb"beginbfchar(.*?)endbfchar", re.DOTALL)
_BFRANGE = re.compile(rb"beginbfrange(.*?)endbfrange", re.DOTALL)
_CODESPACE = re.compile(rb"begincodespacerange(.*?)endcodespacerange", re.DOTALL)
#: Una linea de bfrange con lista: `<lo> <hi> [ <d1> <d2> ... ]`.
_RANGE_WITH_LIST = re.compile(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\[(.*?)\]", re.DOTALL)


@dataclass
class FontMap:
    """Que caracter dibuja cada codigo de una fuente."""

    #: Bytes por codigo: 1 en las fuentes simples, 2 en las compuestas.
    code_size: int = 1
    #: codigo -> texto que representa (normalmente un solo caracter).
    to_unicode: dict[int, str] = field(default_factory=dict)
    #: Cache de la busqueda inversa (texto -> codigo).
    _reverse: dict[str, int | None] = field(default_factory=dict, repr=False)

    def codes(self, raw: bytes) -> list[int]:
        """Parte una cadena del flujo de contenido en codigos."""
        if self.code_size == 1:
            return list(raw)
        # Un byte suelto al final no es un codigo valido: se deja fuera y la
        # cadena no se toca (ver `usable`).
        return [
            int.from_bytes(raw[index : index + 2], "big") for index in range(0, len(raw) - 1, 2)
        ]

    def text_for(self, code: int) -> str | None:
        """Texto del codigo, o None si esta fuente no sabe decirlo."""
        return self.to_unicode.get(code)

    def code_for(self, char: str) -> int | None:
        """Codigo que dibuja ese caracter en esta fuente, si existe.

        El resultado se guarda: se consulta una vez por cada espacio raro que
        aparezca en el documento, y el mapa puede tener miles de entradas.
        """
        if char in self._reverse:
            return self._reverse[char]
        found = next((code for code, text in self.to_unicode.items() if text == char), None)
        self._reverse[char] = found
        return found

    @property
    def usable(self) -> bool:
        return bool(self.to_unicode)


def _hex_to_text(blob: bytes) -> str:
    """`'00410042'` (UTF-16BE) -> `'AB'`."""
    try:
        raw = bytes.fromhex(blob.decode("ascii"))
    except ValueError:
        return ""
    if len(raw) % 2:
        raw += b"\x00"
    try:
        return raw.decode("utf-16-be")
    except UnicodeDecodeError:
        return ""


def _parse_cmap(data: bytes) -> tuple[int, dict[int, str]]:
    """Codigos y texto que declara un CMap `/ToUnicode`."""
    mapping: dict[int, str] = {}

    code_size = 2
    codespace = _CODESPACE.search(data)
    if codespace:
        first = _HEX.search(codespace.group(1))
        if first:
            code_size = max(1, len(first.group(1)) // 2)

    for block in _BFCHAR.findall(data):
        items = _HEX.findall(block)
        for index in range(0, len(items) - 1, 2):
            code = int(items[index] or b"0", 16)
            text = _hex_to_text(items[index + 1])
            if text:
                mapping[code] = text

    for block in _BFRANGE.findall(data):
        # Primero las lineas con lista, y se sacan del bloque para que no
        # confundan al formato de tres valores.
        remainder = block
        for low, _high, values in _RANGE_WITH_LIST.findall(block):
            start = int(low, 16)
            for offset, item in enumerate(_HEX.findall(values)):
                text = _hex_to_text(item)
                if text:
                    mapping[start + offset] = text
        remainder = _RANGE_WITH_LIST.sub(b"", remainder)

        items = _HEX.findall(remainder)
        for index in range(0, len(items) - 2, 3):
            start = int(items[index] or b"0", 16)
            end = int(items[index + 1] or b"0", 16)
            text = _hex_to_text(items[index + 2])
            if not text or end < start or end - start > 0xFFFF:
                continue
            base = ord(text[-1])
            for offset in range(end - start + 1):
                mapping[start + offset] = text[:-1] + chr(base + offset)

    return code_size, mapping


def _simple_font_map(font: pikepdf.Object) -> FontMap:
    """Mapa de una fuente de un byte a partir de su codificacion estandar."""
    encoding = font.get("/Encoding")
    name = None
    if isinstance(encoding, pikepdf.Name):
        name = str(encoding)
    elif encoding is not None and "/BaseEncoding" in encoding:
        name = str(encoding.get("/BaseEncoding"))

    # Sin `/Encoding` la fuente usa la de su propio fichero; `latin-1` acierta
    # en los caracteres que nos interesan (los invisibles de la mitad alta).
    codec = _SIMPLE_ENCODINGS.get(name or "", "latin-1")
    mapping: dict[int, str] = {}
    for code in range(256):
        try:
            mapping[code] = bytes([code]).decode(codec)
        except UnicodeDecodeError:
            continue

    # `/Differences` reasigna codigos a glifos por nombre. No se interpreta,
    # pero sus codigos se quitan del mapa: lo que dibujan es otra cosa.
    if encoding is not None and not isinstance(encoding, pikepdf.Name):
        differences = encoding.get("/Differences")
        if differences is not None:
            current = 0
            for item in differences:
                if isinstance(item, int | float):
                    current = int(item)
                else:
                    mapping.pop(current, None)
                    current += 1

    return FontMap(code_size=1, to_unicode=mapping)


def read_font_map(font: pikepdf.Object) -> FontMap:
    """Mapa de codigos a texto de una fuente del PDF.

    Devuelve un mapa vacio (`usable` False) cuando no hay forma fiable de
    saber que dibuja cada codigo; quien llame debe dejar ese texto en paz.
    """
    try:
        to_unicode = font.get("/ToUnicode")
    except (AttributeError, TypeError):
        return FontMap()

    if to_unicode is not None:
        try:
            code_size, mapping = _parse_cmap(bytes(to_unicode.read_bytes()))
        except (pikepdf.PdfError, AttributeError, ValueError):
            return FontMap()
        if mapping:
            return FontMap(code_size=code_size, to_unicode=mapping)

    subtype = str(font.get("/Subtype") or "")
    if subtype == "/Type0":
        # Compuesta y sin `/ToUnicode`: sus codigos son numeros de glifo sin
        # equivalente conocido. No se toca.
        return FontMap(code_size=2)

    return _simple_font_map(font)
