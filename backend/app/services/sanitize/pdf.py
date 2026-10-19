"""Limpiador de PDF.

Un PDF no guarda parrafos, sino ordenes de dibujo: "coloca esta cadena de
codigos con esta fuente en este punto". Por eso aqui no se reescribe el texto:
se quitan **codigos concretos** de esas cadenas, los que la fuente declara que
dibujan un caracter invisible. Quitar un glifo invisible no mueve nada de
sitio, mientras que sustituir un caracter por otro si descuadraria la linea.

Lo que se limpia:

- metadatos del diccionario Info y del XMP (documento y paginas),
- caracteres invisibles dentro del texto, cuando la fuente permite saber que
  dibuja cada codigo (ver `pdffonts`),
- texto dibujado en modo invisible (el operador `Tr 3`, el de las capas OCR),
- contenido de las capas opcionales que vienen apagadas,
- anotaciones y comentarios,
- JavaScript incrustado, acciones de apertura y acciones automaticas,
- ficheros incrustados,
- objetos huerfanos de ediciones anteriores, al reescribir el fichero.

Lo unico que puede quedarse sin tocar es el texto de una fuente que no declara
su codificacion: ahi no hay forma de saber que dibuja cada codigo y se
prefiere no adivinar. Cuando pasa, el informe lo dice.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field

import pikepdf

from app.models.sanitize import CleanResult, MarkKind, SanitizeOptions
from app.services.sanitize.base import DocumentCleaner
from app.services.sanitize.charsets import EXOTIC_SPACES, deletable_kind
from app.services.sanitize.collector import MarkCollector
from app.services.sanitize.pdffonts import FontMap, read_font_map

#: Operadores que dibujan texto.
_SHOW_TEXT = frozenset({"Tj", "TJ", "'", '"'})

#: Modos de renderizado que no pintan nada: 3 (invisible) y 7 (solo recorte).
_INVISIBLE_MODES = frozenset({3, 7})

#: Operadores que abren un bloque marcado (se cierran con EMC).
_MARKED_OPEN = frozenset({"BDC", "BMC"})


@dataclass
class _Context:
    """Lo que necesita saber el recorrido de un flujo de contenido."""

    options: SanitizeOptions
    collector: MarkCollector
    #: Capas opcionales apagadas, por su identificador de objeto.
    off_groups: set[tuple[int, int]] = field(default_factory=set)
    #: Fuentes cuyo texto no se ha podido interpretar.
    unreadable_fonts: set[str] = field(default_factory=set)
    #: Mapas de fuente ya leidos en este documento.
    fonts: dict[object, FontMap] = field(default_factory=dict)

    @property
    def cleans_text(self) -> bool:
        return self.options.remove_invisible or self.options.normalize_spaces


class PdfCleaner(DocumentCleaner):
    """Limpieza de un PDF sin alterar su maquetacion."""

    extensions = (".pdf",)

    def clean(self, data: bytes, options: SanitizeOptions) -> CleanResult:
        collector = MarkCollector()
        notes: list[str] = []
        context = _Context(options=options, collector=collector)

        with pikepdf.open(io.BytesIO(data)) as pdf:
            if options.strip_metadata:
                self._strip_metadata(pdf, collector, notes)
            if options.remove_hidden_content:
                context.off_groups = self._off_groups(pdf)
                self._remove_annotations(pdf, collector)
                self._remove_scripts(pdf, collector)
                self._remove_embedded_files(pdf, collector)

            if context.cleans_text or options.remove_hidden_content:
                self._walk_content(pdf, context)

            if context.unreadable_fonts:
                notes.append(
                    f"{len(context.unreadable_fonts)} fuente(s) del PDF no declaran su "
                    "codificacion, asi que su texto no se ha podido revisar. Todo lo demas "
                    "(metadatos, texto oculto, anotaciones y scripts) si se ha limpiado."
                )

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

    # -- Objetos del documento ----------------------------------------------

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

    def _off_groups(self, pdf: pikepdf.Pdf) -> set[tuple[int, int]]:
        """Capas opcionales que el documento trae apagadas."""
        properties = pdf.Root.get("/OCProperties")
        default = properties.get("/D") if properties is not None else None
        off = default.get("/OFF") if default is not None else None
        if off is None:
            return set()
        return {group.objgen for group in off if group.objgen != (0, 0)}

    # -- Flujos de contenido -------------------------------------------------

    def _walk_content(self, pdf: pikepdf.Pdf, context: _Context) -> None:
        """Recorre el contenido de cada pagina y de los formularios que dibuja."""
        for page in pdf.pages:
            resources = page.obj.get("/Resources")
            self._process_stream(pdf, page, resources, context)
            # `parse_content_stream` no entra en los formularios que la pagina
            # dibuja, asi que hay que recorrerlos aparte.
            xobjects = resources.get("/XObject") if resources is not None else None
            if xobjects is None:
                continue
            for xobject in xobjects.as_dict().values():
                if xobject.get("/Subtype") != "/Form":
                    continue
                self._process_stream(pdf, xobject, xobject.get("/Resources") or resources, context)

    def _process_stream(
        self,
        pdf: pikepdf.Pdf,
        owner: object,
        resources: pikepdf.Object | None,
        context: _Context,
    ) -> None:
        """Reescribe un flujo de contenido sin lo que no deberia estar ahi."""
        try:
            instructions = pikepdf.parse_content_stream(owner)  # type: ignore[arg-type]
        except (pikepdf.PdfError, TypeError):
            return

        kept: list[tuple[object, pikepdf.Operator]] = []
        font: FontMap | None = None
        mode = 0
        hidden_depth = 0
        changed = False

        for operands, operator in instructions:
            name = str(operator)

            # Dentro de una capa apagada no se conserva nada hasta cerrarla.
            if hidden_depth:
                if name in _MARKED_OPEN:
                    hidden_depth += 1
                elif name == "EMC":
                    hidden_depth -= 1
                changed = True
                continue

            if (
                name == "BDC"
                and context.off_groups
                and self._is_off_layer(operands, resources, context.off_groups)
            ):
                context.collector.add(MarkKind.HIDDEN_TEXT, sample="capa apagada")
                hidden_depth = 1
                changed = True
                continue

            if name == "Tf":
                font = self._font_for(resources, operands, context)
            elif name == "Tr":
                mode = self._render_mode(operands)
            elif name == "ET":
                mode = 0

            if name in _SHOW_TEXT:
                if context.options.remove_hidden_content and mode in _INVISIBLE_MODES:
                    context.collector.add(MarkKind.HIDDEN_TEXT, sample="texto en modo invisible")
                    changed = True
                    continue
                if context.cleans_text and font is not None:
                    operands, touched = self._clean_operands(operands, font, context)
                    changed = changed or touched

            kept.append((operands, operator))

        if not changed:
            return
        new_stream = pdf.make_stream(pikepdf.unparse_content_stream(kept))
        if isinstance(owner, pikepdf.Page):
            owner.Contents = new_stream
        else:
            owner.write(new_stream.read_bytes())  # type: ignore[attr-defined]

    def _render_mode(self, operands: object) -> int:
        try:
            return int(operands[0])  # type: ignore[index]
        except (TypeError, ValueError, IndexError):
            return 0

    def _is_off_layer(
        self,
        operands: object,
        resources: pikepdf.Object | None,
        off_groups: set[tuple[int, int]],
    ) -> bool:
        """Si el bloque marcado pertenece a una capa apagada."""
        try:
            tag, target = operands[0], operands[1]  # type: ignore[index]
        except (TypeError, IndexError):
            return False
        if str(tag) != "/OC":
            return False

        group = target
        if isinstance(target, pikepdf.Name) and resources is not None:
            properties = resources.get("/Properties")
            if properties is None:
                return False
            group = properties.get(str(target))
        try:
            return group is not None and group.objgen in off_groups
        except AttributeError:
            return False

    def _font_for(
        self, resources: pikepdf.Object | None, operands: object, context: _Context
    ) -> FontMap | None:
        """Mapa de la fuente que selecciona un operador `Tf`."""
        if resources is None:
            return None
        try:
            name = str(operands[0])  # type: ignore[index]
        except (TypeError, IndexError):
            return None

        fonts = resources.get("/Font")
        font = fonts.get(name) if fonts is not None else None
        if font is None:
            return None

        key = font.objgen if font.objgen != (0, 0) else id(font)
        cached = context.fonts.get(key)
        if cached is None:
            cached = read_font_map(font)
            context.fonts[key] = cached
        if not cached.usable:
            context.unreadable_fonts.add(f"{name}@{key}")
            return None
        return cached

    # -- Limpieza del texto --------------------------------------------------

    def _clean_operands(
        self, operands: object, font: FontMap, context: _Context
    ) -> tuple[object, bool]:
        """Limpia las cadenas de un operador de texto."""
        changed = False
        result = []
        for operand in operands:  # type: ignore[union-attr]
            if isinstance(operand, pikepdf.String):
                cleaned, touched = self._clean_string(bytes(operand), font, context)
                changed = changed or touched
                result.append(pikepdf.String(cleaned) if touched else operand)
            elif isinstance(operand, pikepdf.Array):
                items = []
                array_changed = False
                for item in operand:
                    if isinstance(item, pikepdf.String):
                        cleaned, touched = self._clean_string(bytes(item), font, context)
                        array_changed = array_changed or touched
                        items.append(pikepdf.String(cleaned) if touched else item)
                    else:
                        items.append(item)
                changed = changed or array_changed
                result.append(pikepdf.Array(items) if array_changed else operand)
            else:
                result.append(operand)
        return (result if changed else operands), changed

    def _clean_string(self, raw: bytes, font: FontMap, context: _Context) -> tuple[bytes, bool]:
        """Quita de la cadena los codigos que dibujan caracteres invisibles."""
        if font.code_size == 2 and len(raw) % 2:
            # Cadena incoherente con la fuente: no se toca.
            return raw, False

        options = context.options
        out = bytearray()
        changed = False
        for code in font.codes(raw):
            text = font.text_for(code)
            if text is None or len(text) != 1:
                out += code.to_bytes(font.code_size, "big")
                continue

            codepoint = ord(text)
            kind = deletable_kind(codepoint)
            if kind is not None:
                context.collector.add_codepoint(kind, codepoint, removed=options.remove_invisible)
                if options.remove_invisible:
                    changed = True
                    continue
                out += code.to_bytes(font.code_size, "big")
                continue

            if codepoint in EXOTIC_SPACES:
                space = font.code_for(" ")
                context.collector.add_codepoint(
                    MarkKind.EXOTIC_SPACE,
                    codepoint,
                    removed=options.normalize_spaces and space is not None,
                )
                if options.normalize_spaces and space is not None:
                    out += space.to_bytes(font.code_size, "big")
                    changed = True
                    continue

            out += code.to_bytes(font.code_size, "big")

        return (bytes(out), True) if changed else (raw, False)
