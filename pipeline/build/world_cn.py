"""The national map: hex grid, land and sea, relief, land cover, provinces,
counties and rivers.

Also saves the interim "_world" (grid, projection and the per-cell arrays) so
the other builders can drop their data onto the same hexes.

Ownership is decided by the DataV administrative boundaries: a hex belongs to
the province (and the county) that owns most of its centre-and-corners sample
points.  Everything outside China is split into open sea and foreign land by
the MODIS land-cover raster's water class.
"""

from __future__ import annotations

import math
from collections import Counter, deque

from ..core.geo import Albers, MapProjection, Shape, ShapeIndex
from ..core.hexgrid import SQRT3, HexGrid, hex_lattice
from ..core.paths import RAW
from ..core.rasters_fast import Igbp, Terrarium
from ..core.store import load_interim, save_interim, write_web

REQUIRES = ["datav_boundaries_cn", "terrain_tiles_cn", "gibs_landcover_cn", "osm_features_cn"]
PRODUCES = ["_world", "world.json"]

HEX_RADIUS_KM = 20.0
MARGIN_KM = 60.0
SAMPLE_STEP_KM = 2.5

# Cell owner codes (besides province index >= 0)
WATER, FOREIGN = -1, -2

# Albers equal-area conic for the whole country.
PROJ = Albers(lat1=25.0, lat2=47.0, lat0=35.0, lon0=105.0)

LAND, OCEAN, COAST, LAKE = range(4)
WATER_TABLE = [
    {"id": LAND, "name": "陆地"},
    {"id": OCEAN, "name": "远海", "color": "#1b4266",
     "rule": "不在任何中国省级行政区界内、且陆地覆盖判定为水的格子；离岸越远颜色越深。"},
    {"id": COAST, "name": "近岸", "color": "#2d6d97",
     "rule": "水格子中紧邻陆地的一圈，表示近岸海域；这里没有公开测深数据，颜色只区分远近岸，不代表水深。"},
    {"id": LAKE, "name": "湖泊与水库", "color": "#3a80b0",
     "rule": "中国境内格子的采样点有 40% 以上落在 MODIS 陆地覆盖的「水体」类（17）中才算湖泊；"
             "长江等河流本身以线条绘制，不占格子。"},
]
WATER_NOTE = (
    "格子是否算中国陆地，由行政边界（DataV.GeoAtlas）决定：采样点落在境内即为中国陆地，"
    "落在境外为「境外陆地」，其余按 MODIS 陆地覆盖的水体类别判为海域。"
    "湖泊与水库按 MODIS 陆地覆盖的水体类别判定。"
)

FLAT, HILLS, MOUNTAINS, PEAKS = range(4)
RELIEF_TABLE = [
    {"id": FLAT, "name": "平原", "rule": "格内高程标准差小于 60 米。"},
    {"id": HILLS, "name": "丘陵", "rule": "格内高程标准差不小于 60 米。"},
    {"id": MOUNTAINS, "name": "山地", "rule": "格内高程标准差不小于 220 米，或平均高程不小于 2,000 米。"},
    {"id": PEAKS, "name": "高山", "rule": "格内平均高程不小于 4,500 米（青藏高原的雪线带）。"},
]
RELIEF_NOTE = (
    "高程来自 SRTM（AWS terrarium 瓦片，zoom 8，约 550 米/像素），"
    "每个格子按约 2.5 公里的网格取样后统计。若格子内较低的 60% 采样点都在 400 米以下且高差不足 60 米，"
    "则按谷底处理，地貌等级下调一级。"
)

