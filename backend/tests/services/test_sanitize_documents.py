"""Tests del limpiador por formatos: texto plano, OOXML, ODF y PDF.

Los documentos de prueba se construyen aqui a mano, con lo minimo que hace
falta para que sean validos. Asi los tests no dependen de ninguna libreria de
generacion y se ve exactamente que marca lleva cada uno.
"""

from __future__ import annotations

import io
import zipfile

import pytest

from app.core.config import Settings
from app.core.exceptions import (
    CorruptDocumentError,
    DocumentTooLargeError,
    UnsupportedDocumentError,
)
from app.models.sanitize import MarkKind, SanitizeOptions
from app.services.sanitize.service import DocumentSanitizer

#: Texto con una marca de cada familia visible en el informe.
DIRTY_TEXT = (
    "Informe\u200b de prueba\ufe0f con\u00a0espacio no separable, "
    "\u202eoverride bidi\u202c, etiqueta \U000e0041 y v\u00e1li\u00addo.\n"
    "\u00bfSobrevive el espa\u00f1ol? \u00a1S\u00ed! \u2014 Y la raya tambi\u00e9n."
)

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


# -- Constructores de documentos de prueba -----------------------------------


def build_docx(
    *, text: str = DIRTY_TEXT, hidden: str = "marca oculta", custom: bool = True
) -> bytes:
    """Un .docx minimo pero valido, con texto oculto y metadatos."""
    paragraphs = "".join(
        f"<w:p><w:r w:rsidR='00AB12CD'><w:t xml:space='preserve'>{line}</w:t></w:r></w:p>"
        for line in text.splitlines()
    )
    document = (
        f"<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        f"<w:document xmlns:w='{W}' xmlns:xml='http://www.w3.org/XML/1998/namespace'>"
        f"<w:body>{paragraphs}"
        f"<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>{hidden}</w:t></w:r></w:p>"
        f"<w:p><w:r><w:rPr><w:color w:val='FFFFFF'/></w:rPr><w:t>en blanco</w:t></w:r></w:p>"
        f"<w:p><w:r><w:fldChar w:fldCharType='begin'/></w:r>"
        f"<w:r><w:instrText> FILENAME \\p </w:instrText></w:r>"
        f"<w:r><w:fldChar w:fldCharType='end'/></w:r></w:p>"
        f"</w:body></w:document>"
    )
    core = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<cp:coreProperties"
        " xmlns:cp='http://schemas.openxmlformats.org/package/2006/metadata/core-properties'"
        " xmlns:dc='http://purl.org/dc/elements/1.1/'>"
        "<dc:creator>Un autor</dc:creator><dc:title>Con marcas</dc:title>"
        "</cp:coreProperties>"
    )
    overrides = (
        "<Override PartName='/docProps/custom.xml' ContentType='application/"
        "vnd.openxmlformats-officedocument.custom-properties+xml'/>"
        if custom
        else ""
    )
    content_types = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<Types xmlns='http://schemas.openxmlformats.org/package/2006/content-types'>"
        "<Default Extension='rels' ContentType='application/"
        "vnd.openxmlformats-package.relationships+xml'/>"
        "<Override PartName='/word/document.xml' ContentType='application/"
        "vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml'/>"
        f"{overrides}</Types>"
    )
    relationships = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<Relationships xmlns='http://schemas.openxmlformats.org/package/2006/relationships'>"
        "<Relationship Id='rId1' Target='word/document.xml' Type='http://schemas."
        "openxmlformats.org/officeDocument/2006/relationships/officeDocument'/>"
        + (
            "<Relationship Id='rId2' Target='docProps/custom.xml' Type='http://schemas."
            "openxmlformats.org/officeDocument/2006/relationships/custom-properties'/>"
            if custom
            else ""
        )
        + "</Relationships>"
    )

    parts = {
        "[Content_Types].xml": content_types,
        "_rels/.rels": relationships,
        "word/document.xml": document,
        "docProps/core.xml": core,
    }
    if custom:
        parts["docProps/custom.xml"] = (
            "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
            "<Properties xmlns='http://schemas.openxmlformats.org/officeDocument/2006/"
            "custom-properties'><property name='ClienteId'>12345</property></Properties>"
        )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, blob in parts.items():
            archive.writestr(name, blob)
    return buffer.getvalue()


