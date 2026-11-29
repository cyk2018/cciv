"""infrastructure.json — 全国的公路、铁路、港口与机场。

四川版是从 21 个市州的 GeoJSON 手工算的；全国版改成从 OpenStreetMap 的要素算：

* 公路：OpenStreetMap 的 motorway（高速公路）、trunk（国道）与 primary（省道与主干道），
  采样后吸附到相邻六边形中心之间的连线；
* 铁路：OpenStreetMap 的 rail 线路，同样采样成六边形连线；
* 港口：``ports_cn`` interim（交通运输部的港口表）；
* 机场：``airports_cn`` interim（民航局的机场表）。

全国有 2 800 多个县级单元，OSM 要素数以十万计，所以这里做了两级控制：
一是在原始折线上按固定步长抽稀（1.5 公里一个点），二是对省道与主干道按比例抽样，
使文件保持在可用的体积内。两级规则都写在 ``rules`` 里，抽样比例也写进 ``summary``。

本模块同时导出 ``hex_distance`` 与 ``hex_walk``（与四川版同名同签名），
``trade_sc.py`` 的移植版依赖这两个函数。
"""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from pathlib import Path

from ..core.store import load_interim, save_interim, write_web
from . import cn_common
from .cn_geo import grid, projection, world

REQUIRES = ["_world", "osm_features_cn", "ports_cn", "airports_cn"]
PRODUCES = ["infrastructure.json", "_infrastructure"]

# 折线上相邻采样点的最大距离（地图公里）。
SAMPLE_KM = 1.5
# 文件体积上限：公路连线的条数上限（铁路另算）。
MAX_ROAD_LINKS = 200_000
# 名字太长的公路不写名字，只画线。
MAX_NAME_CHARS = 14

ROAD_CLASSES = [{"id": "motorway", "name": "高速公路"}, {"id": "trunk", "name": "国道与主干道"}]
RAIL_TIERS = [{"id": "main", "name": "干线铁路"}, {"id": "secondary", "name": "支线铁路"}]
# 机场的规模类：按民航局旅客吞吐量排名划分，不是民航局的「枢纽机场」认定。
HUBS = {
    "L": "超大机场（旅客吞吐量全国前 10）",
    "M": "大机场（全国前 30）",
    "S": "中型机场（全国前 100）",
    "N": "其他运输机场",
}

RULES = {
    "roads": "OpenStreetMap 的 motorway（高速公路）与 trunk、primary（国道、省道与主干道）。"
             "每条折线按 1.5 公里抽稀一次并吸附到相邻格子中心的连线上；0 类为 motorway，"
             "1 类为 trunk 与 primary。OpenStreetMap 的道路走向是地图艺术，不是交通量统计。",
    "road_sampling": "全国的路网要素数以十万计，为了让文件可用，省道与主干道（1 类）里"
                     "没有编号的连线按比例抽样；带国道/省道编号（ref）的连线全部保留。"
                     "实际保留比例见 summary.roads.primary_kept_ratio。",
    "rail": "OpenStreetMap 的铁路（rail）线路，按 1.5 公里抽稀并吸附到格子连线。"
            "OpenStreetMap 只收录了部分铁路，且不含运量数据。",
    "ports": "港口来自交通运输部《港口货物、集装箱吞吐量》的公开表，数值是货物吞吐量"
             "（万吨）与集装箱吞吐量（万标准箱）；表里没有坐标，港口按名字落在对应城市的"
             "六边形上，并在明细里标注落点精度。",
    "airports": "机场来自中国民航局《全国民用运输机场吞吐量排名》，数值是旅客吞吐量（人次）；"
                "坐标取自 OurAirports 的真实位置，匹配不上的按城市中心落点并标注精度。"
                "规模类 L/M/S/N 按吞吐量排名划分，不是民航局的枢纽机场认定。",
}

# 六边形网格的 axial 坐标换算（与四川版一致）。
def _axial(grid_obj, cell):
    col, row = grid_obj.col_row(cell)
    return col - (row - (row & 1)) // 2, row


