"""Limpiador de imagenes: PNG, JPEG, WebP y GIF.

En una imagen las marcas no estan en los pixeles sino **alrededor** de ellos.
Todos estos formatos son contenedores: una secuencia de trozos con nombre, de
los cuales solo unos pocos dibujan la imagen. El resto lleva la camara con su
numero de serie, la fecha, las coordenadas GPS del sitio donde se hizo la
foto, el programa que la genero, el texto con el que se pidio a una IA que la
dibujara, una miniatura de ANTES de recortarla y, cada vez mas, un manifiesto
de credenciales de contenido (C2PA) que dice de donde sale.

Por eso aqui no se descodifica ni se vuelve a codificar la imagen: se copian
los trozos que dibujan y se tiran los demas. Los pixeles salen **identicos**,
byte a byte, sin perder una pizca de calidad.

Lo que no se puede quitar asi se dice en el informe: una marca de agua metida
en los propios pixeles (del estilo de SynthID) sobrevive a esto, porque no
vive en los metadatos sino en el dibujo.
"""

from __future__ import annotations

import struct

from app.models.sanitize import CleanResult, MarkKind, SanitizeOptions
from app.services.sanitize.base import DocumentCleaner
from app.services.sanitize.collector import MarkCollector

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

#: Trozos de un PNG que hacen falta para dibujarlo (o para animarlo, en el
#: caso de APNG) y para que los colores salgan bien. Todo lo demas sobra.
_PNG_KEEP = frozenset(
    {
        b"IHDR",  # cabecera
        b"PLTE",  # paleta
        b"IDAT",  # los pixeles
        b"IEND",  # final
        b"tRNS",  # transparencia
        b"gAMA",
        b"cHRM",
        b"sRGB",
        b"iCCP",  # perfil de color
        b"sBIT",
        b"bKGD",
        b"pHYs",  # densidad (tamano de impresion)
        b"hIST",
        b"sPLT",
        b"cICP",
        b"mDCv",
        b"cLLi",
        b"acTL",  # animacion (APNG)
        b"fcTL",
        b"fdAT",
    }
)

#: Trozos de texto de un PNG. Es donde los generadores de imagen por IA dejan
#: el texto con el que se pidio la imagen, y los editores el nombre del autor.
_PNG_TEXT = frozenset({b"tEXt", b"zTXt", b"iTXt"})

#: Manifiesto de credenciales de contenido (C2PA).
_PNG_PROVENANCE = frozenset({b"caBX"})

#: Marcadores JPEG sin longitud (no llevan datos detras).
_JPEG_STANDALONE = frozenset({0xD8, 0xD9, 0x01, *range(0xD0, 0xD8)})

#: Segmentos JPEG que se conservan: los que describen como descodificar la
#: imagen, mas el perfil de color (APP2/ICC) y la cabecera de Adobe (APP14),
#: sin la cual algunos JPEG salen con los colores invertidos.
_JPEG_KEEP = frozenset(
    {
        0xDB,  # tablas de cuantizacion
        0xC4,  # tablas Huffman
        0xDD,  # intervalo de reinicio
        0xDA,  # inicio del barrido (los pixeles)
        0xEE,  # APP14 (Adobe)
        *range(0xC0, 0xD0),  # SOFn
    }
)

#: Trozos de un WebP que dibujan o dan color.
_WEBP_KEEP = frozenset({b"VP8 ", b"VP8L", b"VP8X", b"ALPH", b"ANIM", b"ANMF", b"ICCP"})

#: Bits de la cabecera VP8X que anuncian metadatos (EXIF y XMP).
_VP8X_EXIF = 0x08
_VP8X_XMP = 0x04

#: Extensiones GIF: comentario, aplicacion, control grafico y texto.
_GIF_COMMENT = 0xFE
_GIF_APPLICATION = 0xFF
#: La unica extension de aplicacion que se conserva: la del bucle de la
#: animacion. Las demas (XMP, perfiles de color) son metadatos.
_GIF_LOOP = b"NETSCAPE2.0"


