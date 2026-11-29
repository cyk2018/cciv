"""wonders.json — 全国地图上的地标：世界遗产、山峰与大河湖泊、高等学校与港口机场。

四川版的 wonders 用的是手写的 data/research/wonders.json，全国版没有这份文件，
所以这里的每一条都来自可引用的公开数据源，并且各自有明确的挑选规则：

* monument：世界遗产，来自 unesco_whc（Wikidata 的 UNESCO 编号 P757 查询快照）。
* natural：山峰与大河源头，来自 OpenStreetMap 矢量瓦片（osm_features_cn）。
  山峰按海拔筛（≥ 5 000 米，或名称含「峰」且 ≥ 3 000 米），只取落在我国陆地上的；
  大河取河长最长的若干条，落在该河的上游端（源头）。
* university：高等学校园区，来自 OpenStreetMap 的 landuse class=university/college。
  OpenMapTiles 的用地多边形**不带名字**（这个数据源只读到 name:zh，而该图层没有这个标签），
  所以按所在县市区归并成「某某（大学校园区）」的园区，而不是编造校名。
* landmark：港口与机场，来自 ports_cn / airports_cn 两个数据源；
  这两个源还没有的时候，退回 OpenStreetMap 的 parks 与 airports。

每条地标都落在中国的陆地区块上（owner[cell] >= 0），并带所在省份与县市区。
没有数据的字段一律是 null，不编造。
"""

from __future__ import annotations

import math

from ..core.store import load_interim, save_interim, write_web
from . import cn_common
from .cn_geo import grid, land_cell_for, projection, world

REQUIRES = [
    "_world",
    "unesco_whc",
    "osm_features_cn",
    "datav_boundaries_cn",
    "census_county_2020",
    "county_gdp",
    "nbs_province_panel",
]
PRODUCES = ["wonders.json"]

KINDS = ["natural", "monument", "university", "landmark"]

# 每类地标的取用上限（超出的按规则排序后截断，规则写在 rules 里）。
PEAK_LIMIT = 60
RIVER_LIMIT = 30
UNIVERSITY_LIMIT = 300
PARK_LIMIT = 120

RULES = [
    {
        "id": "unesco_whc",
        "kind": "monument",
        "text": "Wikidata 中带 UNESCO 世界遗产编号（P757）、且被列为世界遗产的条目（国家为中华人民共和国）。"
                "一个 UNESCO 编号算一处遗产地；编号不同的条目（例如 1004、1004bis、1004ter）全部保留。",
    },
    {
        "id": "osm_peak",
        "kind": "natural",
        "text": "OpenStreetMap 的 mountain_peak：海拔 ≥ 5 000 米，或名称含「峰」且海拔 ≥ 3 000 米；"
                "没有海拔标注的按名称含「峰」或「山」保留。只取落在我国陆地区块上的，"
                "同名同位置只算一个，按海拔从高到低取前 60 个。",
    },
    {
        "id": "osm_river",
        "kind": "natural",
        "text": "OpenStreetMap 的 waterway 命名河流，按折线长度从大到小取前 30 条；"
                "落点取折线的第一个点（河的上游端，即源头），长度按经纬度折线累加。"
                "OpenMapTiles 的 water 多边形不带名字（湖名在另一个图层里），所以这里用河流代替湖泊。",
    },
    {
        "id": "osm_campus",
        "kind": "university",
        "text": "OpenStreetMap 的 landuse class=university/college。该图层没有名字标签，"
                "所以按所在县市区归并成一个园区（名字写成「某某（大学校园区）」），"
                "数值是该县市区内这些用地的总面积（平方公里）与用地个数，不对应某一所学校。",
    },
    {
        "id": "ports_airports",
        "kind": "landmark",
        "text": "港口来自 ports_cn、机场来自 airports_cn（真实位置与公开的吞吐量数据）；"
                "这两个数据源不可用时，退回 OpenStreetMap 的 parks 与 airports，"
                "公园按所在县 2020 年人口排序取前 120 个。",
    },
]

