"""Catalogo de caracteres invisibles y sospechosos (RULESET v1).

Es la unica fuente de verdad sobre QUE se considera una marca y QUE se hace
con ella. El resto del limpiador solo consulta estas tablas.

Tres acciones posibles:

- **borrar**: no aporta nada visible (ancho cero, selectores de variacion,
  bloque de etiquetas, controles bidi, no-caracteres, uso privado).
- **sustituir**: ocupa sitio pero tiene equivalente ASCII (espacios raros,
  separadores de linea; y, solo si se pide, puntuacion tipografica).
- **dejar**: todo lo legitimo en espanol.

BLINDAJE DEL ESPANOL. Estos caracteres no estan en ninguna tabla y por tanto
ninguna opcion puede tocarlos:

    las vocales acentuadas y con dieresis, la enie, los signos de apertura de
    exclamacion e interrogacion, las comillas latinas angulares, el punto
    volado de la ele geminada catalana, los ordinales voladitos, el simbolo
    de grado y el del euro.

La raya (U+2014) y las comillas curvas si estan, pero SOLO en la tabla
opcional de puntuacion, apagada por defecto: en espanol la raya de dialogo y
las comillas inglesas de segundo nivel son correctas, no son marcas.

Las tablas salen de las categorias de Unicode (Cf, Cc, Co, Cn, Zs, Zl, Zp) y
de las listas publicas de los sanitizadores existentes, entre ellos
watermarks-remover (MIT) y veilmark.
"""

from __future__ import annotations

import unicodedata

from app.models.sanitize import MarkKind

#: Version de la tabla de reglas. Va en el informe: una limpieza solo es
#: reproducible si se sabe con que reglas se hizo.
RULESET = "v1"


def _expand(*pairs: tuple[int, int]) -> list[int]:
    """Codepoints de una lista de rangos cerrados."""
    return [cp for low, high in pairs for cp in range(low, high + 1)]


# -- Invisibles: se borran ---------------------------------------------------

#: Ancho cero y uniones o separadores invisibles.
_ZERO_WIDTH = [
    0x200B,  # ZERO WIDTH SPACE
    0x200C,  # ZERO WIDTH NON-JOINER
    0x200D,  # ZERO WIDTH JOINER (excepcion: secuencias de emoji)
    0x2060,  # WORD JOINER
    0x2061,  # FUNCTION APPLICATION
    0x2062,  # INVISIBLE TIMES
    0x2063,  # INVISIBLE SEPARATOR
    0x2064,  # INVISIBLE PLUS
    0x2065,  # sin asignar, ignorable por defecto
    0xFEFF,  # ZERO WIDTH NO-BREAK SPACE (BOM en medio del texto)
    0x180E,  # MONGOLIAN VOWEL SEPARATOR
    0x061C,  # ARABIC LETTER MARK
    0x115F,  # HANGUL CHOSEONG FILLER
    0x1160,  # HANGUL JUNGSEONG FILLER
    0x3164,  # HANGUL FILLER
    0xFFA0,  # HALFWIDTH HANGUL FILLER
    *_expand((0xFFF0, 0xFFF8)),  # reservados ignorables
]

#: Selectores de variacion. El canal de esteganografia mas usado hoy: 256
#: valores por posicion detras de cualquier caracter normal.
_VARIATION_SELECTORS = [
    *_expand((0xFE00, 0xFE0F)),  # VS1..VS16 (VS15 y VS16 tras emoji son validos)
    *_expand((0xE0100, 0xE01EF)),  # VS17..VS256
    *_expand((0x180B, 0x180D)),  # selectores libres mongoles
    0x180F,
]

#: Bloque de etiquetas: replica el ASCII imprimible de forma invisible. Es el
#: vector clasico de inyeccion de instrucciones. Unico uso legitimo: las
#: banderas subnacionales (U+1F3F4 + etiquetas + CANCEL TAG).
_TAGS = _expand((0xE0000, 0xE0FFF))

#: Marcas y anulaciones bidireccionales (el vector llamado Trojan Source).
_BIDI_CONTROLS = [
    0x200E,  # LEFT-TO-RIGHT MARK
    0x200F,  # RIGHT-TO-LEFT MARK
    *_expand((0x202A, 0x202E)),  # LRE, RLE, PDF, LRO, RLO
    *_expand((0x2066, 0x2069)),  # LRI, RLI, FSI, PDI
    *_expand((0x206A, 0x206F)),  # formato deprecado
]

#: Guion opcional: invisible salvo al partir palabra, y rompe las busquedas.
_SOFT_HYPHEN = [0x00AD]

