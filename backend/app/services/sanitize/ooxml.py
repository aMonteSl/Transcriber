"""Limpiador de los formatos de Office (.docx, .xlsx, .pptx).

Un fichero de Office es un ZIP de XML. Se abre, se transforma parte por parte
y se vuelve a cerrar **conservando el orden de las entradas y los binarios tal
cual**: el documento que sale es el que entro menos las marcas, no un
documento regenerado. Por eso no se usa python-docx, que reescribe el paquete
a su manera y puede perder lo que no modela.

Reglas del formato que hay que respetar o Word declara el fichero corrupto:

1. `[Content_Types].xml` tiene que ser la primera entrada del ZIP.
2. Al eliminar una parte hay que eliminar tambien su `Relationship` en el
   `.rels` que la referencia y su `Override` en `[Content_Types].xml`.
3. Al eliminar los comentarios hay que quitar sus referencias dentro del
   documento, no solo la parte que los contiene.
4. El XML no se reindenta: en `document.xml` los espacios cuentan.
"""

from __future__ import annotations

import io
import posixpath
import re
import zipfile

from lxml import etree

from app.models.sanitize import CleanResult, MarkKind, SanitizeOptions
from app.services.sanitize.base import DocumentCleaner
from app.services.sanitize.collector import MarkCollector
from app.services.sanitize.text import clean_text

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"

#: Nodos cuyo texto es texto del documento, en cualquiera de los tres
#: formatos: `w:t` (Word), `a:t` (PowerPoint), `t` (cadenas de Excel).
_TEXT_TAGS = frozenset({"t", "delText"})

#: Instrucciones de campo: no son texto visible, pero llevan rutas locales
#: (FILENAME con modificador de ruta), nombres de autor y propiedades del
#: documento. Se quitan con los `fldChar` que las delimitan, o Word muestra un
#: campo roto; el resultado ya calculado del campo se queda.
_FIELD_TAGS = frozenset({"instrText", "fldSimple", "fldChar"})

#: Partes que son metadatos puros: se eliminan enteras.
_METADATA_PARTS = re.compile(
    r"^(docProps/custom\.xml|docProps/thumbnail\.[^/]+|word/people\.xml|customXml/.*)$"
)

#: Partes de comentarios (y sus satelites modernos).
_COMMENT_PARTS = re.compile(r"^word/comments.*\.xml$|^(ppt|xl)/comments/.*\.xml$")

#: Partes que definen estilos, no contenido: el texto en blanco que haya en
#: ellas es decoracion normal, no una marca.
_STYLE_PARTS = frozenset(
    {
        "word/styles.xml",
        "word/stylesWithEffects.xml",
        "word/numbering.xml",
        "word/theme/theme1.xml",
    }
)

#: Elementos de `settings.xml` que filtran el equipo del autor.
_LEAKY_SETTINGS = frozenset({"attachedTemplate", "mailMerge", "rsids", "proofState"})

#: Marcas de revision: identificadores de sesion de edicion que permiten
#: correlacionar documentos distintos del mismo autor.
_RSID_PREFIX = "rsid"

#: Revisiones (control de cambios). `w:ins` se desenvuelve (el texto insertado
#: se queda), `w:del` se elimina con su contenido (el texto borrado se va de
#: verdad) y los `*Change` guardan el formato anterior.
_REVISION_UNWRAP = frozenset({"ins", "moveTo"})
_REVISION_DROP = frozenset({"del", "moveFrom"})
_REVISION_METADATA = re.compile(r"Change$")

#: Referencias a comentarios dentro del documento.
_COMMENT_REFS = frozenset(
    {"commentRangeStart", "commentRangeEnd", "commentReference", "annotationRef"}
)


def _localname(tag: object) -> str:
    """Nombre del elemento sin el namespace (`{...}t` -> `t`)."""
    if not isinstance(tag, str):
        return ""
    return tag.rpartition("}")[2]


def _drop(element: etree._Element) -> None:
    """Elimina el elemento conservando el texto de cola del hermano anterior."""
    parent = element.getparent()
    if parent is not None:
        parent.remove(element)


def _unwrap(element: etree._Element) -> None:
    """Sustituye el elemento por sus hijos, en su misma posicion."""
    parent = element.getparent()
    if parent is None:
        return
    index = parent.index(element)
    for offset, child in enumerate(list(element)):
        parent.insert(index + offset, child)
    parent.remove(element)


def _is_on(element: etree._Element) -> bool:
    """Si una propiedad conmutable de OOXML esta activada.

    `w:vanish` oculta el texto, pero `w:vanish w:val="0"` hace lo contrario:
    lo vuelve a mostrar. Mirar solo el nombre del elemento es el error clasico.
    """
    value = element.get(f"{{{W}}}val")
    return value is None or value.lower() not in {"0", "false", "off"}


