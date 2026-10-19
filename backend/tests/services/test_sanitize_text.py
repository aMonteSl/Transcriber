"""Tests del nucleo de limpieza de texto.

La mitad de estos tests comprueban que algo NO cambia. Eso es intencionado: en
un limpiador, destruir texto legitimo es peor que dejarse una marca.
"""

from __future__ import annotations

import pytest

from app.models.sanitize import MarkKind, SanitizeOptions
from app.services.sanitize.collector import MarkCollector
from app.services.sanitize.text import clean_text, has_marks

SAFE = SanitizeOptions()
AGGRESSIVE = SanitizeOptions(normalize_punctuation=True, normalize_homoglyphs=True)


def clean(text: str, options: SanitizeOptions = SAFE) -> tuple[str, MarkCollector]:
    collector = MarkCollector()
    return clean_text(text, options, collector), collector


# -- Lo que hay que quitar ---------------------------------------------------


@pytest.mark.parametrize(
    ("dirty", "kind"),
    [
        ("ho\u200bla", MarkKind.ZERO_WIDTH),
        ("ho\u200cla", MarkKind.ZERO_WIDTH),
        ("ho\u2060la", MarkKind.ZERO_WIDTH),
        ("ho\u2063la", MarkKind.ZERO_WIDTH),
        ("ho\ufeffla", MarkKind.ZERO_WIDTH),
        ("ho\u3164la", MarkKind.ZERO_WIDTH),
        ("hola\ufe01", MarkKind.VARIATION_SELECTOR),
        ("hola\U000e0100", MarkKind.VARIATION_SELECTOR),
        ("hola\U000e0041", MarkKind.TAG),
        ("ho\u200ela", MarkKind.BIDI_CONTROL),
        ("ho\u202ela", MarkKind.BIDI_CONTROL),
        ("ho\u2066la", MarkKind.BIDI_CONTROL),
        ("ho\u00adla", MarkKind.SOFT_HYPHEN),
        ("hola\ue000", MarkKind.PRIVATE_USE),
        ("hola\ufdd0", MarkKind.NONCHARACTER),
        ("ho\x00la", MarkKind.CONTROL),
        ("ho\x7fla", MarkKind.CONTROL),
    ],
)
def test_los_invisibles_se_borran_y_se_cuentan(dirty: str, kind: MarkKind) -> None:
    cleaned, collector = clean(dirty)
    assert cleaned == "hola"
    assert [finding.kind for finding in collector.findings()] == [kind]
    assert collector.findings()[0].removed is True


@pytest.mark.parametrize(
    "space", ["\u00a0", "\u2003", "\u2009", "\u202f", "\u205f", "\u3000", "\u1680"]
)
def test_los_espacios_raros_pasan_a_espacio_normal(space: str) -> None:
    cleaned, collector = clean(f"dos{space}palabras")
    assert cleaned == "dos palabras"
    assert collector.findings()[0].kind is MarkKind.EXOTIC_SPACE


def test_los_separadores_unicode_pasan_a_salto_de_linea() -> None:
    cleaned, _ = clean("una\u2028linea\u2029otra")
    assert cleaned == "una\nlinea\n\notra"


def test_el_informe_cuenta_lo_que_no_quita() -> None:
    """Con las opciones por defecto la raya se detecta pero no se toca."""
    cleaned, collector = clean("Hola \u2014 adios")
    assert cleaned == "Hola \u2014 adios"
    finding = collector.findings()[0]
    assert finding.kind is MarkKind.TYPOGRAPHY
    assert finding.removed is False


def test_la_puntuacion_solo_se_convierte_si_se_pide() -> None:
    cleaned, _ = clean("\u201cHola\u201d \u2014 que tal\u2026", AGGRESSIVE)
    assert cleaned == '"Hola" - que tal...'


def test_remove_invisible_apagado_conserva_el_caracter_pero_informa() -> None:
    cleaned, collector = clean("ho\u200bla", SanitizeOptions(remove_invisible=False))
    assert cleaned == "ho\u200bla"
    assert collector.findings()[0].removed is False