def _from_axial(grid_obj, q, r):
    col = q + (r - (r & 1)) // 2
    if 0 <= col < grid_obj.cols and 0 <= r < grid_obj.rows:
        return grid_obj.index(col, r)
    return -1


def hex_distance(grid_obj, a, b):
    """The number of hex steps between two cells (四川版同名函数，移植版依赖它)。"""
    (q1, r1), (q2, r2) = _axial(grid_obj, a), _axial(grid_obj, b)
    return (abs(q1 - q2) + abs(r1 - r2) + abs((q1 + r1) - (q2 + r2))) // 2


def hex_walk(grid_obj, a, b):
    """The hex cells on the straight line between two cells (四川版同名函数)。"""
    n = hex_distance(grid_obj, a, b)
    if n <= 1:
        return [a, b] if a != b else [a]
    (q1, r1), (q2, r2) = _axial(grid_obj, a), _axial(grid_obj, b)
    out = []
    for i in range(n + 1):
        t = i / n
        x = q1 + (q2 - q1) * t + 1e-6
        z = r1 + (r2 - r1) * t + 1e-6
        y = -x - z
        rx, ry, rz = round(x), round(y), round(z)
        dx, dy, dz = abs(rx - x), abs(ry - y), abs(rz - z)
        if dx > dy and dx > dz:
            rx = -ry - rz
        elif dy <= dz:
            rz = -rx - ry
        c = _from_axial(grid_obj, rx, rz)
        if c >= 0 and (not out or out[-1] != c):
            out.append(c)
    return out


def _num(row: dict, *keys):
    for key in keys:
        value = row.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None


def _text(row: dict, *keys):
    for key in keys:
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _records(interim, *keys):
    """The list of rows in an interim, whichever shape the source used."""
    if not interim:
        return []
    if isinstance(interim, list):
        return [row for row in interim if isinstance(row, dict)]
    if isinstance(interim, dict):
        for key in keys:
            value = interim.get(key)
            if isinstance(value, list):
                return [row for row in value if isinstance(row, dict)]
    return []


def _maybe_interim(name: str):
    """load_interim, but None (with a warning) when the source has not been built yet."""
    try:
        return load_interim(name)
    except FileNotFoundError:
        print(f"    ! {name}: 还没有生成，这个 builder 先用它能拿到的数据")
        return None


def _decimate(points, tol_km: float, lat: float):
    """Keep one point per ~tol_km along the line (degrees → km, cheap pre-pass)."""
    if not points:
        return []
    tol_lat = tol_km / 110.57
    kx = math.cos(math.radians(lat)) or 1.0
    out = []
    last_lon = last_lat = None
    for lon, lat in points:
        if last_lon is None or abs(lat - last_lat) >= tol_lat or abs(lon - last_lon) * kx * 111.32 >= tol_km:
            out.append((lon, lat))
            last_lon, last_lat = lon, lat
    first, last = points[0], points[-1]
    if not out or out[-1] != (last[0], last[1]):
        out.append((last[0], last[1]))
    if out[0] != (first[0], first[1]):
        out.insert(0, (first[0], first[1]))
    return out


def _sample_runs(grid_obj, pts, owner):
    """The hex-cell runs a polyline passes through (foreign land breaks the run)."""
    runs, run = [], []
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        steps = max(1, int(math.ceil(math.hypot(x1 - x0, y1 - y0) / SAMPLE_KM)))
        dx = (x1 - x0) / steps
        dy = (y1 - y0) / steps
        for i in range(steps):
            cell = grid_obj.cell_at(x0 + dx * i, y0 + dy * i)
            if cell < 0:
                continue
            if owner[cell] == -2:          # 境外陆地：不画
                if len(run) > 1:
                    runs.append(run)
                run = []
                continue
            if not run or run[-1] != cell:
                run.append(cell)
    if pts:
        cell = grid_obj.cell_at(*pts[-1])
        if cell >= 0 and owner[cell] != -2 and (not run or run[-1] != cell):
            run.append(cell)
    if len(run) > 1:
        runs.append(run)
    return runs


