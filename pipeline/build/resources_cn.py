"""resources.json — 全国地图上的真实点位：电厂与工业用地。

数据来源只有两处，都是公开的：

* WRI 全球电厂数据库（``power_plants_cn`` interim）——装机容量是公开值（MW）；
* OpenStreetMap 的工业用地（``osm_features_cn`` interim 的 ``industrial``）——只有位置，
  没有公开的产能数据。

每一类资源都写明自己的筛选门槛与单位：电厂只画装机容量 ≥ 100 MW 的，工业用地只画
面积 ≥ 5 km² 的。没有公开数值的点位 ``value`` 为 null，绝不推算。四川版依赖手写的
``data/research/*.json``，全国版没有这些文件，因此全部数据都来自上面两个 interim。
"""

from __future__ import annotations

from collections import deque

from ..core.store import load_interim, save_interim, write_web
from . import cn_common
from .cn_geo import grid, projection, world

REQUIRES = ["_world", "power_plants_cn", "osm_features_cn"]
PRODUCES = ["resources.json", "_resources"]

# 电厂只画装机容量达到这个门槛的（MW）。
PLANT_THRESHOLD_MW = 100.0
# 工业用地只画面积达到这个门槛的（km²）。
INDUSTRIAL_THRESHOLD_KM2 = 5.0
# 今年之后投运的电厂算「规划」。
CURRENT_YEAR = 2026

TYPES = [
    {"key": "hydro", "id": "hydro", "label": "水电站", "name": "水电站", "category": "energy",
     "emoji": "💧", "icon": "r-hydro", "color": "#3fa7d6", "unit": "MW",
     "threshold": PLANT_THRESHOLD_MW, "source": "power_plants_cn",
     "description": "WRI 全球电厂数据库里的常规水电与抽水蓄能电站，数值是公开的装机容量（MW）。"},
    {"key": "coal_plant", "id": "coal_plant", "label": "燃煤电厂", "name": "燃煤电厂", "category": "energy",
     "emoji": "🔥", "icon": "r-coal_plant", "color": "#4a4038", "unit": "MW",
     "threshold": PLANT_THRESHOLD_MW, "source": "power_plants_cn",
     "description": "以煤为燃料的火力发电厂，数值是公开的装机容量（MW）。"},
    {"key": "gas_plant", "id": "gas_plant", "label": "燃气电厂", "name": "燃气电厂", "category": "energy",
     "emoji": "🔥", "icon": "r-gas_plant", "color": "#8a5a3b", "unit": "MW",
     "threshold": PLANT_THRESHOLD_MW, "source": "power_plants_cn",
     "description": "以天然气为燃料的燃气电厂，数值是公开的装机容量（MW）。"},
    {"key": "nuclear", "id": "nuclear", "label": "核电站", "name": "核电站", "category": "energy",
     "emoji": "☢️", "icon": "r-nuclear", "color": "#d9c04a", "unit": "MW",
     "threshold": PLANT_THRESHOLD_MW, "source": "power_plants_cn",
     "description": "核电机组的装机容量（MW）。"},
    {"key": "wind", "id": "wind", "label": "风电场", "name": "风电场", "category": "energy",
     "emoji": "🌬️", "icon": "r-wind", "color": "#8fc7d6", "unit": "MW",
     "threshold": PLANT_THRESHOLD_MW, "source": "power_plants_cn",
     "description": "风力发电场的装机容量（MW）。"},
    {"key": "solar", "id": "solar", "label": "光伏电站", "name": "光伏电站", "category": "energy",
     "emoji": "☀️", "icon": "r-solar", "color": "#d8b84a", "unit": "MW",
     "threshold": PLANT_THRESHOLD_MW, "source": "power_plants_cn",
     "description": "光伏电站的装机容量（MW）。"},
    {"key": "biomass", "id": "biomass", "label": "生物质电厂", "name": "生物质电厂", "category": "energy",
     "emoji": "🌾", "icon": "r-biomass", "color": "#7fae6a", "unit": "MW",
     "threshold": PLANT_THRESHOLD_MW, "source": "power_plants_cn",
     "description": "生物质与垃圾焚烧发电厂的装机容量（MW）。"},
    {"key": "geothermal", "id": "geothermal", "label": "地热电站", "name": "地热电站", "category": "energy",
     "emoji": "🌋", "icon": "r-geothermal", "color": "#c98a5a", "unit": "MW",
     "threshold": PLANT_THRESHOLD_MW, "source": "power_plants_cn",
     "description": "地热发电站的装机容量（MW）。"},
    {"key": "industrial", "id": "industrial", "label": "工业用地", "name": "工业用地", "category": "energy",
     "emoji": "🏭", "icon": "r-industrial", "color": "#8a8378", "unit": "km²",
     "threshold": INDUSTRIAL_THRESHOLD_KM2, "source": "osm_features_cn",
     "description": "OpenStreetMap 标注的工业用地，只表示工业区在哪里；没有公开的产能数据，"
                    "因此数值一律留空。"},
]