URBAN_MIN_PCT = 30
COVER = [
    (1, "forest_deciduous", "落叶阔叶林", "#4f7a35", [3, 4], "落叶林（3 落叶针叶林、4 落叶阔叶林）占比最大。"),
    (2, "forest_evergreen", "常绿针叶林", "#2f5a3a", [1, 2], "常绿针叶林（1、2）占比最大。"),
    (3, "forest_mixed", "针阔混交林", "#43703f", [5], "混交林（5）占比最大。"),
    (4, "scrub", "灌丛与疏林", "#c9b07a", [6, 7, 8], "灌丛（6、7）与疏林（8）占比最大。"),
    (5, "grassland", "草地", "#a9b35a", [9, 10], "稀树草原（9）与草地（10）占比最大。"),
    (6, "pasture", "牧场", "#8fb04e", [], "MODIS IGBP 分类没有牧场类别，牧场归入草地。"),
    (7, "cropland", "耕地", "#c2b84e", [12, 14], "耕地（12）与耕地/自然镶嵌（14）占比最大。"),
    (8, "wetland", "湿地", "#4f8a6e", [11], "永久湿地（11）占比最大。"),
    (9, "urban", "城镇", "#8a8378", [13], "城镇用地（13）达到格内陆地采样点的 30% 以上。"),
    (10, "barren", "裸岩与荒地", "#bfae95", [16], "裸岩荒地（16）占比最大。"),
    (11, "ice", "冰雪", "#e8eef2", [15], "永久冰雪（15）占比最大。"),
]
COVER_NOTE = (
    "来自 MODIS 组合 L3 IGBP 陆地覆盖（NASA GIBS，2024 年，地理坐标 500 米级瓦片），"
    "在每个格子上按约 2.5 公里取样；水体（17）不计入陆地份额。城镇的判定用的是取样点占比，"
    "与图上其余比例一样取整到百分数。"
)
GROUPS = {
    "forest": (1, 2, 3, 4, 5),
    "crop": (12, 14),
    "grass": (9, 10),
    "shrub": (6, 7, 8),
    "wetland": (11,),
    "developed": (13,),
}
FOREST_ID = {1: 2, 2: 2, 3: 1, 4: 1, 5: 3}
GROUP_ID = {"scrub": 4, "shrub": 4, "grass": 5, "crop": 7, "wetland": 8, "developed": 9}
URBAN_ID = 9
PCT = {
    "forest": (1, 2, 3, 4, 5),
    "crop": (12, 14),
    "pasture": (),
    "grass": (9, 10),
    "shrub": (6, 7, 8),
    "wetland": (11,),
    "developed": (13,),
}

IGBP_TO_COVER = {
    1: 2, 2: 2, 3: 1, 4: 1, 5: 3, 6: 4, 7: 4, 8: 4, 9: 5, 10: 5,
    11: 8, 12: 7, 13: 9, 14: 7, 15: 11, 16: 10,
}
WATER_CLASS = 17


def classify_relief(mean: float, std: float) -> int:
    if mean >= 4500:
        return PEAKS
    if std >= 220 or mean >= 2000:
        return MOUNTAINS
    if std >= 60:
        return HILLS
    return FLAT


def is_valley_floor(samples: list[float]) -> bool:
    """True when the lower 60% of a hex's samples is flat lowland (within 60 m, under 400 m)."""
    if len(samples) < 6:
        return False
    v = sorted(samples)
    lo = v[: max(3, int(len(v) * 0.6))]
    return lo[-1] < 400 and lo[-1] - lo[0] < 60


def dominant_cover(counts: Counter, land: int) -> int:
    if not land:
        return 0
    if round(100 * counts[13] / land) >= URBAN_MIN_PCT:
        return URBAN_ID
    best, best_n = None, 0
    for g, classes in GROUPS.items():
        n = sum(counts[c] for c in classes)
        if n > best_n:
            best, best_n = g, n
    if best is None:
        return 0
    if best == "forest":
        return FOREST_ID[max((1, 2, 3, 4, 5), key=lambda c: counts[c])]
    return GROUP_ID[best]


def _project_shape(rings, proj: MapProjection) -> Shape:
    out = []
    for ring in rings:
        out.append([proj(lon, lat) for lon, lat in ring])
    return Shape(out)


