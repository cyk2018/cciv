"""Fast tile raster samplers for the national map.

Same interface as ``core.rasters`` (Terrarium / Igbp), but the PNG tiles are
decoded with Pillow and numpy instead of the standard-library PNG reader, which
matters when the map covers ~2 000 elevation tiles and ~670 land-cover tiles.

If Pillow or numpy is unavailable the pure-Python implementations are used, so
the pipeline still runs (just slower).
"""

from __future__ import annotations

import math
from pathlib import Path

from .rasters import Igbp as IgbpSlow
from .rasters import Terrarium as TerrariumSlow

try:  # pragma: no cover - depends on the environment
    import numpy as np
    from PIL import Image

    FAST = True
except Exception:  # noqa: BLE001
    FAST = False


class Terrarium:
    """AWS terrarium elevation tiles: elevation = R*256 + G + B/256 - 32768 m."""

    def __init__(self, root: Path, zoom: int):
        self.root = Path(root)
        self.zoom = zoom
        self.n = 1 << zoom
        self.tiles = {}
        if not FAST:
            self._slow = TerrariumSlow(root, zoom)
            return
        for path in self.root.rglob("*.png"):
            try:
                x = int(path.parts[-2])
                y = int(path.stem)
            except (ValueError, IndexError):
                continue
            arr = np.asarray(Image.open(path).convert("RGB"), dtype=np.int32)
            elev = arr[:, :, 0] * 256 + arr[:, :, 1] + arr[:, :, 2] / 256.0 - 32768
            self.tiles[(x, y)] = elev

    def _pixel(self, lon: float, lat: float):
        n = self.n
        fx = (lon + 180.0) / 360.0 * n * 256.0
        rad = math.radians(max(-89.999, min(89.999, lat)))
        fy = (1.0 - math.asinh(math.tan(rad)) / math.pi) / 2.0 * n * 256.0
        tx, px = int(fx // 256), int(fx % 256)
        ty, py = int(fy // 256), int(fy % 256)
        return tx, ty, py * 256 + px

    def elevation(self, lon: float, lat: float):
        if not FAST:
            return self._slow.elevation(lon, lat)
        p = self._pixel(lon, lat)
        if not p:
            return None
        tx, ty, off = p
        tile = self.tiles.get((tx, ty))
        if tile is None:
            return None
        size = tile.shape[0] * tile.shape[1]
        if off >= size:
            return None
        v = float(tile.flat[off])
        if v <= -32768:
            return None
        return v


class Igbp:
    """NASA GIBS MODIS IGBP land-cover tiles (palette PNGs)."""

    def __init__(self, root: Path, level: int):
        self.root = Path(root)
        self.level = level
        self.cols = 40 * (1 << (level - 5))
        self.rows = 20 * (1 << (level - 5))
        self.tw = 360.0 / self.cols
        self.th = 180.0 / self.rows
        self.tiles = {}
        self.rgb_by_index = {}
        if not FAST:
            self._slow = IgbpSlow(root, level)
            return
        for path in self.root.rglob("*.png"):
            try:
                row = int(path.parts[-2])
                col = int(path.stem)
            except (ValueError, IndexError):
                continue
            img = Image.open(path)
            idx = np.asarray(img.convert("P"), dtype=np.uint8)
            pal = img.getpalette() or []
            self.tiles[(row, col)] = idx
            self.rgb_by_index[(row, col)] = pal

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
        if not FAST:
            return self._slow.rgb_at(lon, lat)
        p = self._index(lon, lat)
        if not p:
            return None
        row, col, off = p
        tile = self.tiles.get((row, col))
        if tile is None or off >= tile.size:
            return None
        idx = int(tile.flat[off])
        if not idx:
            return None
        pal = self.rgb_by_index.get((row, col))
        if not pal or idx * 3 + 2 >= len(pal):
            return None
        return (pal[idx * 3], pal[idx * 3 + 1], pal[idx * 3 + 2])