def _links_of(grid_obj, run, neighbours):
    """The hex-to-hex links of one run, filling gaps with hex_walk."""
    walk = []
    for cell in run:
        # 走回头路的点（回到前一个格子的邻居）删掉，让连线保持直。
        while len(walk) >= 2 and cell in neighbours(walk[-2]):
            walk.pop()
        if walk and walk[-1] == cell:
            continue
        walk.append(cell)
    out = []
    for a, b in zip(walk, walk[1:]):
        if b in neighbours(a):
            out.append((a, b) if a < b else (b, a))
            continue
        path = hex_walk(grid_obj, a, b)
        for u, v in zip(path, path[1:]):
            if u != v:
                out.append((u, v) if u < v else (v, u))
    return out


def _hash01(a: int, b: int) -> int:
    return (a * 73856093 ^ b * 19349663) & 0xFFFFFFFF


def _build_roads(grid_obj, proj, owner, osm):
    """The road network as hex-to-hex links, with the OSM name of the best way."""
    neighbours_cache: dict[int, list[int]] = {}

    def neighbours(cell):
        cached = neighbours_cache.get(cell)
        if cached is None:
            cached = grid_obj.neighbours(cell)
            neighbours_cache[cell] = cached
        return cached

    # (a, b) → [rank, name, has_ref]; rank 0 motorway, 1 trunk, 2 primary.
    links: dict[tuple[int, int], list] = {}
    roads = osm.get("roads") or []
    for feature in roads:
        highway = feature.get("highway")
        rank = 0 if highway == "motorway" else (1 if highway == "trunk" else 2)
        raw = feature.get("pts") or []
        if len(raw) < 2:
            continue
        name = (feature.get("ref") or feature.get("name") or "").strip()
        has_ref = bool((feature.get("ref") or "").strip())
        points = _decimate(raw, SAMPLE_KM, sum(p[1] for p in raw) / len(raw))
        pts = [proj(lon, lat) for lon, lat in points]
        for run in _sample_runs(grid_obj, pts, owner):
            for a, b in _links_of(grid_obj, run, neighbours):
                if owner[a] == -2 or owner[b] == -2:
                    continue
                if owner[a] < 0 and owner[b] < 0:
                    continue
                row = links.get((a, b))
                if row is None:
                    links[(a, b)] = [rank, name or None, has_ref]
                else:
                    if rank < row[0]:
                        row[0] = rank
                        row[1] = name or row[1]
                        row[2] = row[2] or has_ref
                    elif rank == row[0] and not row[1] and name:
                        row[1] = name
                        row[2] = row[2] or has_ref
                    elif rank == row[0] and has_ref and not row[2]:
                        row[2] = True
    return links


def _select_roads(links):
    """Keep every expressway and trunk link; sample the province-level ones."""
    motorway, trunk, primary = [], [], []
    for (a, b), (rank, name, has_ref) in links.items():
        if rank == 0:
            motorway.append((a, b, name, has_ref))
        elif rank == 1:
            trunk.append((a, b, name, has_ref))
        else:
            primary.append((a, b, name, has_ref))
    keep = motorway + trunk
    numbered = [row for row in primary if row[3]]
    others = [row for row in primary if not row[3]]
    stride = 1
    while True:
        sampled = [row for row in others if _hash01(row[0], row[1]) % stride == 0]
        if len(keep) + len(numbered) + len(sampled) <= MAX_ROAD_LINKS or stride > 64:
            break
        stride += 1
    keep.extend(numbered)
    keep.extend(sampled)
    return keep, {
        "motorway": len(motorway),
        "trunk": len(trunk),
        "primary_total": len(primary),
        "primary_numbered": len(numbered),
        "primary_sampled": len(sampled),
        "primary_stride": stride,
    }


