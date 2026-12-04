"""Pure-Python PNG texture loader for Escaping the Matrix.

Swap any .png file inside assets/textures/<pack>/ without changing code.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from pathlib import Path


@dataclass
class TextureGrid:
    width: int
    height: int
    pixels: list[list[tuple[int, int, int]]]  # [y][x] -> (r, g, b)


def load_png_rgb(path: Path) -> TextureGrid:
    """Decode an 8-bit RGB or RGBA PNG file into a TextureGrid using stdlib only."""
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"Not a valid PNG file: {path}")

    pos = 8
    width = height = bit_depth = color_type = 0
    idat_chunks: list[bytes] = []

    while pos < len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        chunk_type = data[pos + 4 : pos + 8]
        chunk_data = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if chunk_type == b"IHDR":
            width, height, bit_depth, color_type, _, _, _ = struct.unpack(">IIBBBBB", chunk_data)
        elif chunk_type == b"IDAT":
            idat_chunks.append(chunk_data)
        elif chunk_type == b"IEND":
            break

    if bit_depth != 8 or color_type not in (2, 6):
        raise ValueError(f"Unsupported PNG format in {path} (expected 8-bit RGB/RGBA)")

    bpp = 3 if color_type == 2 else 4
    stride = width * bpp
    raw = zlib.decompress(b"".join(idat_chunks))

    def paeth(a: int, b: int, c: int) -> int:
        p = a + b - c
        pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
        if pa <= pb and pa <= pc:
            return a
        return b if pb <= pc else c

    rows: list[list[tuple[int, int, int]]] = []
    prev_scan = bytearray(stride)
    idx = 0
    for _ in range(height):
        filt = raw[idx]
        idx += 1
        scan = bytearray(raw[idx : idx + stride])
        idx += stride
        for x in range(stride):
            left = scan[x - bpp] if x >= bpp else 0
            up = prev_scan[x]
            up_left = prev_scan[x - bpp] if x >= bpp else 0
            if filt == 1:
                scan[x] = (scan[x] + left) & 0xFF
            elif filt == 2:
                scan[x] = (scan[x] + up) & 0xFF
            elif filt == 3:
                scan[x] = (scan[x] + ((left + up) >> 1)) & 0xFF
            elif filt == 4:
                scan[x] = (scan[x] + paeth(left, up, up_left)) & 0xFF
        prev_scan = scan
        row_rgb = [(scan[x], scan[x + 1], scan[x + 2]) for x in range(0, stride, bpp)]
        rows.append(row_rgb)

    return TextureGrid(width=width, height=height, pixels=rows)


@dataclass
class LevelTexturePack:
    wall: TextureGrid
    floor: TextureGrid
    ceiling: TextureGrid
    door: TextureGrid


_PACK_CACHE: dict[str, LevelTexturePack] = {}


def preload_all_textures(textures_dir: Path | None = None) -> int:
    """Preload all level texture packs into memory to eliminate mid-game disk I/O."""
    for name in ("level_01", "level_02", "level_03", "level_04", "level_05", "bonus"):
        load_level_textures(name, textures_dir=textures_dir)
    return len(_PACK_CACHE)


def load_level_textures(pack_name: str, textures_dir: Path | None = None) -> LevelTexturePack:
    if textures_dir is None and pack_name in _PACK_CACHE:
        return _PACK_CACHE[pack_name]
    base = (textures_dir or Path(__file__).resolve().parent.parent / "assets" / "textures") / pack_name
    pack = LevelTexturePack(
        wall=load_png_rgb(base / "wall.png"),
        floor=load_png_rgb(base / "floor.png"),
        ceiling=load_png_rgb(base / "ceiling.png"),
        door=load_png_rgb(base / "door.png"),
    )
    if textures_dir is None:
        _PACK_CACHE[pack_name] = pack
    return pack
