"""Limpiador de PDF.

AVISO HONESTO, y es la decision de diseno mas importante de este modulo: en un
PDF **no se reescribe el texto visible**. Un PDF no tiene parrafos, tiene
operadores de dibujo con posiciones absolutas y ajustes de kerning ya
calculados, y muchas veces con fuentes incrustadas en subconjunto que solo
contienen los glifos usados. Cambiar un caracter por otro descoloca la linea o
deja un hueco, y el caracter de reemplazo puede no existir en la fuente.

Asi que el PDF se limpia por donde se puede hacer bien, que es mucho:

- metadatos del diccionario Info y del XMP (documento y paginas),
- texto dibujado en modo invisible (el operador `Tr 3`, el de las capas OCR),
- anotaciones y comentarios,
- JavaScript incrustado, acciones de apertura y acciones automaticas,
- ficheros incrustados,
- objetos huerfanos de ediciones anteriores (al reescribir el fichero).

Y lo que no se puede hacer bien **se informa**: si el texto visible contiene
caracteres invisibles, el informe los lista y avisa de que siguen ahi. Para
limpiarlos de verdad hace falta el documento en un formato editable.
"""

from __future__ import annotations

import io

import pikepdf

from app.models.sanitize import CleanResult, MarkKind, SanitizeOptions
from app.services.sanitize.base import DocumentCleaner
from app.services.sanitize.charsets import deletable_kind, describe
from app.services.sanitize.collector import MarkCollector

#: Operadores que dibujan texto.
_SHOW_TEXT = frozenset({"Tj", "TJ", "'", '"'})

#: Modos de renderizado que no pintan nada: 3 (invisible) y 7 (solo recorte).
_INVISIBLE_MODES = frozenset({3, 7})


