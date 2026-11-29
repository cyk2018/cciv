"""OpenStreetMap features for the whole of China, read from vector tiles.

The tiles are the OpenFreeMap planet build of the OpenMapTiles schema
(https://tiles.openfreemap.org) - no key, no rate limit, and the Chinese
place names are in the tiles ("name:zh" / "name:nonlatin").  Only what the
map needs is kept: expressways and trunk/primary roads, main-line railway,
named rivers, lakes, cities and towns, industrial land, military land,
universities, parks and airports.

Two sweeps cover the whole country (mainland China, Taiwan, Hong Kong, Macau
and the South China Sea islands):

* zoom 8 (~1,980 tiles) carries the bulk of the map - roads, railway,
  rivers, lakes, places, parks, airports and peaks;
* zoom 9 (~7,830 tiles) is a second, landuse-only sweep.  The OpenMapTiles
  schema publishes only residential-class landuse below zoom 9: military,
  industrial, university and college polygons first appear at zoom 9, and
  the aeroway layer only from zoom 13.  Without this second sweep the
  industrial / military / campus buckets and the military sites would be
  empty for the whole country.

The tiles are fetched with a worker pool and the manifest is written once at
the end (writing it from every worker would race).
"""

from __future__ import annotations

import math
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from ..core.fetch import file_record, record_files
from ..core.mvt import decode_tile
from ..core.source import Source, SourceInfo

ZOOM = 8
LANDUSE_ZOOM = 9
TILE_SIZE = 4096

# lon_min, lat_min, lon_max, lat_max — the whole country: mainland China,
# Taiwan, Hong Kong, Macau and the South China Sea islands.
BBOX = (73.2, 3.2, 135.4, 53.8)

BASE = "https://tiles.openfreemap.org/planet/20250122_001001_pt/{z}/{x}/{y}.pbf"
USER_AGENT = "cciv/1.0 (China civ map; open-data build)"
WORKERS = 12
RETRIES = 3

# Rough size of a degree of latitude / longitude in kilometres, used for the
# military-site areas.
KM_PER_DEG_LAT = 110.574
KM_PER_DEG_LON = 111.320


def ll_to_tile(lon: float, lat: float, zoom: int) -> tuple[int, int]:
    n = 1 << zoom
    x = int((lon + 180.0) / 360.0 * n)
    rad = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(rad)) / math.pi) / 2.0 * n)
    return x, y


def tile_lonlat(x: int, y: int, px: float, py: float, zoom: int) -> tuple[float, float]:
    n = 1 << zoom
    lon = (x * TILE_SIZE + px) / TILE_SIZE / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y * TILE_SIZE + py) / TILE_SIZE / n))))
    return lon, lat


def ring_centroid(ring: list[tuple[float, float]]) -> tuple[float, float]:
    """Area-weighted centroid of a lon/lat ring (falls back to the mean of the points)."""
    n = len(ring)
    if not n:
        return (0.0, 0.0)
    area = cx = cy = 0.0
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        cross = x1 * y2 - x2 * y1
        area += cross
        cx += (x1 + x2) * cross
        cy += (y1 + y2) * cross
    if abs(area) < 1e-12:  # a degenerate ring: use the mean of its points
        return (sum(p[0] for p in ring) / n, sum(p[1] for p in ring) / n)
    area *= 0.5
    return (cx / (6 * area), cy / (6 * area))


def ring_area_km2(ring: list[tuple[float, float]]) -> float:
    """Area of a lon/lat ring in square kilometres.

    An approximation: the ring is projected onto a flat plane centred on
    itself (equirectangular, the longitude axis scaled by the cosine of the
    centre latitude) and the shoelace formula gives the area.  For a military
    zone of a few tens of kilometres this is close enough, but it is not an
    exact geodesic area, and a zone that straddles a tile border is cut into
    pieces by the tiles, each piece measured on its own.
    """
    n = len(ring)
    if n < 3:
        return 0.0
    lon0, lat0 = ring_centroid(ring)
    k = math.cos(math.radians(lat0))
    area = 0.0
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        px1, py1 = (x1 - lon0) * KM_PER_DEG_LON * k, (y1 - lat0) * KM_PER_DEG_LAT
        px2, py2 = (x2 - lon0) * KM_PER_DEG_LON * k, (y2 - lat0) * KM_PER_DEG_LAT
        area += px1 * py2 - px2 * py1
    return abs(area) / 2.0