def _build_rail(grid_obj, proj, owner, osm):
    """The rail network as hex-to-hex links."""
    neighbours_cache: dict[int, list[int]] = {}

    def neighbours(cell):
        cached = neighbours_cache.get(cell)
        if cached is None:
            cached = grid_obj.neighbours(cell)
            neighbours_cache[cell] = cached
        return cached

    links = set()
    for feature in osm.get("rail") or []:
        raw = feature.get("pts") or []
        if len(raw) < 2:
            continue
        points = _decimate(raw, SAMPLE_KM, sum(p[1] for p in raw) / len(raw))
        pts = [proj(lon, lat) for lon, lat in points]
        for run in _sample_runs(grid_obj, pts, owner):
            for a, b in _links_of(grid_obj, run, neighbours):
                if owner[a] == -2 or owner[b] == -2:
                    continue
                if owner[a] < 0 and owner[b] < 0:
                    continue
                links.add((a, b))
    return sorted(links)


def _place(g, w, proj, lon: float, lat: float) -> int:
    """The hex a lon/lat belongs to, snapped to the nearest hex that has a county."""
    x, y = proj(lon, lat)
    cell = g.cell_at(x, y)
    if cell < 0:
        return -1
    owner, county = w["owner"], w["county"]
    if owner[cell] >= 0 and county[cell] >= 0:
        return cell
    from collections import deque

    seen = {cell}
    queue = deque([(cell, 0)])
    while queue:
        current, depth = queue.popleft()
        if depth >= 8:
            continue
        for neighbour in g.neighbours(current):
            if neighbour in seen:
                continue
            seen.add(neighbour)
            if owner[neighbour] >= 0 and county[neighbour] >= 0:
                return neighbour
            queue.append((neighbour, depth + 1))
    return -1


def _county_code(w, cell: int):
    index = w["county"][cell]
    if index < 0 or index >= len(w["county_codes"]):
        return None
    return w["county_codes"][index]


def _state_of(counties: dict, w, code):
    row = counties.get(code)
    if row and row.get("province_name"):
        return row["province_name"]
    province = w["county_province"].get(code)
    return w["province_names"].get(province)


def _site_at(g, w, proj, counties, lon, lat):
    x, y = proj(lon, lat)
    cell = _place(g, w, proj, lon, lat)
    if cell < 0:
        return None
    code = _county_code(w, cell)
    if not code:
        return None
    state = _state_of(counties, w, code)
    if not state:
        return None
    return {"x": round(x, 1), "y": round(y, 1), "cell": cell, "county": code,
            "cbsa": code, "state": state, "lon": round(lon, 4), "lat": round(lat, 4)}


def _norm_place(name: str) -> str:
    """A comparable key for a place name（「大连市」与「大连」是同一个地方）。"""
    text = re.sub(r"[（(].*?[)）]", "", name or "").strip()
    text = text.replace(" ", "").replace("　", "")
    for suffix in ("市", "县", "区", "镇", "乡", "村", "港", "港口", "码头"):
        if text.endswith(suffix) and len(text) > len(suffix):
            text = text[: -len(suffix)]
            break
    return text


def _place_index(osm):
    """OSM place name → (lon, lat); a city wins over a town with the same name."""
    index = {}
    for row in osm.get("places") or []:
        name = (row.get("name") or "").strip()
        lon, lat = row.get("lon"), row.get("lat")
        if not name or lon is None or lat is None:
            continue
        rank = {"city": 0, "town": 1, "village": 2}.get(row.get("place"), 3)
        key = _norm_place(name)
        current = index.get(key)
        if current is None or rank < current[0]:
            index[key] = (rank, float(lon), float(lat))
    return {key: (value[1], value[2]) for key, value in index.items()}