TYPE_BY_KEY = {t["key"]: t for t in TYPES}

# WRI 数据库的 technology / primary_fuel → 地图上的资源类型。
# 燃油电厂与「其他」类别不属于这八类，未收录（全国只有很少几座）。
FUEL_TYPES = {
    "hydro": "hydro",
    "nuclear": "nuclear",
    "wind": "wind",
    "solar": "solar",
    "pv": "solar",
    "csp": "solar",
    "geothermal": "geothermal",
    "biomass": "biomass",
    "waste": "biomass",
    "coal": "coal_plant",
    "gas": "gas_plant",
}

NOTES = {
    "thresholds": (
        f"电厂只画装机容量 ≥ {PLANT_THRESHOLD_MW:.0f} MW 的；工业用地只画面积 ≥ "
        f"{INDUSTRIAL_THRESHOLD_KM2:.0f} km² 的。上游没有给出面积的工业用地只收录有名称的，"
        "并在明细里标注「面积未知」。"
    ),
    "capacity": "数值是 WRI 全球电厂数据库公开的装机容量（MW），未做任何换算或推算。",
    "status": "状态由 WRI 数据库的投产年份推出：已投产记「在运」，投产年份晚于 "
              f"{CURRENT_YEAR} 年的记「规划」，没有年份的记「口径未注明」。",
    "industrial": "工业用地来自 OpenStreetMap，只有位置没有产能，value 一律为 null。",
    "fuel_types": "电站类型由 WRI 的 technology 与 primary_fuel 归并：水电、燃煤、燃气、核电、"
                  "风电、光伏、生物质（含垃圾焚烧）、地热共八类；燃油电厂未收录。",
}


def _num(row: dict, *keys):
    """The first numeric value among `keys` (None if there is none)."""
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
        print(f"    ! {name}: 还没有生成，先只用能拿到的数据出图")
        return None


def _plant_type(row: dict):
    """The map resource type of a WRI plant, or None if it is not one of the eight."""
    for field in ("technology", "primary_fuel", "fuel", "source_fuel"):
        value = _text(row, field).lower()
        if value in FUEL_TYPES:
            return FUEL_TYPES[value]
    return None


def _plant_status(row: dict) -> str:
    """在运 / 规划 / 口径未注明 —— read off the published commissioning year."""
    status = _text(row, "status").lower()
    if status in ("operating", "construction", "planned", "retired", "unknown"):
        return status
    year = _num(row, "commission_year", "commissioning_year", "year", "start_year", "operational_year")
    if year is None:
        return "unknown"
    if int(year) > CURRENT_YEAR:
        return "planned"
    return "operating"


def _place(g, w, proj, lon: float, lat: float) -> int:
    """The hex a lon/lat belongs to, snapped to the nearest hex that has a county."""
    x, y = proj(lon, lat)
    cell = g.cell_at(x, y)
    if cell < 0:
        return -1
    owner, county = w["owner"], w["county"]
    if owner[cell] >= 0 and county[cell] >= 0:
        return cell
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
    """The province name of a county code (the full name used by world.json)."""
    row = counties.get(code)
    if row and row.get("province_name"):
        return row["province_name"]
    province = w["county_province"].get(code)
    return w["province_names"].get(province)


