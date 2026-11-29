"""trade.json — 全国 34 个省级区域之间的货运通道（示意走向）。

四川版的 trade 是 21 个市州、40 条通道；全国版改成 34 个省级区域、约 90 条通道。

**通道不是实测货运量。** 中国没有公开的、按省对发布的起讫点货运调查，
所以这里的每一条通道都是「依据公开交通网络推算的示意走向」：

* 走向：在地图的六边形格子上求最短路，但**真实交通网上的相邻格子代价更低**：
  干线铁路上的相邻格子代价 0.35，高速公路/国道上的 0.65，其余格子 1.0，
  境外陆地 1.8。于是路径会尽量贴着公开的交通网络走，网络断开的地方才走直线；
  route 上的 network_km / network_share 标出有多少里程真的走在网上。
  （infrastructure.json 的连线是从 OpenStreetMap 抽出来的，20 公里的六边形上
  高速与铁路被切成很多互不相连的小段，直接在它上面求最短路几乎处处不连通。）
* 起讫点：每条通道从该省在交通网上**最忙的格子**（公路与铁路连线最多的那个）
  起讫——那是这个省真正的货运集散地；这个格子的经纬度取它所在县市区的中心。
* 规模：各省的**货运量**（分省年度数据，2023 年，万吨）是真实数字，没有的省
  退回地区生产总值，再没有就用人口。
* 选取：用「规模 × 距离衰减」的引力模型给省对排序（权重 ∝ 规模i × 规模j ÷ 距离^1.1），
  只用来排序，不是流量。
* 吨位与货值：按「90 条通道的运量合计 = 各省货运量合计的 8%」这个写明的假设校准，
  货值再乘一个写明的平均货值假设（8 000 元/吨）。这两项都是**构造值**。
* 进出口：来自国家统计局分省年度数据（2023 年，亿元），是**公布值**；
  该指标只给总额，不给进口/出口分列，港澳台未公布，因此留 null。
"""

from __future__ import annotations

import heapq
import json
import math
from collections import Counter
from pathlib import Path

from ..core.paths import WEB_DATA
from ..core.store import load_interim, save_interim, write_web
from . import cn_common
from .cn_geo import grid, land_cell_for, projection, world
from .infrastructure_cn import hex_distance, hex_walk

REQUIRES = [
    "_world",
    "infrastructure.json",
    "datav_boundaries_cn",
    "census_county_2020",
    "county_gdp",
    "nbs_province_panel",
]
PRODUCES = ["trade.json"]

N_ROUTES = 90
MIN_KM = 60.0
SHARE_DIST = 1.1
EARTH_RADIUS_KM = 6371.0088

# 六边形格子上走一步的代价：干线铁路 0.35，公路 0.65，其余（没有交通网）1.0。
COST_RAIL = 0.35
COST_ROAD = 0.65
COST_PLAIN = 1.0

# 分省年度数据里的货运量年份，以及通道运量的校准口径。
FREIGHT_YEAR = 2023
# 进出口总额在分省年度数据里的最新公布年份。
TRADE_YEAR = 2023
CALIBRATION_SHARE = 0.08
# 平均每吨货值 8 000 元，用来把构造运量换成货值。
YUAN_PER_TON = 8000.0

MODES = [
    {"id": "truck", "name": "公路"},
    {"id": "rail", "name": "铁路"},
    {"id": "water", "name": "水运"},
    {"id": "air", "name": "航空"},
    {"id": "multiple", "name": "多式联运"},
    {"id": "pipeline", "name": "管道"},
    {"id": "other", "name": "其他"},
]

# 商品构成（构造值用）：按两省第二产业占比从两省的实际产业结构中抽取。
COMMODITIES = {
    "01": "电子信息与装备",
    "02": "食品饮料",
    "03": "化工与新材料",
    "04": "能源与电力",
    "05": "矿产与建材",
    "06": "轻工与纺织",
    "07": "农产品",
    "08": "医药健康",
    "09": "综合货物",
}