def _candidates(name, place_index, prefecture_centres, county_centres):
    """Where a named site could be, best guess first."""
    key = _norm_place(name)
    out = []
    if key in place_index:
        out.append((place_index[key], "city"))
    for size in range(len(key) - 1, 1, -1):        # 宁波舟山 → 宁波舟山 / 宁波舟 / 宁波
        head, tail = key[:size], key[size:]
        if head in place_index:
            out.append((place_index[head], "city"))
        if tail in place_index:
            out.append((place_index[tail], "city"))
    for centres, precision in ((prefecture_centres, "prefecture"), (county_centres, "county")):
        if key in centres:
            out.append((centres[key], precision))
    seen, unique = set(), []
    for (lon, lat), precision in out:
        if (round(lon, 4), round(lat, 4)) in seen:
            continue
        seen.add((round(lon, 4), round(lat, 4)))
        unique.append(((lon, lat), precision))
    return unique


def _locate(g, w, proj, counties, name, province, place_index, prefecture_centres, county_centres):
    """Place a named site on the map; returns (site dict, precision) or (None, None)."""
    fallback = None
    for (lon, lat), precision in _candidates(name, place_index, prefecture_centres, county_centres):
        at = _site_at(g, w, proj, counties, lon, lat)
        if at is None:
            continue
        if province and at["state"] != province:
            fallback = fallback or (at, precision)
            continue
        return at, precision
    return fallback if fallback else (None, None)


def _hub_of(rank):
    """The size class of an airport, from its passenger ranking."""
    if rank is None:
        return "N"
    if rank <= 10:
        return "L"
    if rank <= 30:
        return "M"
    if rank <= 100:
        return "S"
    return "N"