NOTES = (
    "全国版的奇迹地图没有一份手写的名录：每一条地标都来自公开数据源，并按上面 rules 里写明的规则挑选。"
    "山峰海拔来自 OpenStreetMap 的 ele 标签，大河长度由折线累加，"
    "高校园区按所在县市区归并（OpenMapTiles 的用地多边形不带名字，不对应某一所学校），"
    "世界遗产的坐标与编号来自 Wikidata。缺少数据的字段是 null，不是 0。"
)


def _as_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _haversine(lon0, lat0, lon1, lat1) -> float:
    """大圆距离（公里）。"""
    p0, p1 = math.radians(lat0), math.radians(lat1)
    dp = p1 - p0
    dl = math.radians(lon1 - lon0)
    a = math.sin(dp / 2) ** 2 + math.cos(p0) * math.cos(p1) * math.sin(dl / 2) ** 2
    return 2 * 6371.0088 * math.asin(min(1.0, math.sqrt(a)))


def _place(w, g, proj, lon, lat):
    """经纬度 → 地图坐标 + 陆地区块 + 省份；落不到中国陆地就返回 None。"""
    if lon is None or lat is None:
        return None
    cell = land_cell_for(g, w, lon, lat)
    if cell < 0 or w["owner"][cell] < 0:
        return None
    x, y = proj(lon, lat)
    province = w["owner"][cell]
    province_code = w["province_codes"][province]
    county_index = w["county"][cell]
    county_code = w["county_codes"][county_index] if county_index >= 0 else None
    province_name = w["province_names"][province_code]
    return {
        "cell": cell,
        "x": round(x, 2),
        "y": round(y, 2),
        "province": province_code,
        "province_name": province_name,
        "state": cn_common.short_province(province_name),
        "county": county_code,
        "county_name": w["county_names"].get(county_code) if county_code else None,
    }


def _load_optional(name):
    """数据源还不存在时返回 None，不让整个 builder 挂掉。"""
    try:
        return load_interim(name)
    except FileNotFoundError:
        return None


def _points(interim, keys):
    """从一个 interim 里取出点表：{"ports": [...]}、{"items": [...]} 或直接是列表都认。

    没有坐标的记录也留着（港口表就是这样），由调用方另行落位。
    """
    rows = interim
    if isinstance(interim, dict):
        rows = None
        for key in keys:
            value = interim.get(key)
            if isinstance(value, list):
                rows = value
                break
        if rows is None:
            rows = []
    if not isinstance(rows, list):
        return []
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        lon = _as_float(row.get("lon"))
        lat = _as_float(row.get("lat"))
        if lon is None or lat is None:
            center = row.get("center")
            if isinstance(center, (list, tuple)) and len(center) >= 2:
                lon = _as_float(center[0])
                lat = _as_float(center[1])
        out.append({
            "name": row.get("name") or row.get("title") or "",
            "lon": lon,
            "lat": lat,
            "row": row,
        })
    return out


def _name_centre(counties, bounds, name, province_name):
    """按名字落位：港口名通常就是它所在的城市名。

    交通运输部的港口表只给港口名与所在省，没有坐标，所以按「同省、同名县级行政区」
    匹配，取该县区的中心；匹配不上就返回 None（这条港口不落图）。
    """
    stem = cn_common.norm_county(name or "")
    if not stem:
        return None, None
    for code, row in counties.items():
        if province_name and row.get("province_name") != province_name:
            continue
        if cn_common.norm_county(row.get("name") or "") == stem:
            centre = row.get("center")
            if centre:
                return float(centre[0]), float(centre[1])
    return None, None