def build_odt(*, text: str = DIRTY_TEXT) -> bytes:
    """Un .odt minimo, con `mimetype` primero y sin comprimir."""
    content = (
        "<?xml version='1.0' encoding='UTF-8'?>"
        "<office:document-content"
        " xmlns:office='urn:oasis:names:tc:opendocument:xmlns:office:1.0'"
        " xmlns:text='urn:oasis:names:tc:opendocument:xmlns:text:1.0'>"
        f"<office:body><office:text><text:p>{text.splitlines()[0]}</text:p>"
        "<office:annotation><text:p>un comentario</text:p></office:annotation>"
        "</office:text></office:body></office:document-content>"
    )
    meta = (
        "<?xml version='1.0' encoding='UTF-8'?>"
        "<office:document-meta"
        " xmlns:office='urn:oasis:names:tc:opendocument:xmlns:office:1.0'"
        " xmlns:meta='urn:oasis:names:tc:opendocument:xmlns:meta:1.0'"
        " xmlns:dc='http://purl.org/dc/elements/1.1/'>"
        "<office:meta><dc:creator>Un autor</dc:creator>"
        "<meta:generator>LibreOffice/25.2</meta:generator></office:meta>"
        "</office:document-meta>"
    )
    manifest = (
        "<?xml version='1.0' encoding='UTF-8'?>"
        "<manifest:manifest"
        " xmlns:manifest='urn:oasis:names:tc:opendocument:xmlns:manifest:1.0'>"
        "<manifest:file-entry manifest:full-path='/'"
        " manifest:media-type='application/vnd.oasis.opendocument.text'/>"
        "<manifest:file-entry manifest:full-path='content.xml'"
        " manifest:media-type='text/xml'/>"
        "<manifest:file-entry manifest:full-path='settings.xml'"
        " manifest:media-type='text/xml'/>"
        "</manifest:manifest>"
    )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            zipfile.ZipInfo("mimetype"),
            "application/vnd.oasis.opendocument.text",
            compress_type=zipfile.ZIP_STORED,
        )
        archive.writestr("META-INF/manifest.xml", manifest)
        archive.writestr("content.xml", content)
        archive.writestr("meta.xml", meta)
        archive.writestr("settings.xml", "<settings/>")
    return buffer.getvalue()


