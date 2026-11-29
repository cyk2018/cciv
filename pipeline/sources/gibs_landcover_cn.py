"""Land cover of the whole country: NASA GIBS, MODIS Combined L3 IGBP Land
Cover Type (annual).

GIBS serves the MODIS Aqua+Terra IGBP classification as 512 px PNG tiles in
geographic coordinates.  Level 7 of the "500m" tile matrix covers 2.25° per
tile, i.e. about 250 m per pixel over China.  The classification is the
standard 17-class IGBP scheme, which maps cleanly onto the map's land-cover
palette.

The national build needs 667 tiles (29 columns × 23 rows), fetched in
parallel; the manifest is written once at the end.
"""

from __future__ import annotations

import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from ..core.fetch import file_record, record_files
from ..core.source import Source, SourceInfo

LAYER = "MODIS_Combined_L3_IGBP_Land_Cover_Type_Annual"
TILE_MATRIX_SET = "500m"
LEVEL = 7
TIME = "2024-01-01"

COLORMAP_URL = "https://gibs.earthdata.nasa.gov/colormaps/v1.3/MODIS_IGBP_Land_Cover_Type.xml"
URL = (
    "https://gibs.earthdata.nasa.gov/wmts/epsg4326/best/" + LAYER + f"/default/{TIME}/{TILE_MATRIX_SET}/{{level}}/{{row}}/{{col}}.png"
)
USER_AGENT = "cciv/1.0 (China civ map; open-data build)"
WORKERS = 12
RETRIES = 3

# lon_min, lat_min, lon_max, lat_max — the whole country: mainland China,
# Taiwan, Hong Kong, Macau and the South China Sea islands.
BBOX = (73.2, 3.2, 135.4, 53.8)


def matrix_size(level: int) -> tuple[int, int]:
    """Tile matrix width/height: level 5 is 40x20 tiles, every level doubles."""
    k = 1 << (level - 5)
    return 40 * k, 20 * k


def tile_range(level: int, bbox: tuple[float, float, float, float]) -> tuple[int, int, int, int]:
    lon0, lat0, lon1, lat1 = bbox
    cols, rows = matrix_size(level)
    tw, th = 360.0 / cols, 180.0 / rows
    x0, x1 = int((lon0 + 180.0) / tw), int((lon1 + 180.0) / tw)
    y0, y1 = int((90.0 - lat1) / th), int((90.0 - lat0) / th)
    return x0, x1, y0, y1


class GibsLandcoverCn(Source):
    info = SourceInfo(
        id="gibs_landcover_cn",
        title="全国 MODIS 陆地覆盖（IGBP 分类，逐年）",
        publisher="NASA EOSDIS GIBS（戈达德交互可视化系统）与 LP DAAC",
        homepage="https://gibs.earthdata.nasa.gov/",
        license="公有领域（NASA）",
        description=(
            "全国范围的 MODIS IGBP 陆地覆盖分类（17 类：各类森林、灌丛、稀树草原、草地、湿地、耕地、"
            "城镇、镶嵌地、冰雪、裸地与水体），2024 年，覆盖中国大陆、台湾、香港、澳门与南海诸岛。"
        ),
        used_for=["土地覆盖", "每个六边形的土地覆盖占比", "地形绘制"],
    )

    def fetch(self, force: bool = False) -> None:
        x0, x1, y0, y1 = tile_range(LEVEL, BBOX)
        todo = [(col, row) for col in range(x0, x1 + 1) for row in range(y0, y1 + 1)]

        def get(cr):
            """Fetch one tile (parallel; the manifest is written once at the end)."""
            col, row = cr
            path = self.raw_dir / "igbp" / str(LEVEL) / str(row) / f"{col}.png"
            if path.exists() and path.stat().st_size > 0 and not force:
                return
            if self.offline:
                return
            url = URL.format(level=LEVEL, row=row, col=col)
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".part")
            for attempt in range(1, RETRIES + 1):
                try:
                    with urllib.request.urlopen(req, timeout=90) as r:
                        tmp.write_bytes(r.read())
                    tmp.replace(path)
                    return
                except Exception as exc:
                    tmp.unlink(missing_ok=True)
                    if attempt == RETRIES:
                        print(f"    ! tile {row}/{col} failed: {exc}")
                        return
                    time.sleep(2.0 * attempt)

        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            list(pool.map(get, todo))

        records = {}
        for col, row in todo:
            path = self.raw_dir / "igbp" / str(LEVEL) / str(row) / f"{col}.png"
            if path.exists() and path.stat().st_size > 0:
                rel = path.relative_to(self.raw_dir).as_posix()
                records[rel] = file_record(path, URL.format(level=LEVEL, row=row, col=col))
        record_files(self.id, records)

        self.download(COLORMAP_URL, "colormap.xml", force=force)

    def process(self) -> dict:
        x0, x1, y0, y1 = tile_range(LEVEL, BBOX)
        tiles = []
        for col in range(x0, x1 + 1):
            for row in range(y0, y1 + 1):
                path = self.raw_dir / "igbp" / str(LEVEL) / str(row) / f"{col}.png"
                if path.exists():
                    tiles.append({"row": row, "col": col, "file": f"igbp/{LEVEL}/{row}/{col}.png"})
        cols, rows = matrix_size(LEVEL)
        return {
            "vintage": f"MODIS 组合 L3 IGBP 陆地覆盖，{TIME}",
            "level": LEVEL,
            "tile_matrix_set": TILE_MATRIX_SET,
            "matrix_width": cols,
            "matrix_height": rows,
            "time": TIME,
            "tiles": tiles,
            "_files": [t["file"] for t in tiles] + ["colormap.xml"],
        }