def build() -> None:
    w = world()
    g = grid(w)
    proj = projection(w)
    osm = load_interim("osm_features_cn")
    whc = load_interim("unesco_whc")

    # 县级人口，用来给「按人口排序取前 N」的几类地标定序；县级中心用来给港口落位。
    county_pop = {}
    counties = {}
    bounds = {}
    try:
        table = cn_common.county_table()
        counties = table.get("counties") or {}
        bounds = table.get("bounds") or {}
        for code, row in counties.items():
            county_pop[code] = row.get("population") or 0
    except FileNotFoundError:
        pass

    wonders = []
    counters = {kind: 0 for kind in KINDS}
    seen = set()

    def add(kind, rule, name, lon, lat, extra=None, spot=None, dedup_key=None):
        """落位一条地标；落不到中国陆地就丢掉。"""
        if not name:
            return None
        lon = _as_float(lon)
        lat = _as_float(lat)
        if lon is None or lat is None:
            return None
        if spot is None:
            spot = _place(w, g, proj, lon, lat)
        if spot is None:
            return None
        # 默认按「类型 + 名称 + 坐标」去重；世界遗产按 UNESCO 编号去重，
        # 这样 1004bis / 1004ter 这类同名的分遗产地不会被合并掉。
        key = dedup_key or (kind, name, round(lon, 3), round(lat, 3))
        if key in seen:
            return None
        seen.add(key)
        counters[kind] += 1
        item = {
            "id": f"cn-{kind}-{counters[kind]:03d}",
            "name": name,
            "kind": kind,
            "rule": rule,
            "rank": counters[kind],
            "lon": lon,
            "lat": lat,
            **spot,
        }
        if extra:
            item.update(extra)
        wonders.append(item)
        return item

    # ---- monument：世界遗产 ------------------------------------------------
    for site in (whc.get("sites") or []):
        add(
            "monument",
            "unesco_whc",
            site.get("name"),
            site.get("lon"),
            site.get("lat"),
            {
                "name_en": site.get("name_en"),
                "whid": site.get("whid"),
                "metrics": {"whid": site.get("whid"), "since": site.get("since")},
            },
            dedup_key=("monument", site.get("whid")),
        )

    # ---- natural：山峰与大河源头 ------------------------------------------
    peaks = []
    seen_peaks = set()
    for p in osm.get("peaks") or []:
        name = (p.get("name") or "").strip()
        ele = _as_float(p.get("ele"))
        if not name:
            continue
        if ele is None:
            keep = ("峰" in name) or ("山" in name)
        elif ele >= 5000:
            keep = True
        else:
            keep = "峰" in name and ele >= 3000
        if not keep:
            continue
        key = (name, round(float(p["lon"]), 2), round(float(p["lat"]), 2))
        if key in seen_peaks:
            continue
        seen_peaks.add(key)
        peaks.append((ele if ele is not None else -1.0, name, p))
    peaks.sort(key=lambda t: (-t[0], t[1]))
    kept = 0
    for ele, name, p in peaks:
        if kept >= PEAK_LIMIT:
            break
        if add("natural", "osm_peak", name, p.get("lon"), p.get("lat"),
               {"metrics": {"elevation_m": int(ele) if ele >= 0 else None}}):
            kept += 1

    # 大河：按折线长度排序，落在折线的第一个点（上游端，即源头）。
    rivers = []
    for r in osm.get("rivers") or []:
        name = (r.get("name") or "").strip()
        pts = r.get("pts") or []
        if not name or len(pts) < 2:
            continue
        length = 0.0
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            length += _haversine(x0, y0, x1, y1)
        rivers.append((length, name, pts))
    rivers.sort(key=lambda t: (-t[0], t[1]))
    kept = 0
    for length, name, pts in rivers:
        if kept >= RIVER_LIMIT:
            break
        if add("natural", "osm_river", name, pts[0][0], pts[0][1],
               {"metrics": {"length_km": round(length, 1)}}):
            kept += 1

    # ---- university：高等学校园区 ----------------------------------------
    # OpenMapTiles 的用地多边形没有名字标签，所以按县市区归并成园区。
    campus_rows = []
    clusters = {}
    for c in osm.get("campuses") or []:
        spot = _place(w, g, proj, c.get("lon"), c.get("lat"))
        if spot is None:
            continue
        county = spot["county"]
        if not county:
            continue
        rec = clusters.setdefault(county, {"spot": spot, "area": 0.0, "count": 0,
                                           "lon": c.get("lon"), "lat": c.get("lat")})
        rec["area"] += _as_float(c.get("area_km2")) or 0.0
        rec["count"] += 1
        # 用地里面积最大的那个作为园区的落点。
        if (_as_float(c.get("area_km2")) or 0.0) > (rec.get("max_area") or 0.0):
            rec["max_area"] = _as_float(c.get("area_km2")) or 0.0
            rec["spot"] = spot
            rec["lon"] = c.get("lon")
            rec["lat"] = c.get("lat")
    campus_rows = []
    for county, rec in clusters.items():
        name = (rec["spot"].get("county_name") or "") + "（大学校园区）"
        campus_rows.append((county_pop.get(county, 0), name, rec))
    campus_rows.sort(key=lambda t: (-t[0], t[1]))
    for _pop, name, rec in campus_rows[:UNIVERSITY_LIMIT]:
        add("university", "osm_campus", name, rec["lon"], rec["lat"],
            {"metrics": {"area_km2": round(rec["area"], 1), "campuses": rec["count"]}},
            spot=rec["spot"])

    # ---- landmark：港口与机场 --------------------------------------------
    ports_interim = _load_optional("ports_cn")
    airports_interim = _load_optional("airports_cn")

    for point in _points(ports_interim, ("ports", "items", "list", "data")):
        lon, lat = point["lon"], point["lat"]
        if lon is None or lat is None:
            # 港口表没有坐标：按港口名匹配同省的县级行政区，取县市中心。
            lon, lat = _name_centre(counties, bounds, point["name"],
                                     point["row"].get("province"))
        add("landmark", "ports_airports", point["name"], lon, lat,
            {"metrics": {"source": "ports_cn"}})

    if airports_interim is not None:
        for point in _points(airports_interim, ("airports", "items", "list", "data")):
            add("landmark", "ports_airports", point["name"], point["lon"], point["lat"],
                {"metrics": {"source": "airports_cn"}})
    else:
        for point in osm.get("airports") or []:
            add("landmark", "ports_airports", (point.get("name") or "").strip(),
                point.get("lon"), point.get("lat"),
                {"metrics": {"source": "osm_features_cn"}})

    if ports_interim is None and airports_interim is None:
        # 两个专门的数据源都还没有，退回 OpenStreetMap 的公园。
        park_rows = []
        for pk in osm.get("parks") or []:
            name = (pk.get("name") or "").strip()
            if not name:
                continue
            spot = _place(w, g, proj, pk.get("lon"), pk.get("lat"))
            if spot is None:
                continue
            park_rows.append((county_pop.get(spot["county"], 0), name, pk, spot))
        park_rows.sort(key=lambda t: (-t[0], t[1]))
        used = set()
        for _pop, name, pk, spot in park_rows:
            if name in used or counters["landmark"] >= PARK_LIMIT:
                continue
            used.add(name)
            add("landmark", "ports_airports", name, pk.get("lon"), pk.get("lat"),
                {"metrics": {"source": "osm_features_cn"}}, spot=spot)

    counts = {kind: counters[kind] for kind in KINDS}
    out = {
        "version": 1,
        "vintage": {
            "monument": "Wikidata 世界遗产名录（UNESCO 编号 P757）查询快照",
            "natural": "OpenStreetMap（OpenFreeMap 2025-01-22 星球构建）的 mountain_peak 与命名河流",
            "university": "OpenStreetMap landuse class=university/college（按县市区归并的园区）",
            "landmark": "交通运输部 / 中国民航局数据源；缺失时用 OpenStreetMap 的 parks 与 airports",
        },
        "sources": [s for s in ("unesco_whc", "osm_features_cn", "ports_cn", "airports_cn")
                    if s in ("unesco_whc", "osm_features_cn")
                    or (s == "ports_cn" and ports_interim is not None)
                    or (s == "airports_cn" and airports_interim is not None)],
        "rules": RULES,
        "notes": NOTES,
        "counts": counts,
        "wonders": wonders,
    }
    write_web("wonders.json", out)
    save_interim("_wonders", out)
    print("    wonders: %s" % ", ".join("%s %d" % (k, counts[k]) for k in KINDS))