class PdfCleaner(DocumentCleaner):
    """Limpieza estructural del PDF, sin tocar la maquetacion."""

    extensions = (".pdf",)

    def clean(self, data: bytes, options: SanitizeOptions) -> CleanResult:
        collector = MarkCollector()
        notes: list[str] = []

        with pikepdf.open(io.BytesIO(data)) as pdf:
            if options.strip_metadata:
                self._strip_metadata(pdf, collector, notes)
            if options.remove_hidden_content:
                self._remove_invisible_text(pdf, collector)
                self._remove_annotations(pdf, collector)
                self._remove_scripts(pdf, collector)
                self._remove_embedded_files(pdf, collector)
                self._report_hidden_layers(pdf, collector)

            self._report_text_marks(pdf, options, collector, notes)

            buffer = io.BytesIO()
            # `linearize` reescribe la tabla de referencias y descarta por el
            # camino los objetos que ya no apunta nadie: es lo que borra los
            # restos de las ediciones anteriores del documento.
            pdf.save(buffer, linearize=True)

        return CleanResult(content=buffer.getvalue(), findings=collector.findings(), notes=notes)

    # -- Metadatos ----------------------------------------------------------

    def _strip_metadata(self, pdf: pikepdf.Pdf, collector: MarkCollector, notes: list[str]) -> None:
        """Vacia Info y XMP, del documento y de cada pagina."""
        # El XMP se borra entero y sin abrirlo con `open_metadata`, porque ese
        # metodo CREA el bloque si no existe: a un PDF sin XMP le anadiria uno.
        if "/Metadata" in pdf.Root:
            raw = bytes(pdf.Root["/Metadata"].read_bytes())
            collector.add(MarkKind.METADATA, sample="XMP del documento")
            if b"pdfaid" in raw:
                notes.append(
                    "El documento declaraba conformidad PDF/A: al quitarle el XMP deja de "
                    "cumplir esa norma, aunque se sigue abriendo con normalidad."
                )
            del pdf.Root["/Metadata"]

        # Se lee el Info del trailer directamente: `pdf.docinfo` lo CREA si no
        # existe, y anadirle un diccionario vacio a un PDF que no lo tenia
        # seria justo lo contrario de limpiarlo.
        info = pdf.trailer.get("/Info")
        if info is not None:
            for key in list(info):
                collector.add(MarkKind.METADATA, sample=str(key).lstrip("/"))
            del pdf.trailer["/Info"]

        for number, page in enumerate(pdf.pages, start=1):
            if "/Metadata" in page.obj:
                collector.add(MarkKind.METADATA, sample=f"XMP de la pagina {number}")
                del page.obj["/Metadata"]

    # -- Contenido oculto ---------------------------------------------------

    def _remove_invisible_text(self, pdf: pikepdf.Pdf, collector: MarkCollector) -> None:
        """Quita el texto dibujado en modo invisible de cada flujo de contenido."""
        for page in pdf.pages:
            self._clean_stream_owner(pdf, page, collector)
            # `parse_content_stream` no entra en los formularios que la pagina
            # dibuja, asi que hay que recorrerlos aparte.
            resources = page.obj.get("/Resources")
            xobjects = resources.get("/XObject") if resources is not None else None
            if xobjects is None:
                continue
            for xobject in xobjects.as_dict().values():
                if xobject.get("/Subtype") == "/Form":
                    self._clean_stream_owner(pdf, xobject, collector)

    def _clean_stream_owner(
        self, pdf: pikepdf.Pdf, owner: object, collector: MarkCollector
    ) -> None:
        """Reescribe un flujo de contenido sin su texto invisible."""
        try:
            instructions = pikepdf.parse_content_stream(owner)  # type: ignore[arg-type]
        except (pikepdf.PdfError, TypeError):
            return

        kept: list[tuple[list[object], pikepdf.Operator]] = []
        mode = 0
        removed = 0
        for operands, operator in instructions:
            name = str(operator)
            if name == "Tr":
                try:
                    mode = int(operands[0])
                except (TypeError, ValueError, IndexError):
                    mode = 0
                # El modo se conserva en el flujo: lo que se quita es el texto,
                # no el estado grafico.
            elif name == "ET":
                mode = 0
            elif mode in _INVISIBLE_MODES and name in _SHOW_TEXT:
                removed += 1
                continue
            kept.append((operands, operator))

        if not removed:
            return
        collector.add(MarkKind.HIDDEN_TEXT, sample="texto en modo invisible", count=removed)
        new_stream = pdf.make_stream(pikepdf.unparse_content_stream(kept))
        if isinstance(owner, pikepdf.Page):
            owner.Contents = new_stream
        else:
            owner.write(new_stream.read_bytes())  # type: ignore[attr-defined]

    def _remove_annotations(self, pdf: pikepdf.Pdf, collector: MarkCollector) -> None:
        """Quita anotaciones, comentarios y acciones automaticas de las paginas."""
        for page in pdf.pages:
            annots = page.obj.get("/Annots")
            if annots is not None and len(annots) > 0:
                collector.add(MarkKind.ANNOTATION, sample="/Annots", count=len(annots))
                del page.obj["/Annots"]
            if "/AA" in page.obj:
                collector.add(MarkKind.EMBEDDED_SCRIPT, sample="/AA de pagina")
                del page.obj["/AA"]

    def _remove_scripts(self, pdf: pikepdf.Pdf, collector: MarkCollector) -> None:
        """Quita el JavaScript incrustado y las acciones de apertura."""
        root = pdf.Root
        for key in ("/OpenAction", "/AA"):
            if key in root:
                collector.add(MarkKind.EMBEDDED_SCRIPT, sample=key.lstrip("/"))
                del root[key]
        names = root.get("/Names")
        if names is not None and "/JavaScript" in names:
            collector.add(MarkKind.EMBEDDED_SCRIPT, sample="JavaScript")
            del names["/JavaScript"]

    def _remove_embedded_files(self, pdf: pikepdf.Pdf, collector: MarkCollector) -> None:
        """Quita los ficheros incrustados en el documento."""
        names = pdf.Root.get("/Names")
        if names is not None and "/EmbeddedFiles" in names:
            collector.add(MarkKind.METADATA, sample="ficheros incrustados")
            del names["/EmbeddedFiles"]

    def _report_hidden_layers(self, pdf: pikepdf.Pdf, collector: MarkCollector) -> None:
        """Avisa de las capas apagadas, que llevan contenido que no se ve."""
        properties = pdf.Root.get("/OCProperties")
        if properties is None:
            return
        default = properties.get("/D")
        off = default.get("/OFF") if default is not None else None
        if off is not None and len(off) > 0:
            collector.add(
                MarkKind.HIDDEN_TEXT,
                sample=f"{len(off)} capa(s) apagada(s)",
                count=len(off),
                removed=False,
            )

    # -- Texto: solo informe ------------------------------------------------

    def _report_text_marks(
        self,
        pdf: pikepdf.Pdf,
        options: SanitizeOptions,
        collector: MarkCollector,
        notes: list[str],
    ) -> None:
        """Busca marcas en el texto visible y las lista sin tocarlas."""
        found = self._scan_text(pdf)
        if not found:
            return
        for codepoint, count in sorted(found.items()):
            kind = deletable_kind(codepoint) or MarkKind.ZERO_WIDTH
            collector.add(kind, sample=describe(codepoint), count=count, removed=False)
        notes.append(
            "El texto visible del PDF contiene caracteres invisibles: se listan arriba, "
            "pero NO se han eliminado. Reescribir el texto de un PDF descuadra la "
            "maquetacion. Para quitarlos, limpia el documento en su formato editable "
            "(.docx, .odt o .txt) y vuelve a exportarlo a PDF."
        )

    def _scan_text(self, pdf: pikepdf.Pdf) -> dict[int, int]:
        """Cuenta los caracteres invisibles del texto extraible del PDF."""
        try:
            from pypdf import PdfReader
        except ImportError:  # pragma: no cover - pypdf es dependencia declarada
            return {}

        buffer = io.BytesIO()
        pdf.save(buffer)
        buffer.seek(0)
        counts: dict[int, int] = {}
        try:
            reader = PdfReader(buffer)
            for page in reader.pages:
                for char in page.extract_text() or "":
                    codepoint = ord(char)
                    if deletable_kind(codepoint) is not None:
                        counts[codepoint] = counts.get(codepoint, 0) + 1
        except Exception:
            # Un PDF que no se puede extraer no invalida la limpieza hecha.
            return counts
        return counts