#: Controles C0 y C1 sin funcion en un documento. Se conservan siempre el
#: tabulador (U+0009), el salto de linea (U+000A) y el retorno (U+000D).
_CONTROLS = _expand((0x00, 0x08), (0x0B, 0x0C), (0x0E, 0x1F), (0x7F, 0x9F))

#: Controles de formato de notaciones especializadas (musica, jeroglificos,
#: taquigrafia Duployan). En un documento en espanol no tienen nada que hacer.
_NOTATION_CONTROLS = _expand((0x1D173, 0x1D17A), (0x13430, 0x1343F), (0x1BCA0, 0x1BCA3))

#: No-caracteres: 66 codepoints que Unicode garantiza que nunca seran letras.
_NONCHARACTERS = [
    *_expand((0xFDD0, 0xFDEF)),
    *(plane * 0x10000 + offset for plane in range(17) for offset in (0xFFFE, 0xFFFF)),
]

#: Uso privado: sin significado interoperable, portador trivial de bits. Por
#: tamano se comprueba como rango y no como conjunto.
PRIVATE_USE_RANGES: tuple[tuple[int, int], ...] = (
    (0xE000, 0xF8FF),
    (0xF0000, 0xFFFFD),
    (0x100000, 0x10FFFD),
)

#: codepoint -> familia, para todo lo que se borra (menos el uso privado).
DELETABLE: dict[int, MarkKind] = {}
for _kind, _table in (
    (MarkKind.ZERO_WIDTH, _ZERO_WIDTH),
    (MarkKind.VARIATION_SELECTOR, _VARIATION_SELECTORS),
    (MarkKind.TAG, _TAGS),
    (MarkKind.BIDI_CONTROL, _BIDI_CONTROLS),
    (MarkKind.SOFT_HYPHEN, _SOFT_HYPHEN),
    (MarkKind.CONTROL, _CONTROLS),
    (MarkKind.CONTROL, _NOTATION_CONTROLS),
    (MarkKind.NONCHARACTER, _NONCHARACTERS),
):
    for _cp in _table:
        DELETABLE.setdefault(_cp, _kind)


def deletable_kind(codepoint: int) -> MarkKind | None:
    """Familia de la marca si el caracter debe borrarse; None si no lo es."""
    kind = DELETABLE.get(codepoint)
    if kind is not None:
        return kind
    if codepoint >= 0xE000 and any(low <= codepoint <= high for low, high in PRIVATE_USE_RANGES):
        return MarkKind.PRIVATE_USE
    return None


# -- Sustituibles ------------------------------------------------------------

#: Espacios que no son el espacio ASCII. El no separable (U+00A0) es el que
#: mas dano hace: parece un espacio pero rompe los saltos y las busquedas.
EXOTIC_SPACES: dict[int, str] = dict.fromkeys(
    [
        0x00A0,  # NO-BREAK SPACE
        0x1680,  # OGHAM SPACE MARK
        *_expand((0x2000, 0x200A)),  # EN QUAD .. HAIR SPACE
        0x202F,  # NARROW NO-BREAK SPACE
        0x205F,  # MEDIUM MATHEMATICAL SPACE
        0x3000,  # IDEOGRAPHIC SPACE
    ],
    " ",
)

#: Separadores de linea y de parrafo: casi ningun editor los dibuja como un
#: salto, asi que se convierten en uno de verdad.
LINE_SEPARATORS: dict[int, str] = {0x2028: "\n", 0x2029: "\n\n"}

#: Puntuacion tipografica. OPCIONAL (normalize_punctuation): en espanol la
#: raya de dialogo, los puntos suspensivos y las comillas inglesas de segundo
#: nivel son correctos. Las comillas angulares no estan aqui a proposito.
TYPOGRAPHY: dict[int, str] = {
    0x2010: "-",  # HYPHEN
    0x2011: "-",  # NON-BREAKING HYPHEN
    0x2012: "-",  # FIGURE DASH
    0x2013: "-",  # EN DASH
    0x2014: "-",  # EM DASH (la raya del dialogo)
    0x2015: "-",  # HORIZONTAL BAR
    0x2212: "-",  # MINUS SIGN
    0x2018: "'",  # comilla simple izquierda
    0x2019: "'",  # comilla simple derecha (y apostrofo tipografico)
    0x201A: "'",
    0x201B: "'",
    0x201C: '"',  # comilla doble izquierda
    0x201D: '"',  # comilla doble derecha
    0x201E: '"',
    0x201F: '"',
    0x2026: "...",  # puntos suspensivos
    0x2032: "'",  # PRIME
    0x2033: '"',  # DOUBLE PRIME
    0x2024: ".",  # ONE DOT LEADER (confundible con el punto)
    0x2027: "-",  # HYPHENATION POINT
}

