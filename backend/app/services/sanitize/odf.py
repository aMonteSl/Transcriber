"""Limpiador de los formatos de LibreOffice (.odt, .ods, .odp).

Mismo patron que OOXML (ZIP de XML) con dos diferencias que importan:

1. La entrada `mimetype` tiene que ir **primera y sin comprimir**, o el
   fichero deja de identificarse como ODF.
2. El inventario del paquete esta en `META-INF/manifest.xml`: si se elimina
   una parte hay que quitarla tambien de ahi.

Como en OOXML, el paquete no se regenera: se reescriben solo las partes que
cambian y el resto de las entradas se copian byte a byte.
"""

from __future__ import annotations

import io
import zipfile

from lxml import etree

from app.models.sanitize import CleanResult, MarkKind, SanitizeOptions
from app.services.sanitize.base import DocumentCleaner
from app.services.sanitize.collector import MarkCollector
from app.services.sanitize.text import clean_text

OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
MANIFEST = "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"

#: Partes que se eliminan enteras.
_METADATA_PARTS = frozenset({"settings.xml"})
_THUMBNAIL_PREFIX = "Thumbnails/"

#: Elementos de contenido que esconden informacion: comentarios, revisiones y
#: el texto borrado que las revisiones conservan.
_ANNOTATIONS = frozenset({"annotation", "annotation-end"})
_TRACKED_CHANGES = frozenset({"tracked-changes", "changed-region"})

#: Campos que resuelven datos del autor o de su equipo.
_LEAKY_FIELDS = frozenset(
    {"file-name", "author-name", "author-initials", "user-defined", "template-name"}
)


def _localname(tag: object) -> str:
    """Nombre del elemento sin el namespace."""
    if not isinstance(tag, str):
        return ""
    return tag.rpartition("}")[2]


class OpenDocumentCleaner(DocumentCleaner):
    """Limpia un paquete ODF conservando su estructura."""

    extensions = (".odt", ".ods", ".odp", ".odg")

    def clean(self, data: bytes, options: SanitizeOptions) -> CleanResult:
        collector = MarkCollector()

        with zipfile.ZipFile(io.BytesIO(data)) as source:
            infos = source.infolist()
            parts = {info.filename: source.read(info.filename) for info in infos}

        dropped: set[str] = set()
        if options.strip_metadata:
            for name in parts:
                if name in _METADATA_PARTS or name.startswith(_THUMBNAIL_PREFIX):
                    collector.add(MarkKind.METADATA, sample=name)
                    dropped.add(name)

        rewritten: dict[str, bytes] = {}
        for name, blob in parts.items():
            if name in dropped or not name.endswith(".xml"):
                continue
            root = self._parse(blob)
            if root is None:
                continue
            if self._clean_part(name, root, options, collector, dropped):
                rewritten[name] = etree.tostring(
                    root, xml_declaration=True, encoding="UTF-8", standalone=True
                )

        if not dropped and not rewritten:
            return CleanResult(content=data, findings=collector.findings(), notes=[])

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
            for info in infos:
                name = info.filename
                if name in dropped:
                    continue
                # `mimetype` debe quedarse tal cual: primera y sin comprimir.
                compression = zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED
                entry = zipfile.ZipInfo(name, date_time=info.date_time)
                entry.compress_type = compression
                entry.external_attr = info.external_attr
                target.writestr(entry, rewritten.get(name, parts[name]))

        return CleanResult(content=buffer.getvalue(), findings=collector.findings(), notes=[])

    def _parse(self, blob: bytes) -> etree._Element | None:
        try:
            parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
            return etree.fromstring(blob, parser)
        except etree.XMLSyntaxError:
            return None

    def _clean_part(
        self,
        name: str,
        root: etree._Element,
        options: SanitizeOptions,
        collector: MarkCollector,
        dropped: set[str],
    ) -> bool:
        """Limpia una parte del paquete. Devuelve si ha cambiado algo."""
        if name == "META-INF/manifest.xml":
            return self._prune_manifest(root, dropped)

        if name == "meta.xml":
            if not options.strip_metadata:
                return False
            meta = root.find(f"{{{OFFICE}}}meta")
            if meta is None or len(meta) == 0:
                return False
            collector.add(MarkKind.METADATA, sample="meta.xml", count=len(meta))
            for child in list(meta):
                meta.remove(child)
            return True

        changed = False
        if options.remove_hidden_content:
            changed |= self._remove_hidden(root, collector)

        # En ODF el texto vive en `element.text` y en `element.tail` de los
        # nodos del cuerpo (un `text:span` en medio de un parrafo parte el
        # texto en dos), asi que hay que limpiar los dos.
        for element in root.iter():
            if element.text:
                cleaned = clean_text(element.text, options, collector)
                if cleaned != element.text:
                    element.text = cleaned
                    changed = True
            if element.tail:
                cleaned = clean_text(element.tail, options, collector)
                if cleaned != element.tail:
                    element.tail = cleaned
                    changed = True
        return changed

    def _remove_hidden(self, root: etree._Element, collector: MarkCollector) -> bool:
        """Quita comentarios, revisiones y campos que resuelven datos del autor."""
        changed = False
        for element in list(root.iter()):
            local = _localname(element.tag)
            if local in _ANNOTATIONS:
                collector.add(MarkKind.ANNOTATION, sample=f"office:{local}")
            elif local in _TRACKED_CHANGES:
                collector.add(MarkKind.HIDDEN_TEXT, sample=f"text:{local}")
            elif local in _LEAKY_FIELDS and element.tag.startswith(f"{{{TEXT}}}"):
                collector.add(MarkKind.METADATA, sample=f"text:{local}")
            elif element.get(f"{{{TEXT}}}display") == "none":
                collector.add(MarkKind.HIDDEN_TEXT, sample="text:display=none")
            else:
                continue
            parent = element.getparent()
            if parent is not None:
                parent.remove(element)
                changed = True
        return changed

    def _prune_manifest(self, root: etree._Element, dropped: set[str]) -> bool:
        """Saca del inventario las partes eliminadas."""
        changed = False
        for entry in list(root.iter(f"{{{MANIFEST}}}file-entry")):
            path = entry.get(f"{{{MANIFEST}}}full-path") or ""
            if path in dropped or (
                path.endswith("/") and any(name.startswith(path) for name in dropped)
            ):
                root.remove(entry)
                changed = True
        return changed