def _simplify(ring: list[tuple[float, float]], tol: float = 0.4) -> list[tuple[float, float]]:
    """Drop points that are within `tol` km of the segment they sit on.

    The DataV county outlines have one vertex every few hundred metres; at a
    20 km hex size that is far more detail than the map can show, and keeping
    it would multiply the memory and the point-in-polygon cost.
    """
    if len(ring) < 3:
        return ring
    tol2 = tol * tol
    out = [ring[0]]
    for i in range(1, len(ring) - 1):
        ax, ay = out[-1]
        bx, by = ring[i]
        cx, cy = ring[i + 1]
        dx, dy = cx - ax, cy - ay
        n2 = dx * dx + dy * dy
        if n2 <= 0:
            t = 0.0
        else:
            t = max(0.0, min(1.0, ((bx - ax) * dx + (by - ay) * dy) / n2))
        px, py = ax + t * dx, ay + t * dy
        if (bx - px) ** 2 + (by - py) ** 2 > tol2:
            out.append((bx, by))
    out.append(ring[-1])
    return out if len(out) >= 3 else ring


def _abbr(name: str) -> str:
    for suf in ("特别行政区", "维吾尔自治区", "壮族自治区", "回族自治区", "自治区", "省", "市"):
        if name.endswith(suf):
            name = name[: -len(suf)]
            break
    for ethnic in ("维吾尔", "壮族", "回族"):
        name = name.replace(ethnic, "")
    return name[:3] or name