#: Homoglifos cirilicos y griegos: letras que se dibujan como latinas. Marcar
#: un texto cambiando una a latina por una a cirilica no se ve a simple vista.
#: OPCIONAL y solo dentro de palabras por lo demas latinas (ver text.py).
HOMOGLYPHS: dict[int, str] = {
    0x0430: "a",
    0x0435: "e",
    0x043E: "o",
    0x0440: "p",
    0x0441: "c",
    0x0443: "y",
    0x0445: "x",
    0x0455: "s",
    0x0456: "i",
    0x0458: "j",
    0x04BB: "h",
    0x0410: "A",
    0x0412: "B",
    0x0415: "E",
    0x041A: "K",
    0x041C: "M",
    0x041D: "H",
    0x041E: "O",
    0x0420: "P",
    0x0421: "C",
    0x0422: "T",
    0x0423: "Y",
    0x0425: "X",
    0x0405: "S",
    0x0406: "I",
    0x04CF: "l",
    0x0391: "A",
    0x0392: "B",
    0x0395: "E",
    0x0396: "Z",
    0x0397: "H",
    0x0399: "I",
    0x039A: "K",
    0x039C: "M",
    0x039D: "N",
    0x039F: "O",
    0x03A1: "P",
    0x03A4: "T",
    0x03A5: "Y",
    0x03A7: "X",
    0x03B1: "a",
    0x03BF: "o",
    0x03BD: "v",
}


def _compatibility_ascii() -> dict[int, str]:
    """Letras de ancho completo y alfanumericos matematicos a su ASCII.

    La A de ancho completo y las letras estilizadas (negrita matematica,
    cursiva, caligrafica...) son el truco mas comun para disfrazar texto. Su
    equivalente ASCII lo da Unicode por descomposicion de compatibilidad, asi
    que se calcula en vez de teclearlo: si NFKC devuelve un unico caracter
    ASCII imprimible, la sustitucion es segura.

    No se aplica NFKC global a proposito: eso convertiria tambien los metros
    cuadrados, los ordinales voladitos o las ligaduras, correctos en espanol.
    """
    table: dict[int, str] = {}
    for codepoint in (*_expand((0xFF01, 0xFF5E)), *_expand((0x1D400, 0x1D7FF))):
        folded = unicodedata.normalize("NFKC", chr(codepoint))
        if len(folded) == 1 and " " < folded <= "~":
            table[codepoint] = folded
    return table


#: Caracteres de aspecto latino que vienen de otro bloque (ancho completo,
#: alfanumericos matematicos). Se sustituyen con la misma opcion que los
#: homoglifos, porque el problema que resuelven es el mismo.
STYLED_ASCII: dict[int, str] = _compatibility_ascii()


# -- Contexto: excepciones que hay que respetar ------------------------------

#: Base de las secuencias de bandera subnacional (Escocia, Gales...): detras
#: lleva etiquetas legitimas que no se pueden borrar.
FLAG_BASE = 0x1F3F4

#: Selectores de presentacion (texto y emoji) validos detras de un emoji.
EMOJI_VARIATION_SELECTORS = frozenset({0xFE0E, 0xFE0F})


def is_emoji_like(char: str) -> bool:
    """Aproximacion a: este caracter forma parte de un emoji.

    No hace falta la tabla completa de Emoji de Unicode: basta reconocer los
    bloques de simbolos y pictogramas, mas los pocos caracteres antiguos que
    se usan como emoji (simbolos sueltos, indicadores regionales, flechas).
    """
    codepoint = ord(char)
    return (
        0x1F000 <= codepoint <= 0x1FAFF  # pictogramas, emoticonos, banderas
        or 0x2600 <= codepoint <= 0x27BF  # simbolos misc. y dingbats
        or 0x2190 <= codepoint <= 0x21FF  # flechas usadas como emoji
        or 0x2B00 <= codepoint <= 0x2BFF
        or codepoint in {0x203C, 0x2049, 0x2122, 0x2139, 0x3030, 0x303D, 0x3297, 0x3299}
        or codepoint in {0x00A9, 0x00AE}  # los simbolos de copyright y registrado
    )


def describe(codepoint: int) -> str:
    """El numero 8203 se describe como U+200B."""
    return f"U+{codepoint:04X}"


def describe_named(codepoint: int) -> str:
    """Como describe(), anadiendo el nombre de Unicode cuando existe."""
    try:
        return f"{describe(codepoint)} {unicodedata.name(chr(codepoint))}"
    except ValueError:
        return describe(codepoint)