class OfficeCleaner(DocumentCleaner):
    """Limpia un paquete OOXML sin regenerarlo."""

    extensions = (".docx", ".xlsx", ".pptx", ".docm", ".xlsm", ".pptm")

    def clean(self, data: bytes, options: SanitizeOptions) -> CleanResult:
        collector = MarkCollector()
        notes: list[str] = []

        with zipfile.ZipFile(io.BytesIO(data)) as source:
            names = source.namelist()
            parts = {name: source.read(name) for name in names}

        dropped = self._parts_to_drop(names, options, collector)
        rewritten: dict[str, bytes] = {}

        for name in names:
            if name in dropped:
                continue
            if not name.endswith((".xml", ".rels")):
                continue
            tree = self._parse(parts[name])
            if tree is None:
                continue
            changed = self._clean_part(name, tree, options, collector, dropped)
            if changed:
                rewritten[name] = self._serialize(tree)

        if not dropped and not collector:
            return CleanResult(content=data, findings=[], notes=notes)

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
            for name in names:
                if name in dropped:
                    continue
                target.writestr(name, rewritten.get(name, parts[name]))

        findings = collector.findings()
        if any(finding.kind is MarkKind.WHITE_TEXT and not finding.removed for finding in findings):
            notes.append(
                "Hay texto escrito en blanco. No se borra por defecto porque sobre un fondo "
                "oscuro o una imagen se lee perfectamente: seria borrar contenido visible. "
                "Marca la opcion Texto en blanco si quieres quitarlo."
            )
        return CleanResult(content=buffer.getvalue(), findings=findings, notes=notes)

    # -- Partes del paquete -------------------------------------------------

    def _parts_to_drop(
        self, names: list[str], options: SanitizeOptions, collector: MarkCollector
    ) -> set[str]:
        """Partes que se eliminan enteras, segun las opciones."""
        dropped: set[str] = set()
        for name in names:
            if options.strip_metadata and _METADATA_PARTS.match(name):
                collector.add(MarkKind.METADATA, sample=name)
                dropped.add(name)
            elif options.remove_hidden_content and _COMMENT_PARTS.match(name):
                collector.add(MarkKind.ANNOTATION, sample=name)
                dropped.add(name)
        return dropped

    def _parse(self, blob: bytes) -> etree._ElementTree | None:
        """Parsea una parte XML; None si no es XML valido (no se toca)."""
        try:
            parser = etree.XMLParser(
                resolve_entities=False, no_network=True, huge_tree=False, recover=False
            )
            return etree.ElementTree(etree.fromstring(blob, parser))
        except etree.XMLSyntaxError:
            return None

    def _serialize(self, tree: etree._ElementTree) -> bytes:
        """XML de vuelta a bytes, sin reindentar y con la declaracion de OOXML."""
        return etree.tostring(tree, xml_declaration=True, encoding="UTF-8", standalone=True)

    def _clean_part(
        self,
        name: str,
        tree: etree._ElementTree,
        options: SanitizeOptions,
        collector: MarkCollector,
        dropped: set[str],
    ) -> bool:
        """Limpia una parte. Devuelve si ha cambiado algo."""
        root = tree.getroot()

        if name == "[Content_Types].xml":
            return self._prune_content_types(root, dropped)
        if name.endswith(".rels"):
            return self._prune_relationships(name, root, dropped)
        if name in {"docProps/core.xml", "docProps/app.xml"}:
            if not options.strip_metadata or len(root) == 0:
                return False
            collector.add(MarkKind.METADATA, sample=name, count=len(root))
            for child in list(root):
                root.remove(child)
            return True

        return self._clean_document_part(name, root, options, collector)

    def _clean_document_part(
        self,
        name: str,
        root: etree._Element,
        options: SanitizeOptions,
        collector: MarkCollector,
    ) -> bool:
        """Texto, texto oculto, revisiones, campos y marcas de sesion."""
        changed = False

        if options.remove_hidden_content:
            changed |= self._remove_hidden_runs(root, collector)
            changed |= self._resolve_revisions(root, collector)
            changed |= self._remove_comment_refs(root, collector)
            changed |= self._flatten_fields(root, collector)

        if options.strip_metadata:
            changed |= self._strip_session_marks(root, collector)

        changed |= self._handle_white_text(name, root, options, collector)

        for element in root.iter():
            if _localname(element.tag) not in _TEXT_TAGS or not element.text:
                continue
            cleaned = clean_text(element.text, options, collector)
            if cleaned != element.text:
                element.text = cleaned
                changed = True

        return changed

    def _remove_hidden_runs(self, root: etree._Element, collector: MarkCollector) -> bool:
        """Quita los fragmentos marcados como texto oculto (`w:vanish`)."""
        changed = False
        for vanish in list(root.iter(f"{{{W}}}vanish")):
            if not _is_on(vanish):
                continue
            run = vanish.getparent()
            while run is not None and _localname(run.tag) != "r":
                run = run.getparent()
            target = run if run is not None else vanish
            collector.add(MarkKind.HIDDEN_TEXT, sample="w:vanish")
            _drop(target)
            changed = True
        return changed

    def _resolve_revisions(self, root: etree._Element, collector: MarkCollector) -> bool:
        """Acepta el control de cambios: lo insertado se queda, lo borrado se va."""
        changed = False
        for element in list(root.iter()):
            local = _localname(element.tag)
            if local in _REVISION_UNWRAP:
                collector.add(MarkKind.HIDDEN_TEXT, sample=f"w:{local}")
                _unwrap(element)
                changed = True
            elif local in _REVISION_DROP:
                collector.add(MarkKind.HIDDEN_TEXT, sample=f"w:{local}")
                _drop(element)
                changed = True
            elif _REVISION_METADATA.search(local) and local != "Change":
                _drop(element)
                changed = True
        return changed

    def _remove_comment_refs(self, root: etree._Element, collector: MarkCollector) -> bool:
        """Quita las referencias a comentarios que quedarian apuntando a nada."""
        changed = False
        for element in list(root.iter()):
            if _localname(element.tag) in _COMMENT_REFS:
                collector.add(MarkKind.ANNOTATION, sample=_localname(element.tag))
                _drop(element)
                changed = True
        return changed

    def _flatten_fields(self, root: etree._Element, collector: MarkCollector) -> bool:
        """Elimina las instrucciones de campo, dejando su resultado ya calculado."""
        changed = False
        for element in list(root.iter()):
            local = _localname(element.tag)
            if local not in _FIELD_TAGS:
                continue
            instruction = element.text or element.get(f"{{{W}}}instr") or ""
            collector.add(MarkKind.HIDDEN_TEXT, sample=instruction.strip()[:40] or local)
            if local == "fldSimple":
                _unwrap(element)
            else:
                _drop(element)
            changed = True
        return changed

    def _strip_session_marks(self, root: etree._Element, collector: MarkCollector) -> bool:
        """Quita los rsid y los ajustes que filtran rutas del equipo del autor."""
        changed = False
        rsids = 0
        for element in list(root.iter()):
            if _localname(element.tag) in _LEAKY_SETTINGS:
                collector.add(MarkKind.METADATA, sample=_localname(element.tag))
                _drop(element)
                changed = True
                continue
            for attribute in list(element.attrib):
                if _localname(attribute).startswith(_RSID_PREFIX):
                    del element.attrib[attribute]
                    rsids += 1
        if rsids:
            collector.add(MarkKind.METADATA, sample="w:rsid", count=rsids)
            changed = True
        return changed

    def _handle_white_text(
        self,
        name: str,
        root: etree._Element,
        options: SanitizeOptions,
        collector: MarkCollector,
    ) -> bool:
        """Texto escrito en blanco: se avisa siempre y se quita si se pide.

        No se quita por defecto porque sobre un fondo oscuro o una imagen ese
        texto se lee perfectamente, y borrarlo seria borrar contenido visible.
        Solo se mira el formato directo de un fragmento con texto: las
        definiciones de estilo llevan muchisimos blancos (los titulos sobre
        fondo de color) y contarlas convertiria el informe en ruido.
        """
        if name in _STYLE_PARTS or "/theme/" in name:
            return False

        changed = False
        for color in list(root.iter(f"{{{W}}}color")):
            if (color.get(f"{{{W}}}val") or "").upper() not in {"FFFFFF", "FFF"}:
                continue
            properties = color.getparent()
            run = properties.getparent() if properties is not None else None
            if run is None or _localname(run.tag) != "r":
                continue
            collector.add(
                MarkKind.WHITE_TEXT,
                sample="texto en blanco",
                removed=options.remove_white_text,
            )
            if options.remove_white_text:
                _drop(run)
                changed = True
        return changed

    # -- Coherencia del paquete ---------------------------------------------

    def _prune_content_types(self, root: etree._Element, dropped: set[str]) -> bool:
        """Quita el `Override` de las partes eliminadas."""
        changed = False
        for override in list(root.iter(f"{{{CT}}}Override")):
            part = (override.get("PartName") or "").lstrip("/")
            if part in dropped:
                root.remove(override)
                changed = True
        return changed

    def _prune_relationships(self, name: str, root: etree._Element, dropped: set[str]) -> bool:
        """Quita las relaciones que apuntan a partes eliminadas."""
        base = posixpath.dirname(posixpath.dirname(name))
        changed = False
        for relationship in list(root.iter(f"{{{PR}}}Relationship")):
            if relationship.get("TargetMode") == "External":
                continue
            target = relationship.get("Target") or ""
            resolved = posixpath.normpath(posixpath.join(base, target)).lstrip("/")
            if resolved in dropped:
                root.remove(relationship)
                changed = True
        return changed