def build() -> None:
    w = world()
    g = grid(w)
    proj = projection(w)
    table = cn_common.county_table()
    counties = table["counties"]
    plants = _records(_maybe_interim("power_plants_cn"), "plants", "rows", "data", "features")
    osm = load_interim("osm_features_cn") or {}

    items = []
    skipped = {"no_type": 0, "no_capacity": 0, "below_threshold": 0, "off_map": 0, "unnamed": 0}

    # --- power plants (WRI) ---------------------------------------------
    for row in plants:
        type_key = _plant_type(row)
        if type_key is None:
            skipped["no_type"] += 1
            continue
        capacity = _num(row, "capacity_mw", "capacity", "nameplate_capacity_mw", "plant_capacity_mw")
        if capacity is None:
            skipped["no_capacity"] += 1
            continue
        if capacity < PLANT_THRESHOLD_MW:
            skipped["below_threshold"] += 1
            continue
        lon = _num(row, "longitude", "lon", "lng", "long")
        lat = _num(row, "latitude", "lat")
        if lon is None or lat is None:
            skipped["off_map"] += 1
            continue
        name = _text(row, "name", "plant_name", "unit_name", "facility")
        if not name:
            skipped["unnamed"] += 1
            continue
        cell = _place(g, w, proj, lon, lat)
        if cell < 0:
            skipped["off_map"] += 1
            continue
        code = _county_code(w, cell)
        if not code:
            skipped["off_map"] += 1
            continue
        state = _state_of(counties, w, code)
        if not state:
            skipped["off_map"] += 1
            continue
        x, y = proj(lon, lat)
        source = _text(row, "source")
        items.append({
            "id": f"{type_key}-{abs(hash(name)) % 10 ** 8}",
            "type": type_key,
            "name": name,
            "x": round(x, 1),
            "y": round(y, 1),
            "lon": round(lon, 4),
            "lat": round(lat, 4),
            "cell": cell,
            "value": capacity,
            "unit": "MW",
            "state": state,
            "cbsa": code,
            "county": code,
            "status": _plant_status(row),
            "detail": " · ".join(part for part in (
                "装机容量 %g MW" % capacity,
                source,
            ) if part),
        })

    # --- industrial land (OpenStreetMap) --------------------------------
    industrial = _records(osm, "industrial", "industrial_land")
    for row in industrial:
        lon = _num(row, "lon", "longitude")
        lat = _num(row, "lat", "latitude")
        if lon is None or lat is None:
            continue
        area = _num(row, "area_km2", "area")
        name = _text(row, "name")
        if area is not None:
            if area < INDUSTRIAL_THRESHOLD_KM2:
                continue
        elif not name:
            # 没有面积也没有名称的面要素无法判断规模，也画不出名字，不收录。
            continue
        cell = _place(g, w, proj, lon, lat)
        if cell < 0:
            continue
        code = _county_code(w, cell)
        if not code:
            continue
        state = _state_of(counties, w, code)
        if not state:
            continue
        x, y = proj(lon, lat)
        items.append({
            "id": f"industrial-{abs(hash(name or f'{lon:.3f},{lat:.3f}')) % 10 ** 8}",
            "type": "industrial",
            "name": name or "无名工业用地",
            "x": round(x, 1),
            "y": round(y, 1),
            "lon": round(lon, 4),
            "lat": round(lat, 4),
            "cell": cell,
            "value": None,
            "unit": "km²",
            "state": state,
            "cbsa": code,
            "county": code,
            "status": "unknown",
            "detail": "OpenStreetMap 工业用地；没有公开的产能数据，数值留空"
                      + ("" if area is not None else "（面积未知）"),
        })

    # --- summary ---------------------------------------------------------
    national = {}
    for type_def in TYPES:
        values = [i["value"] for i in items if i["type"] == type_def["key"]]
        numbers = [v for v in values if v is not None]
        national[type_def["key"]] = {
            "count": len(values),
            "value": sum(numbers) if numbers else None,
            "unit": type_def["unit"],
            "threshold": type_def["threshold"],
        }
    states_summary: dict = {}
    for item in items:
        bucket = states_summary.setdefault(item["state"], {})
        row = bucket.setdefault(item["type"], {"count": 0, "value": 0, "unit": TYPE_BY_KEY[item["type"]]["unit"]})
        row["count"] += 1
        if item["value"] is not None:
            row["value"] += item["value"]
    for bucket in states_summary.values():
        for row in bucket.values():
            row["value"] = row["value"] or None

    summary = {
        "note": "只统计地图上画出来的点位。每一类资源都有自己的门槛与口径："
                "数值是公开的装机容量（MW），工业用地没有公开产能、留空。",
        "national": national,
        "states": states_summary,
        "unplaced": [],
        "skipped": skipped,
        "precision_note": "点位落在哪个六边形，就归入那个六边形所属的县；"
                          "跨县的大型电厂按落点所在县计。",
    }

    doc = {
        "version": 1,
        "types": TYPES,
        "items": items,
        "summary": summary,
        "notes": NOTES,
        "sources": ["power_plants_cn", "osm_features_cn"],
    }
    write_web("resources.json", doc)
    save_interim("_resources", {**doc, "units": {t["key"]: t["unit"] for t in TYPES}})
    print("    resources: %d items (%d power plants, %d industrial areas) in %d provinces"
          % (len(items), len(items) - national["industrial"]["count"],
             national["industrial"]["count"], len(states_summary)))


def check(web_dir) -> list:
    """Validate resources.json against the map (called by ``python -m pipeline check``)."""
    import json
    from pathlib import Path

    web_dir = Path(web_dir)
    path = web_dir / "resources.json"
    if not path.exists():
        return [("NOTE", "resources.json: missing (optional, skipped)")]
    out = []
    bad = lambda message: out.append(("FAIL", "resources.json: " + message))  # noqa: E731
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        return [("FAIL", "resources.json: invalid JSON (%s)" % exc)]
    types = doc.get("types") or []
    for item in types:
        for key in ("key", "label", "unit", "source", "threshold", "color"):
            if key not in item:
                bad("type %r is missing %r" % (item.get("key"), key))
    world_path = web_dir / "world.json"
    owner = None
    if world_path.exists():
        owner = json.loads(world_path.read_text(encoding="utf-8")).get("owner")
    for item in doc.get("items") or []:
        cell = item.get("cell")
        if not isinstance(cell, int) or (owner is not None and not (0 <= cell < len(owner) and owner[cell] >= 0)):
            bad("%r: cell %r is not on land" % (item.get("name"), cell))
        for key in ("name", "type", "cbsa", "state", "unit", "lon", "lat", "status"):
            if item.get(key) in (None, ""):
                bad("%r: missing %r" % (item.get("name"), key))
    out.append(("PASS", "resources.json: %d items, %d types" % (
        len(doc.get("items") or []), len(types))))
    return out