# -- Lo que NUNCA hay que tocar ---------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "\u00bfComo estas, ni\u00f1o? \u00a1Bien!",
        "\u00abEntre comillas latinas\u00bb",
        "col\u00b7legi",  # ele geminada catalana
        "1.\u00aa planta, n.\u00ba 3, 20 m\u00b2, 15 \u00b0C, 30 \u20ac",
        "\u2014 Hola \u2014dijo \u00e9l\u2014. \u00bfVienes?",
        "camion, accion, pingu\u00efno, M\u00e1laga",
        "col1\tcol2\nfila1\tfila2\r\n",
        "dos  espacios   seguidos",  # no se colapsan: rompen tablas y codigo
        "linea con dos espacios al final  \nsiguiente",  # salto en Markdown
    ],
)
def test_el_espanol_correcto_no_se_toca(text: str) -> None:
    """Puede informarse de la raya o de las comillas, pero no se cambia nada."""
    cleaned, collector = clean(text)
    assert cleaned == text
    assert all(not finding.removed for finding in collector.findings())


@pytest.mark.parametrize(
    "text",
    [
        "\U0001f468\u200d\U0001f469\u200d\U0001f467",  # familia (ZWJ entre emoji)
        "\u2764\ufe0f",  # corazon rojo (VS16 tras emoji)
        "\u2764\ufe0e",  # corazon en presentacion de texto (VS15)
        "\U0001f3f4\U000e0067\U000e0062\U000e0073\U000e0063\U000e0074\U000e007f",  # Escocia
    ],
)
def test_los_emoji_compuestos_sobreviven(text: str) -> None:
    """Sus invisibles son parte del caracter: borrarlos lo rompe."""
    cleaned, collector = clean(text)
    assert cleaned == text
    assert collector.total == 0


def test_un_zwj_fuera_de_un_emoji_si_se_borra() -> None:
    cleaned, collector = clean("ho\u200dla")
    assert cleaned == "hola"
    assert collector.total == 1


@pytest.mark.parametrize(
    "text",
    [
        "\u041c\u043e\u0441\u043a\u0432\u0430 \u0441\u0442\u043e\u043b\u0438\u0446\u0430",
        "\u03a0\u03bb\u03ac\u03c4\u03c9\u03bd \u03ba\u03b1\u03b9 \u0391\u03c1\u03b9\u03c3\u03c4",
    ],
)
def test_el_texto_en_otro_alfabeto_no_es_un_homoglifo(text: str) -> None:
    cleaned, collector = clean(text, AGGRESSIVE)
    assert cleaned == text
    assert collector.total == 0


def test_un_homoglifo_infiltrado_en_palabra_latina_se_detecta() -> None:
    cleaned, collector = clean("\u0441asa bonita")  # c cirilica
    assert cleaned == "\u0441asa bonita"  # por defecto solo se informa
    assert collector.findings()[0].kind is MarkKind.HOMOGLYPH

    cleaned, _ = clean("\u0441asa bonita", AGGRESSIVE)
    assert cleaned == "casa bonita"


def test_el_homoglifo_tambien_se_corrige_en_palabra_con_tilde() -> None:
    cleaned, _ = clean("ca\u043ei\u00f3n", AGGRESSIVE)  # o cirilica
    assert cleaned == "caoi\u00f3n"


def test_las_letras_estilizadas_vuelven_a_ascii() -> None:
    cleaned, collector = clean("\U0001d400\U0001d41a \uff28\uff4f\uff4c\uff41", AGGRESSIVE)
    assert cleaned == "Aa Hola"
    assert collector.findings()[0].kind is MarkKind.STYLED_ASCII


def test_la_enie_descompuesta_se_recompone_y_no_se_pierde() -> None:
    """Los archivos de macOS traen la enie como n + tilde suelta."""
    cleaned, collector = clean("nin\u0303o")
    assert cleaned == "nin\u0303o".replace("n\u0303", "\u00f1")
    assert collector.total == 0


# -- Utilidad ----------------------------------------------------------------


def test_has_marks_distingue_texto_limpio_de_sucio() -> None:
    assert has_marks("ho\u200bla") is True
    assert has_marks("\u00bfque tal, ni\u00f1o?") is False


def test_el_texto_vacio_no_rompe_nada() -> None:
    cleaned, collector = clean("")
    assert cleaned == ""
    assert collector.total == 0
