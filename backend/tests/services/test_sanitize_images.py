"""Tests del limpiador de imagenes.

Las imagenes de prueba se generan con Pillow, que no es dependencia de la
aplicacion (solo de los tests): asi se comprueba con ficheros de verdad que lo
limpio sigue abriendose y que los pixeles no han cambiado ni un bit.
"""

from __future__ import annotations

import io

import pytest

from app.core.config import Settings
from app.models.sanitize import MarkKind, SanitizeOptions
from app.services.sanitize.images import ImageCleaner
from app.services.sanitize.service import DocumentSanitizer
from app.services.sanitize.svg import SvgCleaner

PIL = pytest.importorskip("PIL", reason="Pillow solo esta en las dependencias de desarrollo")

from PIL import Image  # noqa: E402
from PIL.PngImagePlugin import PngInfo  # noqa: E402

#: Payload pegado al final del fichero, detras del marcador de fin.
APPENDED = b"PAYLOAD-ESCONDIDO"


@pytest.fixture
def cleaner() -> ImageCleaner:
    return ImageCleaner()


@pytest.fixture
def sanitizer(settings: Settings) -> DocumentSanitizer:
    return DocumentSanitizer(settings)


def picture() -> Image.Image:
    """Una imagen pequena con pixeles distintos entre si."""
    image = Image.new("RGB", (16, 12))
    for x in range(16):
        for y in range(12):
            image.putpixel((x, y), (x * 16 % 256, y * 20 % 256, 90))
    return image


def exif_with_device() -> Image.Exif:
    exif = Image.Exif()
    exif[0x010F] = "Camara secreta"
    exif[0x0110] = "modelo secreto"
    exif[0x0131] = "programa secreto"
    return exif


def build_png(*, appended: bytes = APPENDED) -> bytes:
    """PNG con los trozos de texto donde los generadores dejan el prompt."""
    info = PngInfo()
    info.add_text("parameters", "un prompt secreto")
    info.add_text("Author", "alguien")
    info.add_itxt("Description", "descripcion secreta")
    buffer = io.BytesIO()
    picture().save(buffer, format="PNG", pnginfo=info)
    return buffer.getvalue() + appended


def build_jpeg(*, appended: bytes = APPENDED) -> bytes:
    buffer = io.BytesIO()
    picture().save(
        buffer, format="JPEG", quality=90, exif=exif_with_device(), comment=b"comentario secreto"
    )
    return buffer.getvalue() + appended


def build_webp() -> bytes:
    buffer = io.BytesIO()
    picture().save(
        buffer, format="WEBP", exif=exif_with_device(), xmp=b"<x:xmpmeta>secreto</x:xmpmeta>"
    )
    return buffer.getvalue()


def build_gif() -> bytes:
    """GIF animado con comentario; el bucle debe sobrevivir."""
    frames = [picture(), picture().rotate(180)]
    buffer = io.BytesIO()
    frames[0].save(
        buffer,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        loop=3,
        duration=120,
        comment=b"comentario secreto",
    )
    return buffer.getvalue()


def pixels(blob: bytes) -> bytes:
    with Image.open(io.BytesIO(blob)) as image:
        return image.convert("RGBA").tobytes()


def kinds(result: object) -> set[MarkKind]:
    return {finding.kind for finding in result.findings}  # type: ignore[attr-defined]


# -- Lo esencial: los pixeles no se tocan ------------------------------------


@pytest.mark.parametrize(
    ("label", "build"),
    [("png", build_png), ("jpeg", build_jpeg), ("webp", build_webp), ("gif", build_gif)],
)
def test_la_imagen_limpia_conserva_los_pixeles(
    cleaner: ImageCleaner, label: str, build: object
) -> None:
    """No se descodifica ni se vuelve a comprimir: el dibujo es el mismo."""
    dirty = build()  # type: ignore[operator]
    result = cleaner.clean(dirty, SanitizeOptions())

    assert pixels(result.content) == pixels(dirty)
    assert len(result.content) < len(dirty)


# -- Metadatos ---------------------------------------------------------------


def test_el_png_pierde_los_trozos_de_texto(cleaner: ImageCleaner) -> None:
    """Es donde los generadores de imagenes dejan el texto de la peticion."""
    result = cleaner.clean(build_png(), SanitizeOptions())

    assert MarkKind.METADATA in kinds(result)
    assert b"prompt secreto" not in result.content
    assert b"parameters" not in result.content


def test_el_jpeg_pierde_el_exif_y_el_comentario(cleaner: ImageCleaner) -> None:
    result = cleaner.clean(build_jpeg(), SanitizeOptions())

    assert b"Camara secreta" not in result.content
    assert b"comentario secreto" not in result.content
    with Image.open(io.BytesIO(result.content)) as image:
        assert not dict(image.getexif())


def test_el_webp_pierde_exif_y_xmp(cleaner: ImageCleaner) -> None:
    result = cleaner.clean(build_webp(), SanitizeOptions())

    assert b"secreto" not in result.content
    assert b"EXIF" not in result.content and b"XMP " not in result.content