RULE = (
    "全国没有公开的省级起讫点货运调查，因此本文件是**示意走向**，不是实测 OD 数据。"
    "做法：用各省的货运量（分省年度数据，万吨；没有的退回 GDP 或人口）构造"
    "「规模 × 距离衰减」的引力模型（权重 ∝ 规模i × 规模j ÷ 直线距离^1.1），只用来给省对排序；"
    "再把排在前面的省对在真实的交通网络上（infrastructure.json 的高速公路、国道与干线铁路）"
    "求最短路，得到通道的走向与长度。每条通道从两省在交通网上最忙的格子起讫"
    "（公路与铁路连线最多的那个，也就是该省的货运集散地），经纬度取其所在县市区的中心。"
    "tons_k 是构造值：把引力权重按「90 条通道合计 = 各省货运量合计的 8%」这个写明的假设"
    "换算成吨位；value_musd 再乘一个写明的平均货值假设（8 000 元/吨）；"
    "商品构成按两省第二产业占比抽取。三者都只表达相对强弱，不能当统计数字引用。"
)

PATH_NOTE = (
    "路径是画线辅助，不是货运实际走线：在地图的六边形格子上求最短路，"
    "真实交通网（infrastructure.json 的高速公路、国道与干线铁路）上的格子代价更低，"
    "所以路径尽量贴着公开的交通网络走；长度按地图上相邻格子的中心距累加，"
    "network_km 是其中真正走在网络上的那一段。起讫点是两省在交通网上最忙的格子。"
)

NOTES = (
    "通道为依据公开交通网络推算的示意走向，不代表实际货运量。"
    "每个 route 带 kind（highway / rail）与 length_km（地图路径长度，公里）；"
    "weight 是引力模型的排序权重，无量纲；tons_k、value_musd、tmiles_m 与商品构成是**构造值**"
    "（见 rule），不是实测数据；各 zone 的 GDP、人口、产业结构、货运量与公路里程是真实数字；"
    "省内货运没有可引用的口径，是 null；进出口按国家统计局公布的 2023 年省级总额给出，"
    "来源没有公布进口与出口的分列，因此不拆成两项。"
)


def _haversine(lon0, lat0, lon1, lat1) -> float:
    """大圆距离（公里）。"""
    p0, p1 = math.radians(lat0), math.radians(lat1)
    dp = p1 - p0
    dl = math.radians(lon1 - lon0)
    a = math.sin(dp / 2) ** 2 + math.cos(p0) * math.cos(p1) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def _graph(links):
    """把 infrastructure.json 的连线表变成无向边集合。"""
    edges = set()
    for link in links or []:
        if not isinstance(link, (list, tuple)) or len(link) < 2:
            continue
        a, b = int(link[0]), int(link[1])
        if a == b:
            continue
        edges.add((a, b) if a < b else (b, a))
    return edges


def _dijkstra(adj, start):
    """单源最短路，返回 (距离表, 前驱表)。"""
    dist = {start: 0.0}
    prev = {}
    pq = [(0.0, start)]
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist.get(u, math.inf):
            continue
        for v, cost in adj.get(u, ()):
            nd = d + cost
            if nd < dist.get(v, math.inf):
                dist[v] = nd
                prev[v] = u
                heapq.heappush(pq, (nd, v))
    return dist, prev


def _restore(prev, start, goal):
    out = [goal]
    while out[-1] != start:
        nxt = prev.get(out[-1])
        if nxt is None:
            return []
        out.append(nxt)
    out.reverse()
    return out


def _path_km(g, path) -> float:
    """沿路径累加相邻格子中心的地图距离（公里）。"""
    total = 0.0
    for a, b in zip(path, path[1:]):
        total += math.dist(g.center(*g.col_row(a)), g.center(*g.col_row(b)))
    return total


def _zone_name(zones, code):
    for z in zones:
        if z["id"] == code:
            return z["name"]
    return code


