"""Genera el icono del acceso directo a partir del favicon de la aplicacion.

Dibuja la misma marca que `frontend/public/favicon.svg` (cuadrado redondeado
azul con tres barras de onda) y la guarda como `.ico`. Sin dependencias: el
PNG se escribe a mano con `zlib`, y el `.ico` admite PNG desde Windows Vista.

    python scripts/make_icon.py [destino.ico]
"""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TARGET = ROOT / "assets" / "transcriber.ico"

SIZES = (16, 32, 48, 64, 128, 256)
#: Degradado del favicon (--accent -> azul claro) y barras blancas.
TOP_LEFT = (48, 85, 232)
BOTTOM_RIGHT = (112, 145, 255)
BARS = (  # (centro x, mitad de alto) en coordenadas 0-1
    (0.25, 0.0625),
    (0.406, 0.1875),
    (0.594, 0.281),
    (0.781, 0.156),
)
BAR_HALF_WIDTH = 0.0375
CORNER = 0.25


def _rounded(x: float, y: float) -> bool:
    """True si el punto (0-1) esta dentro del cuadrado redondeado."""
    for cx, cy in (
        (CORNER, CORNER),
        (1 - CORNER, CORNER),
        (CORNER, 1 - CORNER),
        (1 - CORNER, 1 - CORNER),
    ):
        if (x < CORNER or x > 1 - CORNER) and (y < CORNER or y > 1 - CORNER):
            near_x = x < CORNER if cx == CORNER else x > 1 - CORNER
            near_y = y < CORNER if cy == CORNER else y > 1 - CORNER
            if near_x and near_y:
                return (x - cx) ** 2 + (y - cy) ** 2 <= CORNER**2
    return True


def _pixel(x: float, y: float) -> tuple[int, int, int, int]:
    if not _rounded(x, y):
        return (0, 0, 0, 0)
    for cx, half in BARS:
        if abs(x - cx) <= BAR_HALF_WIDTH and abs(y - 0.5) <= half:
            return (255, 255, 255, 255)
    mix = (x + y) / 2
    colour = tuple(
        round(start + (end - start) * mix)
        for start, end in zip(TOP_LEFT, BOTTOM_RIGHT, strict=True)
    )
    return (*colour, 255)


def _chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + kind
        + payload
        + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    )


def render_png(size: int) -> bytes:
    """PNG RGBA de `size` x `size` con la marca de la aplicacion."""
    rows = bytearray()
    for row in range(size):
        rows.append(0)  # filtro "none"
        y = (row + 0.5) / size
        for column in range(size):
            x = (column + 0.5) / size
            rows.extend(_pixel(x, y))

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(bytes(rows), 9))
        + _chunk(b"IEND", b"")
    )


def render_dib(size: int) -> bytes:
    """Entrada clasica del `.ico`: BITMAPINFOHEADER + BGRA de abajo arriba.

    Los tamanos pequenos van asi (y no como PNG) porque hay visores antiguos
    (y `System.Drawing`) que no leen las entradas comprimidas.
    """
    pixels = bytearray()
    mask = bytearray()
    stride = ((size + 31) // 32) * 4  # la mascara se alinea a 32 bits
    for row in reversed(range(size)):
        y = (row + 0.5) / size
        mask_row = bytearray(stride)
        for column in range(size):
            x = (column + 0.5) / size
            red, green, blue, alpha = _pixel(x, y)
            pixels.extend((blue, green, red, alpha))
            if alpha == 0:  # 1 = transparente en la mascara AND
                mask_row[column // 8] |= 0x80 >> (column % 8)
        mask.extend(mask_row)

    header = struct.pack(
        "<IiiHHIIiiII",
        40,
        size,
        size * 2,
        1,
        32,
        0,
        len(pixels) + len(mask),
        0,
        0,
        0,
        0,
    )
    return header + bytes(pixels) + bytes(mask)


def render_ico(sizes: tuple[int, ...] = SIZES) -> bytes:
    # 256 px como PNG (el formato clasico lo admite, pero abulta 256 KB).
    images = [render_png(size) if size >= 256 else render_dib(size) for size in sizes]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)
    entries = bytearray()
    for size, image in zip(sizes, images, strict=True):
        stored = 0 if size >= 256 else size
        entries.extend(
            struct.pack("<BBBBHHII", stored, stored, 0, 0, 1, 32, len(image), offset)
        )
        offset += len(image)
    return bytes(header) + bytes(entries) + b"".join(images)


def main() -> int:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_TARGET
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(render_ico())
    print(f"Icono escrito en {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