class ImageCleaner(DocumentCleaner):
    """Quita metadatos y anadidos de una imagen sin tocar sus pixeles."""

    extensions = (".png", ".jpg", ".jpeg", ".webp", ".gif")

    def clean(self, data: bytes, options: SanitizeOptions) -> CleanResult:
        collector = MarkCollector()
        notes: list[str] = []

        if data.startswith(PNG_SIGNATURE):
            cleaned = self._clean_png(data, options, collector)
        elif data.startswith(b"\xff\xd8"):
            cleaned = self._clean_jpeg(data, options, collector)
        elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
            cleaned = self._clean_webp(data, options, collector)
        elif data.startswith(b"GIF8"):
            cleaned = self._clean_gif(data, options, collector)
        else:
            cleaned = data

        if any(finding.kind is MarkKind.PROVENANCE for finding in collector.findings()):
            notes.append(
                "La imagen traia credenciales de contenido (C2PA), el manifiesto que dice "
                "con que se genero o se edito. Se ha quitado."
            )
        notes.append(
            "Los pixeles salen intactos: no se vuelve a comprimir la imagen. Por eso una "
            "marca de agua escondida en los propios pixeles (las que incrusta un generador "
            "de imagenes) seguiria ahi: no vive en los metadatos y quitarla exigiria "
            "repintar la imagen."
        )
        return CleanResult(content=cleaned, findings=collector.findings(), notes=notes)

    # -- PNG -----------------------------------------------------------------

    def _clean_png(self, data: bytes, options: SanitizeOptions, collector: MarkCollector) -> bytes:
        """Copia los trozos que dibujan y descarta los demas."""
        out = bytearray(PNG_SIGNATURE)
        offset = len(PNG_SIGNATURE)
        end = len(data)

        while offset + 8 <= end:
            (length,) = struct.unpack(">I", data[offset : offset + 4])
            kind = data[offset + 4 : offset + 8]
            total = 12 + length  # longitud + nombre + datos + CRC
            if length > end or offset + total > end:
                break
            chunk = data[offset : offset + total]
            offset += total

            if kind in _PNG_KEEP:
                out += chunk
            elif kind in _PNG_PROVENANCE:
                if options.strip_metadata:
                    collector.add(MarkKind.PROVENANCE, sample="C2PA (caBX)")
                else:
                    out += chunk
            elif options.strip_metadata:
                collector.add(MarkKind.METADATA, sample=self._png_sample(kind, chunk[8:-4]))
            else:
                out += chunk

            if kind == b"IEND":
                break

        out += self._trailing(data[offset:], options, collector)
        return bytes(out) if collector.total else data

    def _png_sample(self, kind: bytes, payload: bytes) -> str:
        """Nombre del trozo y, en los de texto, la palabra clave que lleva."""
        name = kind.decode("ascii", "replace")
        if kind not in _PNG_TEXT:
            return name
        keyword = payload.split(b"\x00", 1)[0][:40].decode("latin-1", "replace")
        return f"{name}: {keyword}" if keyword else name

    # -- JPEG ----------------------------------------------------------------

    def _clean_jpeg(self, data: bytes, options: SanitizeOptions, collector: MarkCollector) -> bytes:
        """Copia los segmentos necesarios y tira los de metadatos."""
        out = bytearray(b"\xff\xd8")
        offset = 2
        end = len(data)

        while offset + 4 <= end:
            if data[offset] != 0xFF:
                break
            marker = data[offset + 1]
            if marker in _JPEG_STANDALONE:
                out += data[offset : offset + 2]
                offset += 2
                continue

            (length,) = struct.unpack(">H", data[offset + 2 : offset + 4])
            if length < 2 or offset + 2 + length > end:
                break
            segment = data[offset : offset + 2 + length]
            payload = data[offset + 4 : offset + 2 + length]
            offset += 2 + length

            if marker == 0xDA:
                # Inicio del barrido: a partir de aqui son los pixeles. Se
                # copian tal cual hasta el final de la imagen.
                out += segment
                closing = data.rfind(b"\xff\xd9")
                if closing < offset:
                    out += data[offset:]
                    return bytes(out)
                out += data[offset : closing + 2]
                out += self._trailing(data[closing + 2 :], options, collector)
                return bytes(out) if collector.total else data

            if self._jpeg_keeps(marker, payload) or not options.strip_metadata:
                out += segment
            elif self._jpeg_provenance(marker, payload):
                collector.add(MarkKind.PROVENANCE, sample="C2PA (APP11)")
            else:
                collector.add(MarkKind.METADATA, sample=self._jpeg_sample(marker, payload))

        return bytes(out) if collector.total else data

    def _jpeg_keeps(self, marker: int, payload: bytes) -> bool:
        """Si el segmento hace falta para dibujar la imagen."""
        if marker in _JPEG_KEEP:
            return True
        if marker == 0xE0:  # APP0: cabecera JFIF, parte del formato
            return payload.startswith(b"JFIF\x00") or payload.startswith(b"JFXX\x00")
        if marker == 0xE2:  # APP2: solo el perfil de color
            return payload.startswith(b"ICC_PROFILE\x00")
        return False

    def _jpeg_provenance(self, marker: int, payload: bytes) -> bool:
        """APP11 con una caja JUMBF: el manifiesto C2PA."""
        return marker == 0xEB and b"jumb" in payload[:32]

    def _jpeg_sample(self, marker: int, payload: bytes) -> str:
        """Nombre reconocible del segmento, por lo que lleva dentro."""
        if marker == 0xFE:
            return "comentario"
        if marker == 0xE1:
            if payload.startswith(b"Exif\x00"):
                return "EXIF (camara, fecha, GPS)"
            if payload.startswith(b"http://ns.adobe.com/xap/"):
                return "XMP"
            return "APP1"
        if marker == 0xED:
            return "IPTC / Photoshop"
        if self._jpeg_provenance(marker, payload):
            return "C2PA (APP11)"
        return f"APP{marker - 0xE0}" if 0xE0 <= marker <= 0xEF else f"marcador {marker:#04x}"

    # -- WebP ----------------------------------------------------------------

    def _clean_webp(self, data: bytes, options: SanitizeOptions, collector: MarkCollector) -> bytes:
        """RIFF: se copian los trozos de imagen y se quitan EXIF y XMP."""
        body = bytearray()
        offset = 12
        end = len(data)
        removed = False

        while offset + 8 <= end:
            kind = data[offset : offset + 4]
            (size,) = struct.unpack("<I", data[offset + 4 : offset + 8])
            total = 8 + size + (size % 2)  # los trozos se alinean a par
            if offset + total > end:
                break
            chunk = bytearray(data[offset : offset + total])
            offset += total

            if kind in _WEBP_KEEP:
                if kind == b"VP8X" and len(chunk) > 8:
                    # La cabecera anuncia que hay metadatos: si se van, hay que
                    # apagar su bandera o algunos visores se quejan.
                    chunk[8] &= ~(_VP8X_EXIF | _VP8X_XMP) & 0xFF
                body += chunk
            elif options.strip_metadata:
                label = kind.decode("ascii", "replace").strip()
                collector.add(MarkKind.METADATA, sample=f"{label} (WebP)")
                removed = True
            else:
                body += chunk

        body += self._trailing(data[offset:], options, collector)
        if not removed and not collector.total:
            return data
        return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WEBP" + bytes(body)

    # -- GIF -----------------------------------------------------------------

    def _clean_gif(self, data: bytes, options: SanitizeOptions, collector: MarkCollector) -> bytes:
        """Quita los bloques de comentario y de aplicacion que no animan."""
        end = len(data)
        if end < 13:
            return data

        out = bytearray(data[:13])
        offset = 13
        flags = data[10]
        if flags & 0x80:  # tabla de color global
            size = 3 * (2 ** ((flags & 0x07) + 1))
            out += data[offset : offset + size]
            offset += size

        while offset < end:
            marker = data[offset]
            if marker == 0x3B:  # final del fichero
                out += b"\x3b"
                offset += 1
                break
            if marker == 0x2C:  # descriptor de imagen
                start = offset
                offset += 10
                local = data[start + 9]
                if local & 0x80:
                    offset += 3 * (2 ** ((local & 0x07) + 1))
                offset += 1  # tamano minimo de codigo LZW
                offset = self._skip_gif_blocks(data, offset)
                out += data[start:offset]
                continue
            if marker != 0x21:  # algo que no se entiende: se deja tal cual
                out += data[offset:]
                return bytes(out)

            label = data[offset + 1] if offset + 1 < end else 0
            start = offset
            offset = self._skip_gif_blocks(data, offset + 2)
            block = data[start:offset]
            if self._gif_keeps(label, block):
                out += block
            elif options.strip_metadata:
                name = "comentario" if label == _GIF_COMMENT else "extension de aplicacion"
                collector.add(MarkKind.METADATA, sample=f"{name} (GIF)")
            else:
                out += block

        out += self._trailing(data[offset:], options, collector)
        return bytes(out) if collector.total else data

    def _gif_keeps(self, label: int, block: bytes) -> bool:
        """Se conservan el control grafico, el texto y el bucle de animacion."""
        if label == _GIF_COMMENT:
            return False
        if label == _GIF_APPLICATION:
            return _GIF_LOOP in block[:20]
        return True

    def _skip_gif_blocks(self, data: bytes, offset: int) -> int:
        """Salta una cadena de sub-bloques (cada uno con su longitud delante)."""
        end = len(data)
        while offset < end:
            size = data[offset]
            offset += 1
            if size == 0:
                break
            offset += size
        return min(offset, end)

    # -- Comun ---------------------------------------------------------------

    def _trailing(
        self, trailing: bytes, options: SanitizeOptions, collector: MarkCollector
    ) -> bytes:
        """Que hacer con lo que venga detras del final de la imagen.

        Es un escondite clasico: un fichero entero pegado al final de una foto
        pasa desapercibido porque los visores dejan de leer en el final. Un
        relleno de ceros o de saltos de linea no es nada y se conserva.

        Devuelve lo que hay que conservar.
        """
        if not trailing.strip(b"\x00\r\n \t"):
            return trailing
        collector.add(
            MarkKind.APPENDED_DATA,
            sample=f"{len(trailing)} bytes tras el final de la imagen",
            removed=options.remove_hidden_content,
        )
        return b"" if options.remove_hidden_content else trailing