def _mode_mix(length_km, rail_km, path, owner):
    """通道的运输方式构成（构造值）。

    基础份额按距离给出（近途公路为主、远途铁路比重更大），
    再按这条通道里**真的走在干线铁路上**的里程占比把份额往铁路挪，
    跨海的通道加上一点水运。
    """
    if length_km < 300:
        mix = {"truck": 0.78, "rail": 0.12, "air": 0.02, "multiple": 0.08}
    elif length_km < 800:
        mix = {"truck": 0.62, "rail": 0.26, "air": 0.02, "multiple": 0.10}
    else:
        mix = {"truck": 0.50, "rail": 0.36, "air": 0.02, "multiple": 0.12}
    rail_share = rail_km / length_km if length_km else 0.0
    mix["rail"] = min(0.85, mix["rail"] + rail_share * 0.5)
    mix["truck"] = max(0.05, mix["truck"] - rail_share * 0.5)
    if any(owner[c] < 0 for c in path):
        mix["water"] = mix.get("water", 0.0) + 0.06
        mix["truck"] = max(0.05, mix["truck"] - 0.06)
    total = sum(mix.values()) or 1.0
    return {k: round(v / total, 4) for k, v in mix.items() if v > 0}


def _commodity(zone_a, zone_b):
    """按两省第二产业占比抽一个商品类别（构造值）。"""
    shares = []
    for z in (zone_a, zone_b):
        if not z or not z.get("gdp_yi"):
            continue
        sec = (z.get("industries") or {}).get("secondary_yi")
        shares.append(float(sec) / float(z["gdp_yi"]) if sec is not None else 0.0)
    if not shares:
        return "09"
    if all(s >= 0.45 for s in shares):
        return "05"
    if max(shares) >= 0.45:
        return "03"
    return "09"


def _indicator(values, code, year):
    """从分省年度数据里取某年某省的值；没有就回退到前几年。"""
    series = values.get(code) or {}
    for y in (str(year), str(year - 1), str(year - 2)):
        value = series.get(y)
        if value is not None:
            return float(value), int(y)
    return None, None