def build() -> None:
    bounds = load_interim("datav_boundaries_cn")
    terrain_meta = load_interim("terrain_tiles_cn")
    cover_meta = load_interim("gibs_landcover_cn")
    osm = load_interim("osm_features_cn")

    # --- projection ------------------------------------------------------
    xs, ys = [], []
    for code, prov in bounds["provinces"].items():
        for ring in prov["rings"]:
            for lon, lat in ring:
                x, y = PROJ(lon, lat)
                xs.append(x)
                ys.append(y)
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    proj = MapProjection(min_x=min_x, max_y=max_y, margin=MARGIN_KM, projection=PROJ)
    width = (max_x - min_x) + 2 * MARGIN_KM
    height = (max_y - min_y) + 2 * MARGIN_KM
    grid = HexGrid.covering(width, height, HEX_RADIUS_KM)
    print(f"    grid {grid.cols}x{grid.rows} = {grid.size} cells, {width:.0f}x{height:.0f} km")

    # --- shapes ----------------------------------------------------------
    province_codes = sorted(bounds["provinces"])
    province_names = {c: bounds["provinces"][c]["name"] for c in province_codes}
    province_shapes = [_project_shape(bounds["provinces"][c]["rings"], proj) for c in province_codes]
    province_index = ShapeIndex(province_shapes, cell_km=100.0)

    county_codes = sorted(bounds["counties"])
    county_names = {c: bounds["counties"][c]["name"] for c in county_codes}
    county_province = {c: bounds["counties"][c]["province"] for c in county_codes}
    county_prefecture = {c: bounds["counties"][c]["prefecture"] for c in county_codes}
    county_shapes = []
    for c in county_codes:
        rings = [_simplify(r) for r in bounds["counties"][c]["rings"]]
        county_shapes.append(_project_shape(rings, proj))
    county_index = ShapeIndex(county_shapes, cell_km=50.0)

    # --- rasters ---------------------------------------------------------
    terr = Terrarium(RAW / "terrain_tiles_cn" / "terrarium", terrain_meta["zoom"])
    igbp = Igbp(RAW / "gibs_landcover_cn" / "igbp", cover_meta["level"])
    rgb_class = _colormap_classes()

    # --- per-cell sampling ----------------------------------------------
    lattice = hex_lattice(HEX_RADIUS_KM, SAMPLE_STEP_KM)
    owner = [-1] * grid.size
    county = [-1] * grid.size
    elev = [-4000] * grid.size
    elev_max = [0] * grid.size
    water = [0] * grid.size
    relief = [0] * grid.size
    cover = [0] * grid.size
    pct = {k: [0] * grid.size for k in PCT}
    county_samples: list[list[int]] = [[] for _ in range(grid.size)]
    cell_samples: list[int] = [0] * grid.size
    sea_fraction: list[float] = [0.0] * grid.size

    for idx in range(grid.size):
        col, row = grid.col_row(idx)
        cx, cy = grid.center(col, row)
        own_points = [(cx, cy)] + [
            (cx + HEX_RADIUS_KM * math.cos(math.radians(60 * k - 30)),
             cy + HEX_RADIUS_KM * math.sin(math.radians(60 * k - 30)))
            for k in range(6)
        ]
        prov_votes = Counter()
        for px, py in own_points:
            p = province_index.locate(px, py)
            if p >= 0:
                prov_votes[p] += 1

        samples = []
        classes = Counter()
        land_pts = 0
        water_pts = 0
        for dx, dy in lattice:
            px, py = cx + dx, cy + dy
            lon, lat = proj.inverse(px, py)
            z = terr.elevation(lon, lat)
            rgb = igbp.rgb_at(lon, lat)
            cls = rgb_class.get(rgb) if rgb else None
            if cls == WATER_CLASS:
                water_pts += 1
                continue
            if cls:
                classes[cls] += 1
            if z is not None:
                land_pts += 1
                samples.append(z)

        total_pts = land_pts + water_pts
        sea_fraction[idx] = (water_pts / total_pts) if total_pts else 0.0
        cell_samples[idx] = land_pts

        if prov_votes and prov_votes.most_common(1)[0][1] * 2 >= len(own_points):
            owner[idx] = prov_votes.most_common(1)[0][0]
            # The county may only own the hex when it is inside the winning province.
            county_votes = Counter()
            hit = set()
            for px, py in own_points:
                c = county_index.locate(px, py)
                if c >= 0:
                    county_votes[c] += 1
                    hit.add(c)
            if county_votes:
                prov_code = province_codes[owner[idx]]
                local = {c: n for c, n in county_votes.items()
                         if county_province.get(county_codes[c]) == prov_code}
                if local:
                    county[idx] = max(local.items(), key=lambda kv: (kv[1], -kv[0]))[0]
            county_samples[idx] = sorted(hit)
        elif total_pts and water_pts >= 0.5 * total_pts:
            owner[idx] = WATER
        else:
            owner[idx] = FOREIGN

        if not samples:
            continue
        mean = sum(samples) / len(samples)
        std = math.sqrt(sum((s - mean) ** 2 for s in samples) / len(samples))
        elev[idx] = int(round(mean))
        elev_max[idx] = int(round(max(samples)))
        rel = classify_relief(mean, std)
        if rel > FLAT and is_valley_floor(samples):
            rel -= 1
        relief[idx] = rel
        if owner[idx] >= 0:
            # A Chinese cell that is mostly water is a lake.
            if total_pts and water_pts >= 0.4 * total_pts:
                water[idx] = LAKE
                owner[idx] = WATER
                county[idx] = -1
                cover[idx] = 0
                continue
            cover[idx] = dominant_cover(classes, land_pts)
            for key, class_list in PCT.items():
                if not class_list:
                    continue
                n = sum(classes[c] for c in class_list)
                pct[key][idx] = int(round(100 * n / land_pts)) if land_pts else 0

    # --- coastline ------------------------------------------------------
    # Water cells that touch land are the coastal strip; the rest is open sea.
    land_cells = [i for i in range(grid.size) if owner[i] >= 0 and water[i] != LAKE]
    is_water = [water[i] == LAKE or owner[i] == WATER for i in range(grid.size)]
    coastal = [False] * grid.size
    queue = deque()
    for i in land_cells:
        for n in grid.neighbours(i):
            if is_water[n] and not coastal[n]:
                coastal[n] = True
                queue.append(n)
    while queue:
        c = queue.popleft()
        for n in grid.neighbours(c):
            if is_water[n] and not coastal[n]:
                coastal[n] = True
                queue.append(n)
    for i in range(grid.size):
        if owner[i] == WATER:
            if coastal[i]:
                water[i] = COAST
                elev[i] = 0
            else:
                water[i] = OCEAN
                elev[i] = -4000
        elif water[i] == LAKE:
            water[i] = LAKE
        else:
            water[i] = LAND

    # --- rivers ----------------------------------------------------------
    rivers = []
    for r in osm["rivers"]:
        raw_pts = [proj(lon, lat) for lon, lat in r["pts"]]
        if len(raw_pts) < 2:
            continue
        length = sum(math.dist(a, b) for a, b in zip(raw_pts, raw_pts[1:]))
        if length < 30.0:
            continue
        pts = [raw_pts[0]]
        for p in raw_pts[1:-1]:
            if math.dist(pts[-1], p) >= 6.0:
                pts.append(p)
        if pts[-1] != raw_pts[-1]:
            pts.append(raw_pts[-1])
        rivers.append({"name": r["name"] or "无名河", "pts": [c for p in pts for c in p], "length": length})
    rivers.sort(key=lambda r: -r["length"])
    rivers = rivers[:150]
    for i, r in enumerate(rivers):
        r["rank"] = i + 1
        del r["length"]

    # --- output ----------------------------------------------------------
    states = [
        {"fips": code, "abbr": _abbr(province_names[code]), "name": province_names[code]}
        for code in province_codes
    ]
    counties = [{"geoid": code, "name": county_names[code]} for code in county_codes]

    nine_dash = []
    for ring in bounds["national"]["nine_dash"]:
        pts = [proj(lon, lat) for lon, lat in ring]
        nine_dash.append([c for p in pts for c in p])

    save_interim(
        "_world",
        {
            "vintage": "全国六边形地图（20 公里六边形）",
            "grid": grid.to_dict(),
            "width": width,
            "height": height,
            "margin": MARGIN_KM,
            "projection": {"type": "albers", "lat1": 25.0, "lat2": 47.0, "lat0": 35.0, "lon0": 105.0,
                           "min_x": min_x, "max_y": max_y},
            "owner": owner,
            "county": county,
            "elev": elev,
            "elev_max": elev_max,
            "water": water,
            "relief": relief,
            "cover": cover,
            "pct": pct,
            "county_samples": county_samples,
            "cell_samples": cell_samples,
            "province_codes": province_codes,
            "county_codes": county_codes,
            "province_names": province_names,
            "county_names": county_names,
            "county_province": county_province,
            "county_prefecture": county_prefecture,
            "prefecture_codes": sorted(bounds["prefectures"]),
            "prefecture_names": {c: bounds["prefectures"][c]["name"] for c in bounds["prefectures"]},
        },
    )

    write_web(
        "world.json",
        {
            "version": 2,
            "grid": grid.to_dict(),
            "width": width,
            "height": height,
            "margin": MARGIN_KM,
            "projection": {"type": "albers", "lat1": 25.0, "lat2": 47.0, "lat0": 35.0, "lon0": 105.0,
                           "min_x": min_x, "max_y": max_y},
            "owner": owner,
            "county": county,
            "elev": elev,
            "elev_max": elev_max,
            "water": water,
            "relief": relief,
            "cover": cover,
            "pct": pct,
            "tables": {
                "water": WATER_TABLE,
                "relief": RELIEF_TABLE,
                "cover": [
                    {"id": cid, "key": key, "name": name, "color": color, "igbp": igbp_classes, "rule": rule}
                    for cid, key, name, color, igbp_classes, rule in COVER
                ],
                "notes": {
                    "water": WATER_NOTE,
                    "relief": RELIEF_NOTE,
                    "cover": COVER_NOTE,
                },
            },
            "states": states,
            "counties": counties,
            "rivers": rivers,
            "nine_dash": nine_dash,
        },
    )


_COLORMAP = None


def _colormap_classes() -> dict:
    """RGB -> IGBP class, from the GIBS colour map saved with the land-cover tiles."""
    global _COLORMAP
    if _COLORMAP is not None:
        return _COLORMAP
    import xml.etree.ElementTree as ET

    path = RAW / "gibs_landcover_cn" / "colormap.xml"
    table: dict[tuple[int, int, int], int] = {}
    if path.exists():
        root = ET.fromstring(path.read_text(encoding="utf-8"))
        for entry in root.iter("ColorMapEntry"):
            rgb = entry.get("rgb")
            src = entry.get("sourceValue")
            if not rgb or not src:
                continue
            r, g, b = (int(v) for v in rgb.split(","))
            for part in src.split(","):
                part = part.strip()
                if part.isdigit():
                    table[(r, g, b)] = int(part)
    _COLORMAP = table
    return table