def build() -> None:
    w = world()
    g = grid(w)
    proj = projection(w)
    owner = w["owner"]
    table = cn_common.county_table()
    counties = table["counties"]
    osm = load_interim("osm_features_cn") or {}

    link_table = _build_roads(g, proj, owner, osm)
    kept, road_stats = _select_roads(link_table)
    roads = []
    for a, b, name, _has_ref in kept:
        cls = 0 if link_table[(a, b)][0] == 0 else 1
        label = name if name and len(name) <= MAX_NAME_CHARS else None
        roads.append([a, b, cls, label])
    roads.sort()

    rail_links = _build_rail(g, proj, owner, osm)
    rail = [[a, b, 0] for a, b in rail_links]

    # --- ports and airports ---------------------------------------------
    place_index = _place_index(osm)
    bounds = table.get("bounds") or {}
    prefecture_centres = {}
    for code, feat in (bounds.get("prefectures") or {}).items():
        centre = feat.get("center")
        if centre:
            prefecture_centres[_norm_place(feat.get("name") or "")] = (float(centre[0]), float(centre[1]))
    county_centres = {}
    for code, row in counties.items():
        centre = row.get("center")
        if centre:
            county_centres[_norm_place(row.get("name") or "")] = (float(centre[0]), float(centre[1]))

    ports = []
    unplaced_ports = []
    for index, row in enumerate(_records(_maybe_interim("ports_cn"), "ports", "rows", "data", "features")):
        name = _text(row, "name", "port_name") or ("\u6e2f\u53e3 %d" % (index + 1))
        province = _text(row, "province")
        lon = _num(row, "lon", "longitude", "lng")
        lat = _num(row, "lat", "latitude")
        precision = "coordinate"
        if lon is None or lat is None:
            at, precision = _locate(g, w, proj, counties, name, province,
                                    place_index, prefecture_centres, county_centres)
        else:
            at = _site_at(g, w, proj, counties, lon, lat)
        if at is None:
            unplaced_ports.append({"name": name, "province": province})
            continue
        cargo = _num(row, "cargo_10k_tons", "tons", "cargo_tons", "throughput", "freight")
        containers = _num(row, "container_10k_teu", "containers", "containers_teu", "teu")
        outer = _num(row, "outer_cargo", "foreign")
        inner = _num(row, "inner_cargo", "domestic")
        section = _text(row, "section")
        ports.append({
            "id": _text(row, "id") or ("port-%d" % (index + 1)),
            "name": name,
            "type": _text(row, "type") or ("coastal" if section == "\u6cbf\u6d77" else "inland"),
            "section": section or None,
            "rank": index + 1,
            "tons": int(round(cargo * 10000)) if cargo is not None else None,
            "cargo_10k_tons": cargo,
            "domestic": int(round(inner * 10000)) if inner is not None else None,
            "foreign": int(round(outer * 10000)) if outer is not None else None,
            "imports": None,
            "exports": None,
            "containers_teu": int(round(containers * 10000)) if containers is not None else None,
            "container_10k_teu": containers,
            "year": int(_num(row, "year") or 0) or None,
            "precision": precision,
            **at,
        })
    ports.sort(key=lambda p: -(p["tons"] or 0))
    for rank, port in enumerate(ports, 1):
        port["rank"] = rank

    airports = []
    unplaced_airports = []
    for index, row in enumerate(_records(_maybe_interim("airports_cn"), "airports", "rows", "data", "features")):
        name = _text(row, "name", "airport") or ("\u673a\u573a %d" % (index + 1))
        province = _text(row, "province")
        city = _text(row, "city")
        lon = _num(row, "lon", "longitude", "lng")
        lat = _num(row, "lat", "latitude")
        precision = "coordinate"
        if lon is None or lat is None:
            at, precision = _locate(g, w, proj, counties, city or name, province,
                                    place_index, prefecture_centres, county_centres)
        else:
            at = _site_at(g, w, proj, counties, lon, lat)
        if at is None:
            unplaced_airports.append({"name": name, "city": city})
            continue
        enplanements = _num(row, "enplanements", "passengers", "throughput")
        cargo_tons = _num(row, "cargo_tons", "cargo")
        rank = _num(row, "rank", "passenger_rank")
        airports.append({
            "id": _text(row, "id", "iata") or ("airport-%d" % (index + 1)),
            "name": name,
            "name_en": _text(row, "name_en") or None,
            "city": city,
            "iata": _text(row, "iata") or None,
            "hub": _text(row, "hub") or _hub_of(int(rank) if rank is not None else None),
            "enplanements": int(enplanements) if enplanements is not None else None,
            "enplanements_prev": _num(row, "enplanements_prev", "passengers_prev"),
            "cargo_kg": int(round(cargo_tons * 1000)) if cargo_tons is not None else None,
            "movements": _num(row, "movements"),
            "rank": int(rank) if rank is not None else None,
            "year": int(_num(row, "year") or 0) or None,
            "precision": precision,
            **at,
        })
    airports.sort(key=lambda a: -(a["enplanements"] or 0))

    # --- statistics -----------------------------------------------------
    road_cells = {c for a, b, *_ in roads for c in (a, b) if owner[c] >= 0}
    rail_cells = {c for a, b, _ in rail for c in (a, b) if owner[c] >= 0}
    land = sum(1 for o in owner if o >= 0)
    expressway_links = sum(1 for r in roads if r[2] == 0)
    summary = {
        "note": "统计的都是 web/data/infrastructure.json 里画出来的要素本身："
                "公路与铁路是六边形之间的连线，不是里程数；港口与机场是落在陆地图子上的点。",
        "roads": {
            "expressway_links": expressway_links,
            "trunk_links": len(roads) - expressway_links,
            "total_links": len(roads),
            "land_hexes": len(road_cells),
            "all_land_hexes": land,
            "motorway_links": road_stats["motorway"],
            "trunk_only_links": road_stats["trunk"],
            "primary_links_total": road_stats["primary_total"],
            "primary_links_numbered": road_stats["primary_numbered"],
            "primary_links_sampled": road_stats["primary_sampled"],
            "primary_stride": road_stats["primary_stride"],
            "primary_kept_ratio": (round((road_stats["primary_numbered"] + road_stats["primary_sampled"])
                                         / road_stats["primary_total"], 4)
                                   if road_stats["primary_total"] else None),
        },
        "rail": {"links": len(rail), "hexes": len(rail_cells)},
        "ports": {"count": len(ports), "unplaced": len(unplaced_ports),
                  "coastal": sum(1 for p in ports if p["type"] == "coastal"),
                  "inland": sum(1 for p in ports if p["type"] == "inland"),
                  "cargo_tons": sum(p["tons"] or 0 for p in ports),
                  "containers_teu": sum(p["containers_teu"] or 0 for p in ports)},
        "airports": {"count": len(airports), "unplaced": len(unplaced_airports),
                     "with_coordinates": sum(1 for a in airports if a["precision"] == "coordinate"),
                     "passengers": sum(a["enplanements"] or 0 for a in airports)},
        "provinces": len({p["state"] for p in ports} | {a["state"] for a in airports}),
        "unplaced_ports": unplaced_ports,
        "unplaced_airports": unplaced_airports,
    }

    doc = {
        "version": 1,
        "vintage": {
            "roads": "OpenStreetMap（OpenFreeMap 矢量瓦片）",
            "rail": "OpenStreetMap（OpenFreeMap 矢量瓦片）",
            "ports": "交通运输部《港口货物、集装箱吞吐量》",
            "airports": "中国民用航空局公布的民用运输机场表",
        },
        "sources": ["osm_features_cn", "ports_cn", "airports_cn"],
        "rules": RULES,
        "road_classes": ROAD_CLASSES,
        "rail_tiers": RAIL_TIERS,
        "hubs": HUBS,
        "roads": roads,
        "rail": rail,
        "ports": ports,
        "airports": airports,
        "summary": summary,
    }
    write_web("infrastructure.json", doc)
    save_interim("_infrastructure", {
        "summary": summary,
        "road_classes": ROAD_CLASSES,
        "rail_tiers": RAIL_TIERS,
        "ports": ports,
        "airports": airports,
    })
    print("    infrastructure: %d road links (%d expressway) on %d hexes; %d rail links; "
          "%d ports, %d airports"
          % (len(roads), expressway_links, len(road_cells), len(rail), len(ports), len(airports)))