def feature_name(attrs: dict) -> str:
    """The Chinese name of a feature, falling back to the other names in the tile."""
    return attrs.get("name:zh") or attrs.get("name:nonlatin") or attrs.get("name") or ""


class OsmFeaturesCn(Source):
    info = SourceInfo(
        id="osm_features_cn",
        title="OpenStreetMap 全国地物（矢量瓦片）",
        publisher="OpenStreetMap 贡献者（ODbL 1.0），由 OpenFreeMap 提供",
        homepage="https://openfreemap.org / https://www.openstreetmap.org/copyright",
        license="ODbL 1.0（需署名）",
        description=(
            "高速公路、国道与主干道、干线铁路、具名河流与湖泊、城市与乡镇、工业用地、军事用地、"
            "高校、公园和机场，取自 OpenStreetMap 并按 OpenMapTiles 模式整理，覆盖全国范围。"
        ),
        used_for=["河流", "公路与铁路", "湖泊", "资源点位", "城市落位"],
    )

    def fetch(self, force: bool = False) -> None:
        todo = []
        for zoom in (ZOOM, LANDUSE_ZOOM):
            x0, y0 = ll_to_tile(BBOX[0], BBOX[3], zoom)
            x1, y1 = ll_to_tile(BBOX[2], BBOX[1], zoom)
            todo += [(zoom, x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]

        def get(zxy):
            """Fetch one tile (parallel; the manifest is written once at the end)."""
            zoom, x, y = zxy
            path = self.raw_dir / "tiles" / str(zoom) / str(x) / f"{y}.pbf"
            if path.exists() and path.stat().st_size > 0 and not force:
                return
            if self.offline:
                return
            url = BASE.format(z=zoom, x=x, y=y)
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
                        print(f"    ! tile z{zoom} {x}/{y} failed: {exc}")
                        return
                    time.sleep(2.0 * attempt)

        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            list(pool.map(get, todo))

        records = {}
        for zoom, x, y in todo:
            path = self.raw_dir / "tiles" / str(zoom) / str(x) / f"{y}.pbf"
            if path.exists() and path.stat().st_size > 0:
                rel = path.relative_to(self.raw_dir).as_posix()
                records[rel] = file_record(path, BASE.format(z=zoom, x=x, y=y))
        record_files(self.id, records)

    def process(self) -> dict:
        roads, rail, rivers = [], [], []
        lakes, places = [], []
        industrial, military, campuses, parks, airports, peaks = [], [], [], [], [], []
        military_sites = []

        for path in sorted((self.raw_dir / "tiles" / str(ZOOM)).rglob("*.pbf")):
            try:
                layers = decode_tile(path.read_bytes())
            except Exception:
                continue
            x, y = int(path.parent.name), int(path.stem)

            def to_lonlat(ring):
                return [tile_lonlat(x, y, px, py, ZOOM) for px, py in ring]

            for feat in layers.get("transportation", []):
                attrs = feat["attrs"]
                cls = attrs.get("class")
                if cls not in ("motorway", "trunk", "primary", "rail"):
                    continue
                pts = [to_lonlat(r) for r in feat["rings"]]
                pts = [p for p in pts if len(p) > 1]
                if not pts:
                    continue
                name = feature_name(attrs)
                if cls == "rail":
                    rail.append({"id": feat.get("id"), "name": name, "pts": pts[0]})
                else:
                    roads.append({"id": feat.get("id"), "highway": cls, "name": name, "ref": attrs.get("ref", ""), "pts": pts[0]})

            for feat in layers.get("waterway", []):
                attrs = feat["attrs"]
                name = feature_name(attrs)
                if not name:
                    continue
                pts = [to_lonlat(r) for r in feat["rings"]]
                pts = [p for p in pts if len(p) > 1]
                if pts:
                    rivers.append({"name": name, "pts": pts[0]})

            for feat in layers.get("water", []):
                attrs = feat["attrs"]
                if attrs.get("class") not in ("lake", "pond"):
                    continue
                ring = feat["rings"][0] if feat["rings"] else []
                if len(ring) < 3:
                    continue
                pts = to_lonlat(ring)
                lakes.append({
                    "lon": pts[0][0],
                    "lat": pts[0][1],
                    "name": feature_name(attrs),
                    "pts": pts,
                })

            for feat in layers.get("place", []):
                attrs = feat["attrs"]
                cls = attrs.get("class")
                if cls not in ("city", "town", "village"):
                    continue
                ring = feat["rings"][0] if feat["rings"] else []
                if not ring:
                    continue
                lon, lat = to_lonlat(ring)[0]
                places.append({
                    "lon": lon,
                    "lat": lat,
                    "place": cls,
                    "name": feature_name(attrs),
                    "rank": attrs.get("rank"),
                    "population": attrs.get("population"),
                })

            for feat in layers.get("park", []):
                ring = feat["rings"][0] if feat["rings"] else []
                if not ring:
                    continue
                lon, lat = to_lonlat(ring)[0]
                parks.append({"lon": lon, "lat": lat, "name": feat["attrs"].get("name:zh") or ""})

            for layer, bucket in (("aerodrome_label", airports), ("mountain_peak", peaks)):
                for feat in layers.get(layer, []):
                    ring = feat["rings"][0] if feat["rings"] else []
                    if not ring:
                        continue
                    lon, lat = to_lonlat(ring)[0]
                    attrs = feat["attrs"]
                    bucket.append({
                        "lon": lon,
                        "lat": lat,
                        "name": feature_name(attrs),
                        "ele": attrs.get("ele"),
                    })

        # The landuse sweep: industrial land, military land, campuses and the
        # military sites with their area.
        if LANDUSE_ZOOM != ZOOM:
            for path in sorted((self.raw_dir / "tiles" / str(LANDUSE_ZOOM)).rglob("*.pbf")):
                try:
                    layers = decode_tile(path.read_bytes())
                except Exception:
                    continue
                x, y = int(path.parent.name), int(path.stem)

                def to_lonlat(ring):
                    return [tile_lonlat(x, y, px, py, LANDUSE_ZOOM) for px, py in ring]

                for feat in layers.get("landuse", []):
                    attrs = feat["attrs"]
                    cls = attrs.get("class")
                    ring = feat["rings"][0] if feat["rings"] else []
                    if not ring:
                        continue
                    pts = to_lonlat(ring)
                    lon, lat = ring_centroid(pts)
                    area = round(ring_area_km2(pts), 3)
                    item = {"lon": lon, "lat": lat, "name": attrs.get("name:zh") or "", "area_km2": area}
                    if cls == "industrial":
                        industrial.append(item)
                    elif cls == "military":
                        military.append(item)
                    elif cls in ("university", "college"):
                        campuses.append(item)
                    if cls == "military":
                        military_sites.append({
                            "name": feature_name(attrs),
                            "lon": lon,
                            "lat": lat,
                            "area_km2": area,
                            "kind": attrs.get("kind") or "military",
                        })

                # Airfields and other aeroway features that carry a military tag.
                for feat in layers.get("aeroway", []):
                    attrs = feat["attrs"]
                    if not attrs.get("military"):
                        continue
                    ring = feat["rings"][0] if feat["rings"] else []
                    if not ring:
                        continue
                    lon, lat = to_lonlat(ring)[0]
                    military_sites.append({
                        "name": feature_name(attrs),
                        "lon": lon,
                        "lat": lat,
                        "area_km2": None,
                        "kind": attrs.get("kind") or attrs.get("military") or "military",
                    })

        return {
            "vintage": "OpenStreetMap（经 OpenFreeMap 全球矢量瓦片，2025-01-22 构建）",
            "roads": roads,
            "rail": rail,
            "rivers": rivers,
            "lakes": lakes,
            "places": places,
            "industrial": industrial,
            "military": military,
            "campuses": campuses,
            "parks": parks,
            "airports": airports,
            "peaks": peaks,
            "military_sites": military_sites,
            "_files": [p.relative_to(self.raw_dir).as_posix() for p in (self.raw_dir / "tiles").rglob("*.pbf")],
        }
