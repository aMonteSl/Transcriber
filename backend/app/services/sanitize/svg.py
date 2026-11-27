"""Limpiador de SVG.

Un SVG es la imagen rara de la familia: no es un contenedor binario, es un
documento XML. Eso significa que puede llevar, ademas de los metadatos de
siempre, todo lo que lleva un texto (caracteres invisibles dentro de sus
etiquetas de texto) y cosas que una imagen no deberia tener: comentarios con
el historial de edicion, bloques `<metadata>` con RDF, scripts y manejadores
de eventos que se ejecutan al abrirlo en un navegador.

Se limpia con el mismo nucleo de texto que el resto, mas las reglas propias
del formato. La imagen no se redibuja: se reescribe el XML quitando lo que
sobra.
"""

from __future__ import annotations

from lxml import etree

from app.models.sanitize import CleanResult, MarkKind, SanitizeOptions
from app.services.sanitize.base import DocumentCleaner
from app.services.sanitize.collector import MarkCollector
from app.services.sanitize.text import clean_text

SVG = "http://www.w3.org/2000/svg"

#: Elementos que son metadatos, no dibujo.
_METADATA_TAGS = frozenset({"metadata", "desc", "title"})

#: Elementos que ejecutan codigo al abrir la imagen en un navegador.
_SCRIPT_TAGS = frozenset({"script", "handler"})

#: Namespaces que solo meten informacion de la herramienta que lo genero
#: (Inkscape, Sodipodi, Adobe) y que ningun visor necesita para dibujar.
_TOOL_NAMESPACES = ("inkscape", "sodipodi", "adobe", "illustrator", "graph", "sketch")

#: Elementos con los que se esconde contenido a la vista.
_HIDDEN_STYLES = ("display:none", "visibility:hidden", "opacity:0")


def _localname(tag: object) -> str:
    """Nombre del elemento sin el namespace."""
    if not isinstance(tag, str):
        return ""
    return tag.rpartition("}")[2]


def _drop(element: etree._Element) -> None:
    parent = element.getparent()
    if parent is not None:
        parent.remove(element)


class SvgCleaner(DocumentCleaner):
    """Limpia un SVG conservando lo que dibuja."""

    extensions = (".svg",)

    def clean(self, data: bytes, options: SanitizeOptions) -> CleanResult:
        collector = MarkCollector()
        try:
            parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
            root = etree.fromstring(data, parser)
        except etree.XMLSyntaxError:
            # Un SVG que no es XML valido no se toca: no hay forma de
            # reescribirlo sin riesgo de romperlo del todo.
            return CleanResult(content=data, findings=[], notes=["El SVG no es XML valido."])

        self._clean_tree(root, options, collector)

        if not collector.total:
            return CleanResult(content=data, findings=[], notes=[])
        cleaned = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
        return CleanResult(content=cleaned, findings=collector.findings(), notes=[])

    def _clean_tree(
        self, root: etree._Element, options: SanitizeOptions, collector: MarkCollector
    ) -> None:
        for element in list(root.iter()):
            if isinstance(element, etree._Comment):
                if options.strip_metadata:
                    collector.add(MarkKind.METADATA, sample="comentario XML")
                    _drop(element)
                continue

            name = _localname(element.tag)
            if name in _SCRIPT_TAGS and options.remove_hidden_content:
                collector.add(MarkKind.EMBEDDED_SCRIPT, sample=f"<{name}>")
                _drop(element)
                continue
            if name in _METADATA_TAGS and options.strip_metadata:
                collector.add(MarkKind.METADATA, sample=f"<{name}>")
                _drop(element)
                continue
            if options.remove_hidden_content and self._is_hidden(element):
                collector.add(MarkKind.HIDDEN_TEXT, sample=f"<{name}> oculto")
                _drop(element)
                continue

            self._clean_attributes(element, options, collector)
            self._clean_text(element, options, collector)

    def _is_hidden(self, element: etree._Element) -> bool:
        """Si el elemento esta puesto para que no se vea."""
        if element.get("display") == "none" or element.get("visibility") == "hidden":
            return True
        style = (element.get("style") or "").replace(" ", "").lower()
        return any(hidden in style for hidden in _HIDDEN_STYLES)

    def _clean_attributes(
        self, element: etree._Element, options: SanitizeOptions, collector: MarkCollector
    ) -> None:
        """Quita manejadores de eventos y atributos de la herramienta de dibujo."""
        for attribute in list(element.attrib):
            if not isinstance(attribute, str):
                continue
            local = _localname(attribute)
            if local.startswith("on") and options.remove_hidden_content:
                collector.add(MarkKind.EMBEDDED_SCRIPT, sample=local)
                del element.attrib[attribute]
            elif options.strip_metadata and any(
                tool in attribute.lower() for tool in _TOOL_NAMESPACES
            ):
                collector.add(MarkKind.METADATA, sample=local)
                del element.attrib[attribute]

    def _clean_text(
        self, element: etree._Element, options: SanitizeOptions, collector: MarkCollector
    ) -> None:
        """Limpia el texto dibujado por el SVG, con el nucleo de siempre."""
        if element.text:
            cleaned = clean_text(element.text, options, collector)
            if cleaned != element.text:
                element.text = cleaned
        if element.tail:
            cleaned = clean_text(element.tail, options, collector)
            if cleaned != element.tail:
                element.tail = cleaned