def check(web_dir) -> list:
    """Validate infrastructure.json against the map (called by ``python -m pipeline check``)."""
    web_dir = Path(web_dir)
    path = web_dir / "infrastructure.json"
    if not path.exists():
        return [("NOTE", "infrastructure.json: missing (optional, skipped)")]
    out = []
    bad = lambda message: out.append(("FAIL", "infrastructure.json: " + message))  # noqa: E731
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        return [("FAIL", "infrastructure.json: invalid JSON (%s)" % exc)]
    for key in ("version", "vintage", "sources", "road_classes", "rail_tiers", "roads", "rail",
                "ports", "airports", "summary"):
        if key not in doc:
            bad("missing key %r" % key)
    if out:
        return out
    world_path = web_dir / "world.json"
    owner = None
    if world_path.exists():
        owner = json.loads(world_path.read_text(encoding="utf-8")).get("owner")
    for key in ("roads", "rail"):
        links = doc[key]
        seen = set()
        invalid = 0
        for link in links:
            if not isinstance(link, list) or len(link) < 3:
                invalid += 1
                continue
            a, b = link[0], link[1]
            if not (isinstance(a, int) and isinstance(b, int) and 0 <= a < b):
                invalid += 1
                continue
            if (a, b) in seen:
                invalid += 1
                continue
            seen.add((a, b))
            if owner and owner[a] < 0 and owner[b] < 0:
                invalid += 1
        if invalid:
            bad("%s: %d invalid links" % (key, invalid))
        else:
            out.append(("PASS", "infrastructure.json %s: %d links" % (key, len(links))))
    for key in ("ports", "airports"):
        for site in doc[key]:
            cell = site.get("cell")
            if owner is not None and not (isinstance(cell, int) and 0 <= cell < len(owner)
                                          and owner[cell] >= 0):
                bad("%s %r: cell %r is not Chinese land" % (key, site.get("id"), cell))
    out.append(("NOTE", "infrastructure.json: %d ports, %d airports" % (
        len(doc["ports"]), len(doc["airports"]))))
    return out