def test_el_gif_pierde_el_comentario_pero_sigue_animado(cleaner: ImageCleaner) -> None:
    result = cleaner.clean(build_gif(), SanitizeOptions())

    assert b"comentario secreto" not in result.content
    # El bucle es una extension de aplicacion, como el XMP: solo se quita el
    # que no anima.
    assert b"NETSCAPE2.0" in result.content
    with Image.open(io.BytesIO(result.content)) as image:
        assert image.n_frames == 2


def test_sin_strip_metadata_la_imagen_no_se_toca(cleaner: ImageCleaner) -> None:
    dirty = build_png(appended=b"")
    result = cleaner.clean(dirty, SanitizeOptions(strip_metadata=False))

    assert result.content == dirty


# -- Datos pegados al final --------------------------------------------------


@pytest.mark.parametrize("build", [build_png, build_jpeg])
def test_lo_pegado_tras_el_final_de_la_imagen_se_quita(
    cleaner: ImageCleaner, build: object
) -> None:
    """Un fichero escondido detras del marcador de fin no lo ve ningun visor."""
    result = cleaner.clean(build(), SanitizeOptions())  # type: ignore[operator]

    assert MarkKind.APPENDED_DATA in kinds(result)
    assert APPENDED not in result.content


def test_lo_pegado_se_queda_si_no_se_pide_quitarlo(cleaner: ImageCleaner) -> None:
    result = cleaner.clean(build_png(), SanitizeOptions(remove_hidden_content=False))
    appended = next(f for f in result.findings if f.kind is MarkKind.APPENDED_DATA)

    assert appended.removed is False
    assert APPENDED in result.content


def test_una_imagen_sin_nada_que_quitar_sale_igual(cleaner: ImageCleaner) -> None:
    buffer = io.BytesIO()
    picture().save(buffer, format="PNG")
    clean = buffer.getvalue()

    result = cleaner.clean(clean, SanitizeOptions())
    assert result.content == clean
    assert result.findings == []


def test_el_informe_avisa_de_la_marca_en_los_pixeles(cleaner: ImageCleaner) -> None:
    """Lo que no se puede quitar se dice, no se calla."""
    result = cleaner.clean(build_png(), SanitizeOptions())

    assert any("pixeles" in note for note in result.notes)


# -- SVG ---------------------------------------------------------------------

DIRTY_SVG = (
    "<?xml version='1.0'?>"
    "<svg xmlns='http://www.w3.org/2000/svg' xmlns:inkscape='http://www.inkscape.org/ns'"
    " width='100' height='50' inkscape:version='1.2' onload='alert(1)'>"
    "<!-- comentario secreto -->"
    "<metadata>autor secreto</metadata>"
    "<script>fetch('http://malo')</script>"
    "<text x='5' y='20'>Hola\u200b mundo\u00a0visible</text>"
    "<text x='5' y='40' style='display:none'>texto secreto oculto</text>"
    "<rect width='100' height='50' fill='#123456'/>"
    "</svg>"
).encode()


def test_el_svg_pierde_scripts_metadatos_y_lo_oculto() -> None:
    result = SvgCleaner().clean(DIRTY_SVG, SanitizeOptions())
    out = result.content.decode()

    assert "<script" not in out and "onload" not in out
    assert "secreto" not in out
    assert "inkscape:version" not in out
    assert {MarkKind.EMBEDDED_SCRIPT, MarkKind.METADATA, MarkKind.HIDDEN_TEXT} <= kinds(result)


def test_el_svg_conserva_lo_que_dibuja_y_limpia_su_texto() -> None:
    result = SvgCleaner().clean(DIRTY_SVG, SanitizeOptions())
    out = result.content.decode()

    assert "<rect" in out and 'fill="#123456"' in out
    assert "Hola mundo visible" in out  # sin el ancho cero ni el espacio raro
    assert "\u200b" not in out and "\u00a0" not in out


def test_un_svg_que_no_es_xml_valido_se_devuelve_intacto() -> None:
    roto = b"<svg><text>sin cerrar"
    result = SvgCleaner().clean(roto, SanitizeOptions())

    assert result.content == roto
    assert result.notes


# -- Integracion con el servicio ---------------------------------------------


def test_el_servicio_admite_las_imagenes(sanitizer: DocumentSanitizer) -> None:
    assert {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"} <= set(sanitizer.supported_extensions)


def test_el_servicio_limpia_una_foto_y_propone_su_nombre(
    sanitizer: DocumentSanitizer,
) -> None:
    document = sanitizer.clean(build_jpeg(), "foto del viaje.jpg")

    assert document.filename == "foto del viaje-limpio.jpg"
    assert document.media_type == "image/jpeg"
    assert document.report.removed > 0


def test_una_imagen_que_no_es_lo_que_dice_su_extension_se_rechaza(
    sanitizer: DocumentSanitizer,
) -> None:
    from app.core.exceptions import UnsupportedDocumentError

    with pytest.raises(UnsupportedDocumentError):
        sanitizer.clean(b"no soy un png", "falsa.png")