def build_pdf(
    *,
    visible: str = "Informe de prueba",
    invisible: str = "marca invisible del generador",
) -> bytes:
    """Un PDF de una pagina con texto visible, texto invisible y metadatos.

    La fuente declara `WinAnsiEncoding`: con eso el limpiador sabe que dibuja
    cada codigo y puede quitar del texto visible los que son invisibles.
    """
    stream = (
        f"BT /F1 14 Tf 72 720 Td ({visible}) Tj ET\n"
        f"BT /F1 14 Tf 72 690 Td 3 Tr ({invisible}) Tj ET\n"
    ).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R /OpenAction << /S /JavaScript /JS (app.alert(1)) >> >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Producer (Generador) /Creator (modelo) /Keywords (ai-generated) >>",
    ]

    out = bytearray(b"%PDF-1.7\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info 6 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)


# -- Fixtures ----------------------------------------------------------------


@pytest.fixture
def sanitizer(settings: Settings) -> DocumentSanitizer:
    return DocumentSanitizer(settings)


def kinds(report: object) -> set[MarkKind]:
    return {finding.kind for finding in report.findings}  # type: ignore[attr-defined]


# -- Texto plano -------------------------------------------------------------


def test_un_txt_sale_limpio_y_en_utf8(sanitizer: DocumentSanitizer) -> None:
    document = sanitizer.clean(DIRTY_TEXT.encode("utf-8"), "notas.txt")
    text = document.content.decode("utf-8")

    assert "\u200b" not in text
    assert "\u00a0" not in text
    assert "\u00ad" not in text
    assert "\U000e0041" not in text
    # El espanol correcto sigue ahi, raya incluida.
    assert "\u00bfSobrevive el espa\u00f1ol? \u00a1S\u00ed! \u2014" in text
    assert document.filename == "notas-limpio.txt"
    assert document.media_type.startswith("text/plain")


def test_un_txt_en_cp1252_se_convierte_avisando(sanitizer: DocumentSanitizer) -> None:
    report = sanitizer.analyze("ni\u00f1o aqu\u00ed".encode("cp1252"), "viejo.txt")
    assert any("UTF-8" in note for note in report.notes)


def test_el_bom_inicial_se_quita(sanitizer: DocumentSanitizer) -> None:
    document = sanitizer.clean(b"\xef\xbb\xbfhola", "con-bom.txt")
    assert document.content == b"hola"


def test_un_documento_sin_marcas_se_declara_limpio(sanitizer: DocumentSanitizer) -> None:
    report = sanitizer.analyze(b"Texto normal en espanol.", "limpio.txt")
    assert report.clean is True
    assert report.total == 0


# -- OOXML -------------------------------------------------------------------


def test_el_docx_limpio_sigue_siendo_un_docx_valido(sanitizer: DocumentSanitizer) -> None:
    document = sanitizer.clean(build_docx(), "informe.docx")

    with zipfile.ZipFile(io.BytesIO(document.content)) as archive:
        names = archive.namelist()
        assert archive.testzip() is None
        # Requisito del formato: el inventario de tipos va primero.
        assert names[0] == "[Content_Types].xml"
        # La parte eliminada no deja referencias colgando.
        assert "docProps/custom.xml" not in names
        assert "custom.xml" not in archive.read("[Content_Types].xml").decode()
        assert "custom.xml" not in archive.read("_rels/.rels").decode()
        body = archive.read("word/document.xml").decode()
        core = archive.read("docProps/core.xml").decode()

    assert "\u200b" not in body
    assert "\u00a0" not in body
    assert "marca oculta" not in body  # texto oculto fuera
    assert "FILENAME" not in body  # instruccion de campo fuera
    assert "w:rsidR" not in body  # marcas de sesion de edicion fuera
    assert "Un autor" not in core and "Con marcas" not in core
    assert "espa\u00f1ol" in body  # el texto en espanol intacto


def test_el_docx_informa_de_cada_familia(sanitizer: DocumentSanitizer) -> None:
    report = sanitizer.analyze(build_docx(), "informe.docx")
    assert {
        MarkKind.ZERO_WIDTH,
        MarkKind.VARIATION_SELECTOR,
        MarkKind.TAG,
        MarkKind.BIDI_CONTROL,
        MarkKind.SOFT_HYPHEN,
        MarkKind.EXOTIC_SPACE,
        MarkKind.METADATA,
        MarkKind.HIDDEN_TEXT,
        MarkKind.WHITE_TEXT,
    } <= kinds(report)


def test_el_texto_en_blanco_se_avisa_pero_no_se_borra(sanitizer: DocumentSanitizer) -> None:
    document = sanitizer.clean(build_docx(), "informe.docx")
    white = next(f for f in document.report.findings if f.kind is MarkKind.WHITE_TEXT)

    assert white.removed is False
    assert any("blanco" in note for note in document.report.notes)
    with zipfile.ZipFile(io.BytesIO(document.content)) as archive:
        assert "en blanco" in archive.read("word/document.xml").decode()


def test_sin_strip_metadata_los_metadatos_se_quedan(sanitizer: DocumentSanitizer) -> None:
    document = sanitizer.clean(build_docx(), "informe.docx", SanitizeOptions(strip_metadata=False))
    with zipfile.ZipFile(io.BytesIO(document.content)) as archive:
        assert "Un autor" in archive.read("docProps/core.xml").decode()
        assert "docProps/custom.xml" in archive.namelist()


# -- ODF ---------------------------------------------------------------------


def test_el_odt_limpio_conserva_el_mimetype_sin_comprimir(sanitizer: DocumentSanitizer) -> None:
    document = sanitizer.clean(build_odt(), "apuntes.odt")

    with zipfile.ZipFile(io.BytesIO(document.content)) as archive:
        first = archive.infolist()[0]
        assert first.filename == "mimetype"
        assert first.compress_type == zipfile.ZIP_STORED
        assert archive.read("mimetype") == b"application/vnd.oasis.opendocument.text"
        content = archive.read("content.xml").decode()
        meta = archive.read("meta.xml").decode()
        assert "settings.xml" not in archive.namelist()
        # El inventario no puede mencionar lo que ya no esta.
        assert "settings.xml" not in archive.read("META-INF/manifest.xml").decode()

    assert "\u200b" not in content
    assert "un comentario" not in content  # el comentario fuera
    assert "Un autor" not in meta and "LibreOffice" not in meta


# -- PDF ---------------------------------------------------------------------


def test_el_pdf_pierde_metadatos_texto_invisible_y_javascript(
    sanitizer: DocumentSanitizer,
) -> None:
    pypdf = pytest.importorskip("pypdf")
    document = sanitizer.clean(build_pdf(), "informe.pdf")

    reader = pypdf.PdfReader(io.BytesIO(document.content))
    text = reader.pages[0].extract_text() or ""

    assert reader.metadata in (None, {})
    assert "marca invisible del generador" not in text
    assert "Informe de prueba" in text  # lo visible se queda
    assert b"/JavaScript" not in document.content
    assert MarkKind.METADATA in kinds(document.report)
    assert MarkKind.HIDDEN_TEXT in kinds(document.report)


def test_el_pdf_limpia_las_marcas_del_texto_visible(sanitizer: DocumentSanitizer) -> None:
    """Las marcas del texto visible se quitan, no solo se informan.

    Se quita el codigo que dibuja el caracter invisible, no se sustituye texto:
    la linea no se mueve de sitio.
    """
    pypdf = pytest.importorskip("pypdf")
    document = sanitizer.clean(build_pdf(visible="prue\u00adba de espa\u00a0cio"), "informe.pdf")

    soft_hyphen = next(f for f in document.report.findings if f.kind is MarkKind.SOFT_HYPHEN)
    assert soft_hyphen.removed is True

    text = pypdf.PdfReader(io.BytesIO(document.content)).pages[0].extract_text() or ""
    assert "\u00ad" not in text
    assert "\u00a0" not in text
    assert "prueba de espa cio" in text


def test_el_pdf_no_toca_el_texto_de_una_fuente_que_no_puede_leer(
    sanitizer: DocumentSanitizer,
) -> None:
    """Sin saber que dibuja cada codigo no se adivina: se deja y se avisa."""
    pdf = (
        build_pdf()
        .replace(b"/Encoding /WinAnsiEncoding ", b"")
        .replace(b"/Subtype /Type1", b"/Subtype /Type0")
    )
    document = sanitizer.clean(pdf, "informe.pdf")

    assert any("codificacion" in note for note in document.report.notes)


# -- Guardias ----------------------------------------------------------------


def test_se_rechaza_un_formato_no_soportado(sanitizer: DocumentSanitizer) -> None:
    with pytest.raises(UnsupportedDocumentError):
        sanitizer.clean(b"MZ\x90\x00", "programa.exe")


def test_se_rechaza_un_documento_sin_extension(sanitizer: DocumentSanitizer) -> None:
    with pytest.raises(UnsupportedDocumentError):
        sanitizer.clean(b"hola", "documento")


def test_se_rechaza_un_documento_vacio(sanitizer: DocumentSanitizer) -> None:
    with pytest.raises(UnsupportedDocumentError):
        sanitizer.clean(b"", "vacio.txt")


def test_se_rechaza_el_contenido_que_no_coincide_con_la_extension(
    sanitizer: DocumentSanitizer,
) -> None:
    """Un .docx que en realidad no es un ZIP no llega ni a abrirse."""
    with pytest.raises(UnsupportedDocumentError):
        sanitizer.clean(b"esto no es un zip", "falso.docx")
    with pytest.raises(UnsupportedDocumentError):
        sanitizer.clean(b"esto no es un pdf", "falso.pdf")


def test_se_rechaza_un_documento_demasiado_grande(settings: Settings) -> None:
    sanitizer = DocumentSanitizer(settings.model_copy(update={"sanitize_max_size_mb": 1}))
    with pytest.raises(DocumentTooLargeError):
        sanitizer.clean(b"x" * (1024 * 1024 + 1), "grande.txt")


def test_se_rechaza_un_zip_con_demasiadas_partes(settings: Settings) -> None:
    sanitizer = DocumentSanitizer(settings.model_copy(update={"sanitize_max_zip_entries": 2}))
    with pytest.raises(DocumentTooLargeError):
        sanitizer.clean(build_docx(), "muchas-partes.docx")


def test_se_rechaza_un_zip_que_se_expande_demasiado(settings: Settings) -> None:
    """Defensa contra el ZIP preparado para agotar la memoria del servidor."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("bomba.xml", "<a>" + "0" * (3 * 1024 * 1024) + "</a>")

    sanitizer = DocumentSanitizer(settings.model_copy(update={"sanitize_max_expanded_mb": 1}))
    with pytest.raises(DocumentTooLargeError):
        sanitizer.clean(buffer.getvalue(), "bomba.docx")


def test_un_docx_corrupto_da_un_error_de_dominio(settings: Settings) -> None:
    truncated = build_docx()[:200]
    sanitizer = DocumentSanitizer(settings)
    with pytest.raises(CorruptDocumentError):
        sanitizer.clean(truncated, "roto.docx")


def test_las_extensiones_soportadas_incluyen_los_formatos_prometidos(
    sanitizer: DocumentSanitizer,
) -> None:
    assert {".txt", ".md", ".docx", ".odt", ".pdf", ".pptx", ".xlsx"} <= set(
        sanitizer.supported_extensions
    )


def test_el_texto_en_blanco_se_quita_si_se_pide(sanitizer: DocumentSanitizer) -> None:
    document = sanitizer.clean(
        build_docx(), "informe.docx", SanitizeOptions(remove_white_text=True)
    )
    white = next(f for f in document.report.findings if f.kind is MarkKind.WHITE_TEXT)

    assert white.removed is True
    assert not any("blanco" in note for note in document.report.notes)
    with zipfile.ZipFile(io.BytesIO(document.content)) as archive:
        assert "en blanco" not in archive.read("word/document.xml").decode()
