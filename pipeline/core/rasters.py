"""Tile raster samplers (standard library only).

Two grids are needed:

* ``Terrarium`` - AWS elevation tiles in Web Mercator (z 8)
* ``Igbp`` - NASA GIBS land-cover tiles in geographic coordinates (level 7)

Both are decoded once into flat arrays and then sampled by lon/lat with
nearest-neighbour lookup, which is all a 20 km hex needs.
"""

from __future__ import annotations

import math
from array import array
from pathlib import Path

from .png import read_png, read_png_indexed


class Terrarium:
    """AWS terrarium elevation tiles: elevation = R*256 + G + B/256 - 32768 m."""

    def __init__(self, root: Path, zoom: int):
        self.root = Path(root)
        self.zoom = zoom
        self.n = 1 << zoom
        self.tiles: dict[tuple[int, int], array] = {}
        for path in self.root.rglob("*.png"):
            parts = path.parts
            x, y = int(parts[-2]), int(path.stem)
            _, _, rows = read_png(path.read_bytes())
            flat = array("h")
            for row in rows:
                for px in row:
                    r, g, b = px[0], px[1], px[2]
                    flat.append(int(r * 256 + g + b / 256 - 32768))
            self.tiles[(x, y)] = flat

    def _pixel(self, lon: float, lat: float):
        n = self.n
        fx = (lon + 180.0) / 360.0 * n * 256.0
        rad = math.radians(max(-89.999, min(89.999, lat)))
        fy = (1.0 - math.asinh(math.tan(rad)) / math.pi) / 2.0 * n * 256.0
        tx, px = int(fx // 256), int(fx % 256)
        ty, py = int(fy // 256), int(fy % 256)
        return tx, ty, py * 256 + px

    def elevation(self, lon: float, lat: float):
        p = self._pixel(lon, lat)
        if not p:
            return None
        tx, ty, off = p
        tile = self.tiles.get((tx, ty))
        if tile is None or off >= len(tile):
            return None
        v = tile[off]
        if v <= -32768:
            return None
        return float(v)


class Igbp:
    """NASA GIBS MODIS IGBP land-cover tiles (palette PNGs)."""

    def __init__(self, root: Path, level: int):
        self.root = Path(root)
        self.level = level
        self.cols = 40 * (1 << (level - 5))
        self.rows = 20 * (1 << (level - 5))
        self.tw = 360.0 / self.cols
        self.th = 180.0 / self.rows
        self.tiles: dict[tuple[int, int], bytes] = {}
        self.rgb_by_index: dict[int, tuple[int, int, int]] = {}
        for path in self.root.rglob("*.png"):
            parts = path.parts
            row, col = int(parts[-2]), int(path.stem)
            _, _, rows, palette = read_png_indexed(path.read_bytes())
            flat = bytearray()
            for r in rows:
                for idx in r:
                    flat.append(idx)
                    if idx not in self.rgb_by_index and idx < len(palette):
                        self.rgb_by_index[idx] = palette[idx][:3]
            self.tiles[(row, col)] = bytes(flat)

    def _index(self, lon: float, lat: float):
        col = int((lon + 180.0) // self.tw)
        row = int((90.0 - lat) // self.th)
        if not (0 <= col < self.cols and 0 <= row < self.rows):
            return None
        px = int(((lon + 180.0) - col * self.tw) / self.tw * 512.0)
        py = int(((90.0 - lat) - row * self.th) / self.th * 512.0)
        px = min(511, max(0, px))
        py = min(511, max(0, py))
        return row, col, py * 512 + px

    def rgb_at(self, lon: float, lat: float):
        """The RGB of the tile pixel (None = no tile or no data)."""
        p = self._index(lon, lat)
        if not p:
            return None
        row, col, off = p
        tile = self.tiles.get((row, col))
        if tile is None or off >= len(tile):
            return None
        idx = tile[off]
        if not idx:
            return None
        return self.rgb_by_index.get(idx)
