"""military.json — 公开资料能在全国地图上定位的军用设施。

来源只有一个：OpenStreetMap 的 ``military`` 用地面要素（``osm_features_cn`` interim 的
``military_sites``）。中国不公布设施级兵力、面积与经费，所以这里没有人数、没有预算，
也没有「中国最大的军事基地」这类排名。

级别的判定规则（与四川版不同，因为全国版的数据源不同）：

    按 OSM 多边形的面积分级：面积 ≥ 20 km² 记 major（大型），≥ 5 km² 记 base（基地），
    其余记 site（场站）。面积未知的按最低的 site 处理，并在明细里注明。

面积优先取上游给出的 ``area_km2``；上游没有给但给了多边形坐标时，用等距圆柱近似算
一遍多边形面积。只有位置、没有面积的面要素一律记为 site。

地图上的圆点表示设施的位置，不是设施边界；OSM 上没有的设施就不画，绝不补写名字。
"""

from __future__ import annotations

import json
import math
from collections import deque
from pathlib import Path

from ..core.store import load_interim, write_web
from . import cn_common
from .cn_geo import grid, projection, world

REQUIRES = ["_world", "osm_features_cn"]
PRODUCES = ["military.json"]

# 面积门槛（km²）。
MAJOR_KM2 = 20.0
BASE_KM2 = 5.0

COMPONENTS = [
    {"id": "army", "name": "陆军", "codes": ["army_base", "barracks", "army"]},
    {"id": "air_force", "name": "空军", "codes": ["airfield", "airbase", "aerodrome", "air_force"]},
    {"id": "navy", "name": "海军", "codes": ["naval_base", "naval_facility", "navy"]},
    {"id": "marines", "name": "海军陆战队", "codes": ["marines"]},
    {"id": "other", "name": "其他", "codes": []},
]

# OSM 的 military=* 取值 → 军种。
KIND_COMPONENT = {
    "airfield": "air_force",
    "airbase": "air_force",
    "aerodrome": "air_force",
    "air_force": "air_force",
    "naval_base": "navy",
    "naval_facility": "navy",
    "navy": "navy",
    "army_base": "army",
    "barracks": "army",
    "army": "army",
}

RULES = {
    "tier": f"级别只按 OSM 多边形的面积分级，不按人数：面积 ≥ {MAJOR_KM2:.0f} km² 记「大型」，"
            f"≥ {BASE_KM2:.0f} km² 记「基地」，其余记「场站」。面积未知的按「场站」处理。",
    "installations": "只收录 OpenStreetMap 标注为军事用地的要素，且位置落在中国的陆地图子上；"
                     "OSM 上没有的设施不画，也不补写任何名字。",
    "area": "面积取自上游的 area_km2；上游没给但给了多边形坐标时按等距圆柱近似计算；"
            "两者都没有时面积留空。",
    "names": "名称使用 OSM 上的原始标注（name:zh / name / name:nonlatin）；没有名称的要素"
             "统一写作「无名军用用地」，不臆造具体名称。",
    "personnel": "中国不发布设施级兵力、面积与经费，本文件一律留空，不做任何推算。",
}

NOTES = {
    "tier": RULES["tier"],
    "sources": "OpenStreetMap 的军事用地面要素（military=*），经 OpenFreeMap 矢量瓦片取得。",
    "caveats": "中国不公布单个军事设施的人数、面积与经费，本文件也不推算：这些字段一律留空。"
               "地图上的圆点表示设施位置，不代表边界范围。",
}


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


def _rings(row: dict):
    """The polygon rings of a feature, whichever field the source used."""
    for key in ("rings", "pts", "polygon", "geometry", "outer"):
        value = row.get(key)
        if isinstance(value, list) and value:
            points = []
            for item in value:
                if (isinstance(item, (list, tuple)) and len(item) >= 2
                        and isinstance(item[0], (int, float)) and isinstance(item[1], (int, float))):
                    points.append((float(item[0]), float(item[1])))
                elif isinstance(item, (list, tuple)) and len(item) and isinstance(item[0], (list, tuple)):
                    points.extend((float(p[0]), float(p[1])) for p in item
                                  if len(p) >= 2 and isinstance(p[0], (int, float)))
            if len(points) >= 3:
                return [points]
    return []


def _area_km2(row: dict) -> float | None:
    """The published area, or the area of the polygon if the source gave coordinates."""
    area = _num(row, "area_km2", "area")
    if area is not None:
        return area
    rings = _rings(row)
    if not rings:
        return None
    ring = rings[0]
    lat0 = sum(p[1] for p in ring) / len(ring)
    kx = 111.32 * math.cos(math.radians(lat0))
    ky = 110.57
    total = 0.0
    for i, (x1, y1) in enumerate(ring):
        x2, y2 = ring[(i + 1) % len(ring)]
        total += (x1 * kx) * (y2 * ky) - (x2 * kx) * (y1 * ky)
    return abs(total) / 2.0


