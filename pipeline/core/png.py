"""A tiny PNG reader (standard library only).

The pipeline reads two kinds of raster tiles:

* AWS "terrarium" elevation tiles (8-bit RGB, Web Mercator)
* NASA GIBS land-cover tiles (8-bit RGBA, geographic)

Both are non-interlaced PNGs, so a full decoder is only a chunk of code: read
IHDR, concatenate IDAT, inflate, undo the per-scanline filters.
"""

from __future__ import annotations

import struct
import zlib


class PngError(RuntimeError):
    """The file is not a PNG this reader can handle."""


def read_png(data: bytes) -> tuple[int, int, list[list[tuple[int, int, int, int]]]]:
    """Decode a PNG into (width, height, rows) with rows[y][x] = (r, g, b, a).

    Supports 8-bit truecolour (with or without alpha) and 8-bit palette
    images, which is what the tile servers we use return.
    """
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise PngError("not a PNG")
    pos = 8
    idat = bytearray()
    width = height = depth = color = 0
    palette: list[tuple[int, int, int, int]] = []
    while pos + 8 <= len(data):
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        ctype = data[pos + 4 : pos + 8]
        body = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, depth, color, comp, filt, interlace = struct.unpack(">IIBBBBB", body)
            if depth != 8 or color not in (2, 3, 6) or interlace != 0:
                raise PngError(f"unsupported PNG (depth {depth}, colour {color}, interlace {interlace})")
        elif ctype == b"IDAT":
            idat += body
        elif ctype == b"PLTE":
            palette = [(body[i], body[i + 1], body[i + 2], 255) for i in range(0, len(body) - 2, 3)]
        elif ctype == b"tRNS":
            for i, a in enumerate(body):
                if i < len(palette):
                    palette[i] = (palette[i][0], palette[i][1], palette[i][2], a)
        elif ctype == b"IEND":
            break
    if not width or not height:
        raise PngError("no IHDR")

    channels = {2: 3, 6: 4, 3: 1}[color]
    raw = zlib.decompress(bytes(idat))
    stride = width * channels
    out: list[list[tuple[int, int, int, int]]] = []
    prev = bytearray(stride)
    p = 0
    for _ in range(height):
        ftype = raw[p]
        p += 1
        line = bytearray(raw[p : p + stride])
        p += stride
        if ftype == 1:  # Sub
            for i in range(channels, stride):
                line[i] = (line[i] + line[i - channels]) & 0xFF
        elif ftype == 2:  # Up
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ftype == 3:  # Average
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:  # Paeth
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                up = prev[i]
                upleft = prev[i - channels] if i >= channels else 0
                pp = left + up - upleft
                pa, pb, pc = abs(pp - left), abs(pp - up), abs(pp - upleft)
                if pa <= pb and pa <= pc:
                    pred = left
                elif pb <= pc:
                    pred = up
                else:
                    pred = upleft
                line[i] = (line[i] + pred) & 0xFF
        elif ftype != 0:
            raise PngError(f"bad filter type {ftype}")
        prev = line
        row: list[tuple[int, int, int, int]] = []
        for x in range(width):
            o = x * channels
            if color == 2:
                row.append((line[o], line[o + 1], line[o + 2], 255))
            elif color == 6:
                row.append((line[o], line[o + 1], line[o + 2], line[o + 3]))
            else:
                idx = line[o]
                row.append(palette[idx] if idx < len(palette) else (0, 0, 0, 255))
        out.append(row)
    return width, height, out


def read_png_indexed(data: bytes) -> tuple[int, int, list[list[int]], list[tuple[int, int, int, int]]]:
    """Decode a palette PNG into (width, height, rows of palette indices, palette)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise PngError("not a PNG")
    pos = 8
    idat = bytearray()
    width = height = depth = color = 0
    palette: list[tuple[int, int, int, int]] = []
    while pos + 8 <= len(data):
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        ctype = data[pos + 4 : pos + 8]
        body = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, depth, color, comp, filt, interlace = struct.unpack(">IIBBBBB", body)
            if depth != 8 or color != 3 or interlace != 0:
                raise PngError(f"expected an indexed PNG, got depth {depth} colour {color}")
        elif ctype == b"IDAT":
            idat += body
        elif ctype == b"PLTE":
            palette = [(body[i], body[i + 1], body[i + 2], 255) for i in range(0, len(body) - 2, 3)]
        elif ctype == b"IEND":
            break
    raw = zlib.decompress(bytes(idat))
    stride = width
    rows: list[list[int]] = []
    prev = bytearray(stride)
    p = 0
    for _ in range(height):
        ftype = raw[p]
        p += 1
        line = bytearray(raw[p : p + stride])
        p += stride
        if ftype == 1:
            for i in range(1, stride):
                line[i] = (line[i] + line[i - 1]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = line[i - 1] if i >= 1 else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = line[i - 1] if i >= 1 else 0
                up = prev[i]
                upleft = prev[i - 1] if i >= 1 else 0
                pp = left + up - upleft
                pa, pb, pc = abs(pp - left), abs(pp - up), abs(pp - upleft)
                if pa <= pb and pa <= pc:
                    pred = left
                elif pb <= pc:
                    pred = up
                else:
                    pred = upleft
                line[i] = (line[i] + pred) & 0xFF
        elif ftype != 0:
            raise PngError(f"bad filter type {ftype}")
        prev = line
        rows.append(list(line))
    return width, height, rows, palette