def build() -> None:
    w = world()
    g = grid(w)
    proj = projection(w)
    table = cn_common.county_table()
    counties = table["counties"]
    bounds = table["bounds"]
    gdp_provinces = table.get("gdp_provinces") or {}
    indicators = (table.get("panel") or {}).get("indicators") or {}
    freight_values = (indicators.get("freight_volume") or {}).get("values") or {}
    highway_values = (indicators.get("highway_mileage") or {}).get("values") or {}
    trade_values = (indicators.get("import_export") or {}).get("values") or {}

    infra_path = Path(WEB_DATA) / "infrastructure.json"
    if not infra_path.exists():
        raise FileNotFoundError(
            "web/data/infrastructure.json missing – run: python -m pipeline build infrastructure_cn"
        )
    infra = json.loads(infra_path.read_text(encoding="utf-8"))

    # ---- 交通网络 ---------------------------------------------------------
    road_edges = _graph(infra.get("roads"))
    rail_edges = _graph(infra.get("rail"))

    # 每个省在交通网上最忙的格子：公路与铁路连线最多的那个，
    # 就是这个省真正的货运集散地，通道从这儿起讫。
    net_degree = Counter()
    for edge in road_edges | rail_edges:
        net_degree[edge[0]] += 1
        net_degree[edge[1]] += 1
    hub_cells = {}
    for cell, province in enumerate(w["owner"]):
        if province < 0 or not net_degree.get(cell):
            continue
        code = w["province_codes"][province]
        current = hub_cells.get(code)
        if current is None or net_degree[cell] > net_degree[current]:
            hub_cells[code] = cell

    # ---- 省级区域 ---------------------------------------------------------
    zones = []
    anchors = {}
    nodes = {}
    for code in w["province_codes"]:
        name = w["province_names"][code]
        short = cn_common.short_province(name)
        members = [(r.get("population") or 0, c, r)
                   for c, r in counties.items() if r.get("province") == code]
        members.sort(key=lambda t: (-t[0], t[1]))
        population = sum(p for p, _c, _r in members) or None
        gdp_row = gdp_provinces.get(short) or {}
        gdp_yi = gdp_row.get("gdp2025")
        industry = gdp_row.get("industry") or {}
        freight, freight_year = _indicator(freight_values, code, FREIGHT_YEAR)
        highway_km, highway_year = _indicator(highway_values, code, FREIGHT_YEAR)
        trade_yi, trade_year = _indicator(trade_values, code, TRADE_YEAR)

        anchor_county = None
        anchor_lon = anchor_lat = None
        if members and members[0][2].get("center"):
            anchor_lon, anchor_lat = members[0][2]["center"]
            anchor_county = members[0][1]
        else:
            centre = (bounds["provinces"].get(code) or {}).get("center")
            if centre:
                anchor_lon, anchor_lat = centre[0], centre[1]
        if anchor_lon is not None:
            cell = land_cell_for(g, w, float(anchor_lon), float(anchor_lat))
            if cell >= 0 and w["owner"][cell] >= 0:
                px, py = proj(float(anchor_lon), float(anchor_lat))
                anchors[code] = {
                    "cell": cell,
                    "x": round(px, 2),
                    "y": round(py, 2),
                    "lon": float(anchor_lon),
                    "lat": float(anchor_lat),
                    "city": anchor_county,
                    "county": anchor_county,
                    "county_name": (counties.get(anchor_county) or {}).get("name"),
                }

        # 通道的起讫节点：优先用该省在交通网上最忙的格子，
        # 它的经纬度取所在县市区的中心；没有交通网的省退回人口最多的县市区。
        hub = hub_cells.get(code)
        if hub is not None:
            hub_county_index = w["county"][hub]
            hub_county = (w["county_codes"][hub_county_index]
                          if hub_county_index >= 0 else None)
            hub_centre = (counties.get(hub_county) or {}).get("center") if hub_county else None
            if hub_centre:
                nodes[code] = {
                    "cell": hub,
                    "lon": float(hub_centre[0]),
                    "lat": float(hub_centre[1]),
                    "county": hub_county,
                    "county_name": (counties.get(hub_county) or {}).get("name"),
                }
        if code not in nodes and code in anchors:
            nodes[code] = {
                "cell": anchors[code]["cell"],
                "lon": anchors[code]["lon"],
                "lat": anchors[code]["lat"],
                "county": anchors[code].get("county"),
                "county_name": anchors[code].get("county_name"),
            }

        zones.append({
            "id": code,
            "faf": [code],
            "name": name,
            "short": short,
            "kind": (bounds["provinces"].get(code) or {}).get("kind") or "province",
            "states": [short],
            "cities": [c for _p, c, _r in members],
            "counties": len(members),
            "gdp_yi": gdp_yi,
            "gdp_year": 2025 if gdp_yi else None,
            "gdp": int(round(gdp_yi * 1e8)) if gdp_yi else None,
            "gdp_per_capita": int(round(gdp_yi * 1e8 / population)) if (gdp_yi and population) else None,
            "population": population,
            "population_year": 2020 if population else None,
            "industries": {
                "primary_yi": industry.get("pri"),
                "secondary_yi": industry.get("sec"),
                "tertiary_yi": industry.get("ter"),
            },
            "freight_volume_10k_tons": freight,
            "import_export_yi": trade_yi,
            "import_export_year": trade_year,
            "freight_volume_year": freight_year,
            "highway_mileage_10k_km": highway_km,
            "highway_mileage_year": highway_year,
            "anchor": anchors.get(code),
            "corridors": 0,
            "partners": [],
            "totals_musd": {"within": None, "other_zones": 0.0},
        })

    # 排序用的「规模」：货运量（万吨）；没有货运量的省退回 GDP（亿元），再退回人口（百万人）。
    scale = {}
    for z in zones:
        if z["freight_volume_10k_tons"]:
            scale[z["id"]] = float(z["freight_volume_10k_tons"])
        elif z["gdp_yi"]:
            scale[z["id"]] = float(z["gdp_yi"])
        elif z["population"]:
            scale[z["id"]] = z["population"] / 1e6
        else:
            scale[z["id"]] = 0.0

    # ---- 引力排序 ---------------------------------------------------------
    codes = [z["id"] for z in zones if z["id"] in nodes]
    pairs = []
    for i, a in enumerate(codes):
        for b in codes[i + 1:]:
            km = max(MIN_KM, hex_distance(g, nodes[a]["cell"], nodes[b]["cell"]) * 20.0)
            weight = (scale.get(a, 0.0) * scale.get(b, 0.0)) / (km ** SHARE_DIST)
            pairs.append({"a": a, "b": b, "weight": weight, "straight_km": km})
    pairs.sort(key=lambda p: -p["weight"])

    # ---- 通道 -------------------------------------------------------------
    # 六边形格子上的代价：交通网上的格子更便宜，非中国陆地更贵。
    owner = w["owner"]

    def step_cost(a, b):
        key = (a, b) if a < b else (b, a)
        if key in rail_edges:
            return COST_RAIL
        if key in road_edges:
            return COST_ROAD
        if owner[a] >= 0 and owner[b] >= 0:
            return COST_PLAIN
        return COST_PLAIN * 1.8

    grid_adj = {}
    for cell in range(g.size):
        neighbours = g.neighbours(cell)
        grid_adj[cell] = [(n, step_cost(cell, n)) for n in neighbours]

    cache = {}
    routes = []
    rank = 0
    for p in pairs[:N_ROUTES]:
        a, b = p["a"], p["b"]
        node_a, node_b = nodes[a], nodes[b]
        start = node_a["cell"]
        goal = node_b["cell"]
        xy_a = proj(node_a["lon"], node_a["lat"])
        xy_b = proj(node_b["lon"], node_b["lat"])
        if start not in cache:
            cache[start] = _dijkstra(grid_adj, start)
        dist, prev = cache[start]
        if goal not in dist:
            path = hex_walk(g, start, goal)
            network = "fallback_straight"
            rail_km = road_km = 0.0
            length_km = _path_km(g, path)
            length_km += (math.dist(xy_a, g.center(*g.col_row(path[0])))
                          + math.dist(g.center(*g.col_row(path[-1])), xy_b))
        else:
            path = _restore(prev, start, goal)
            network = "openstreetmap"
            length_km = 0.0
            rail_km = 0.0
            road_km = 0.0
            for u, v in zip(path, path[1:]):
                seg = math.dist(g.center(*g.col_row(u)), g.center(*g.col_row(v)))
                length_km += seg
                key = (u, v) if u < v else (v, u)
                if key in rail_edges:
                    rail_km += seg
                elif key in road_edges:
                    road_km += seg
            length_km += (math.dist(xy_a, g.center(*g.col_row(path[0])))
                          + math.dist(g.center(*g.col_row(path[-1])), xy_b))
        if len(path) < 2:
            continue
        rank += 1
        kind = "rail" if rail_km > road_km else "highway"
        network_km = round(rail_km + road_km, 1)
        mix = _mode_mix(length_km, rail_km, path, owner)
        top_mode = max(mix.items(), key=lambda kv: kv[1])[0]
        straight = _haversine(node_a["lon"], node_a["lat"], node_b["lon"], node_b["lat"])
        mode_name = {"highway": "公路", "rail": "铁路"}[kind]
        routes.append({
            "id": f"cn-{kind}-{rank:03d}",
            "a": a,
            "b": b,
            "name": f"{_zone_name(zones, a)}—{_zone_name(zones, b)}（{mode_name}）",
            "kind": kind,
            "rank": rank,
            "length_km": round(length_km, 1),
            "dist_km": round(straight),
            "straight_km": round(straight, 1),
            "network": network,
            "network_km": network_km,
            "network_share": round(network_km / length_km, 3) if length_km else None,
            "from": {"county": node_a.get("county"), "county_name": node_a.get("county_name"),
                     "lon": node_a["lon"], "lat": node_a["lat"]},
            "to": {"county": node_b.get("county"), "county_name": node_b.get("county_name"),
                   "lon": node_b["lon"], "lat": node_b["lat"]},
            "modes": mix,
            "top_mode": top_mode,
            "weight": round(p["weight"], 4),
            "path": path,
        })

    # 构造运量：把 90 条通道的引力权重合计校准到各省货运量合计的一个写明份额。
    zone_by_id = {z["id"]: z for z in zones}
    national_freight_tons = sum(float(z["freight_volume_10k_tons"] or 0.0)
                                 for z in zones) * 10000.0  # 万吨 → 吨
    target_tons = national_freight_tons * CALIBRATION_SHARE
    raw_total = sum(r["weight"] for r in routes) or 1.0
    for r in routes:
        tons = r["weight"] / raw_total * target_tons
        r["tons_k"] = round(tons / 1000.0, 1)
        r["value_musd"] = round(tons * YUAN_PER_TON / 1e6, 1)
        r["tmiles_m"] = round(tons * r["length_km"] / 1e6, 1)
        r["top_commodity"] = _commodity(zone_by_id.get(r["a"]), zone_by_id.get(r["b"]))

    for r in routes:
        for code in (r["a"], r["b"]):
            zone = zone_by_id.get(code)
            if zone is None:
                continue
            zone["corridors"] += 1
            zone["totals_musd"]["other_zones"] = round(
                zone["totals_musd"]["other_zones"] + r["value_musd"], 1)
            zone["partners"].append([r["b"] if code == r["a"] else r["a"],
                                      r["value_musd"], r["top_mode"]])
    for z in zones:
        z["partners"].sort(key=lambda t: -t[1])
        z["partners"] = z["partners"][:5]

    total_value = sum(r["value_musd"] for r in routes)
    # 进出口总额按亿元公布，文件的金额口径是百万元：1 亿元 = 100 百万元。
    trade_published = [z for z in zones if z["import_export_yi"] is not None]
    trade_total_musd = round(sum(z["import_export_yi"] for z in trade_published) * 100, 1)
    out = {
        "version": 1,
        "vintage": "各省 2025 年地区生产总值（经济大观汇编）、2020 年人口普查、"
                   "2023 年分省货运量、公路里程与进出口总额（分省年度数据）；"
                   "交通网络为 OpenStreetMap（OpenFreeMap 2025-01-22 星球构建）",
        "year": 2025,
        "sources": ["datav_boundaries_cn", "census_county_2020", "county_gdp",
                    "nbs_province_panel", "osm_features_cn"],
        "rule": RULE,
        "path_note": PATH_NOTE,
        "notes": NOTES,
        "units": {
            "length_km": "公里（地图路径长度）",
            "straight_km": "公里（大圆距离）",
            "dist_km": "公里（大圆距离）",
            "network_km": "公里（其中走在公开交通网上的那一段）",
            "network_share": "network_km 占 length_km 的比例",
            "weight": "无量纲的引力模型排序权重，不是货值",
            "tons_k": "千吨（构造值，按各省货运量校准）",
            "value_musd": "百万元人民币（构造值，吨位 × 8 000 元/吨的假设均价）",
            "tmiles_m": "百万吨公里（构造值）",
            "import_export_yi": "亿元（国家统计局分省年度数据，2023 年进出口总额）",
        },
        "modes": MODES,
        "commodities": COMMODITIES,
        "national_musd": {
            "domestic": round(total_value, 1),
        },
        # 真实的进出口合计（国家统计局分省年度数据，2023 年）；来源只公布总额，
        # 没有按省公布进口与出口的拆分，因此不拆成两项。
        "trade_total_musd": trade_total_musd,
        "trade_year": TRADE_YEAR,
        "trade_published_provinces": len(trade_published),
        "trade_unpublished_provinces": [
            z["name"] for z in zones if z["import_export_yi"] is None
        ],
        "zones": zones,
        "routes": routes,
    }
    write_web("trade.json", out)
    save_interim("_trade", out)
    print("    trade: %d zones, %d corridors (%d highway, %d rail), %.0f 百万元 total (constructed)"
          % (len(zones), len(routes),
             sum(1 for r in routes if r["kind"] == "highway"),
             sum(1 for r in routes if r["kind"] == "rail"),
             total_value))