def _tier(area):
    if area is None:
        return "site"
    if area >= MAJOR_KM2:
        return "major"
    if area >= BASE_KM2:
        return "base"
    return "site"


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
    osm = load_interim("osm_features_cn") or {}
    sites = _records(osm, "military_sites", "military")

    installations = []
    seen_ids = set()
    for row in sites:
        lon = _num(row, "lon", "longitude", "lng")
        lat = _num(row, "lat", "latitude")
        if lon is None or lat is None:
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
        kind = _text(row, "kind", "military", "class", "type") or "military"
        area = _area_km2(row)
        tier = _tier(area)
        name = _text(row, "name", "name:zh", "name_en")
        component = KIND_COMPONENT.get(kind.lower(), "other")
        x, y = proj(lon, lat)
        ident = f"{kind}-{abs(hash((name or '', round(lon, 4), round(lat, 4)))) % 10 ** 8}"
        if ident in seen_ids:
            continue
        seen_ids.add(ident)
        installations.append({
            "id": ident,
            "name": name or "无名军用用地",
            "name_en": _text(row, "name_en", "name:en"),
            "named": bool(name),
            "component": component,
            "joint": False,
            "status": "act",
            "tier": tier,
            "curated": False,
            "area_km2": round(area, 2) if area is not None else None,
            "kind": kind,
            "lon": round(lon, 4),
            "lat": round(lat, 4),
            "x": round(x, 1),
            "y": round(y, 1),
            "cell": cell,
            "county": code,
            "cbsa": code,
            "state": state,
            "state_filed": state,
            "note": ("OSM 军用用地；" + (f"面积约 {area:.1f} km²" if area is not None else "面积未知")
                     + f"，按面积分为 {tier}"),
        })

    order = {"major": 0, "base": 1, "site": 2}
    installations.sort(key=lambda i: (order[i["tier"]], i["state"], i["name"]))

    cities_out = {}
    for item in installations:
        cid = item["cbsa"]
        if not cid:
            continue
        row = cities_out.setdefault(cid, {
            "tier": "garrison", "armed_forces": None, "share": None, "naval": False,
            "installations": [], "installation_count": 0,
        })
        row["installations"].append(item["id"])
        row["installation_count"] += 1
        if item["tier"] == "major":
            row["tier"] = "fortress"

    states = {}
    for item in installations:
        bucket = states.setdefault(item["state"], {
            "personnel": None, "spending": None, "installations": 0, "airfields": [],
        })
        bucket["installations"] += 1
        bucket["airfields"].append(item["name"])

    doc = {
        "version": 1,
        "vintage": {
            "installations": "OpenStreetMap 军事用地面要素（OpenFreeMap 矢量瓦片）",
            "personnel": "未公布（中国不发布设施级兵力）",
            "spending": "未公布",
            "acs": "无对应的居民调查",
        },
        "sources": ["osm_features_cn"],
        "rule": RULES["installations"],
        "rules": RULES,
        "notes": NOTES,
        "flagships": [],
        "caveats": NOTES["caveats"],
        "components": COMPONENTS,
        "installations": installations,
        "ranges": [],
        "states": states,
        "national": {
            "personnel": None,
            "personnel_scope": "中国不公布设施级现役人数",
            "spending": None,
            "veterans": None,
            "armed_forces_resident": None,
            "acs_scope": "无对应的居民调查",
        },
        "cities": cities_out,
        "summary": {
            "note": RULES["tier"] + " " + RULES["installations"],
            "installations": len(installations),
            "major": sum(1 for i in installations if i["tier"] == "major"),
            "base": sum(1 for i in installations if i["tier"] == "base"),
            "site": sum(1 for i in installations if i["tier"] == "site"),
            "provinces": len(states),
            "counties": len(cities_out),
            "named": sum(1 for i in installations if i["named"]),
        },
    }
    write_web("military.json", doc)
    print("    military: %d installations (%d major, %d base, %d site) in %d provinces"
          % (len(installations), doc["summary"]["major"], doc["summary"]["base"],
             doc["summary"]["site"], len(states)))


def check(web_dir) -> list:
    """Validate military.json against the map (called by ``python -m pipeline check``)."""
    web_dir = Path(web_dir)
    path = web_dir / "military.json"
    if not path.exists():
        return [("NOTE", "military.json: missing (optional, skipped)")]
    out = []
    bad = lambda message: out.append(("FAIL", "military.json: " + message))  # noqa: E731
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        return [("FAIL", "military.json: invalid JSON (%s)" % exc)]
    for key in ("version", "vintage", "sources", "rule", "rules", "notes", "components",
                "installations", "ranges", "states", "national", "cities"):
        if key not in doc:
            bad("missing key %r" % key)
    if out:
        return out
    world_path = web_dir / "world.json"
    owner, states = None, set()
    if world_path.exists():
        world_doc = json.loads(world_path.read_text(encoding="utf-8"))
        owner = world_doc.get("owner")
        for state in world_doc.get("states") or []:
            states.update(v for v in (state.get("name"), state.get("abbr")) if v)
    ids = set()
    for item in doc["installations"]:
        if item.get("id") in ids:
            bad("duplicate installation id %r" % item.get("id"))
        ids.add(item.get("id"))
        if item.get("tier") not in ("major", "base", "site"):
            bad("%s: bad tier %r" % (item.get("id"), item.get("tier")))
        cell = item.get("cell")
        if owner is not None and not (isinstance(cell, int) and 0 <= cell < len(owner) and owner[cell] >= 0):
            bad("%s: cell is not Chinese land" % item.get("id"))
        if states and item.get("state") not in states:
            bad("%s: state %r is not a province" % (item.get("id"), item.get("state")))
    out.append(("PASS", "military.json: %d installations, %d provinces" % (
        len(doc["installations"]), len(doc["states"]))))
    return out
