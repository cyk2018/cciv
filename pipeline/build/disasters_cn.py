"""disasters.json — 全国的地震目录，以及为什么没有其它灾害。

四川版读的是手写的 data/research/disasters_sichuan.json，全国版没有这份文件，
改为直接读 USGS ComCat 地震目录的 interim（usgs_quakes_cn）。

USGS 的目录只给震级、深度、时间和震中的经纬度与英文地名，**没有**死亡、失踪、
受伤、受灾人数和直接经济损失，所以这些字段一律是 null——一个也不编。
省份与县市由震中落到的六边形反查（_world 的 owner / county 数组），
所以「place」是地图上真实的省 + 县市，不是 USGS 那句英文地名的翻译。

events / province_losses / city_losses 三个键保留下来，是为了前端能读同一个
文件结构；全国没有与 FEMA / EM-DAT 对应的官方灾害计数口径（中国的灾害统计
分散在应急管理部、水利部、气象部门的年报里，没有可按县逐条查询的统一登记册），
所以 events 是空数组，两张损失表是空对象。

另外还给了 fema / noaa 两段：那是四川版的前端表格口径，这里用**同一批** USGS
地震重排（县市区一行一行数被记录的事件数、按年汇总事件数），不补任何伤亡或
损失数字，好让前端的灾害面板能直接读这份文件。
"""

from __future__ import annotations

import json
from pathlib import Path

from ..core.paths import RAW
from ..core.store import load_interim, save_interim, write_web
from . import cn_common
from .cn_geo import grid, land_cell_for, projection, world

REQUIRES = ["_world", "usgs_quakes_cn"]
PRODUCES = ["disasters.json"]

# 只收录有破坏性的地震：5.5 级以上，且震中落在我国的陆地区块上。
# 5.0 级以上落在我国内陆的还有 4 500 多条，全放进 web/data 太大；
# 5.5 级以上是 1 800 多条，与上限一致，不会截断。
MIN_MAGNITUDE = 5.5
MAX_EVENTS = 2000
# 「最近」一段（前端的事件表用），以目录里最新的一条为准。
RECENT_DAYS = 365

EVENT_TYPES = [{"id": "earthquake", "name": "地震"}]

NOTES = (
    "本文件只包含 USGS ComCat 目录里震级 ≥ {mag}、且震中落在我国陆地区块上的地震，共 {count} 条"
    "（上限 {limit} 条，超出时按震级从大到小截断）。"
    "USGS 的目录不含死亡、失踪、受伤、受灾人数与直接经济损失，"
    "这些字段一律是 null，不是 0。"
    "省与县市由震中落到的六边形反查得到（与地图同源），不是 USGS 英文地名的翻译。"
    "events 为空：全国没有与 FEMA / EM-DAT 对应的、可以按县逐条查询的官方灾害登记册，"
    "中国的灾害统计分散在应急管理部、水利部与气象部门的年报口径里，无法与地震目录对齐；"
    "province_losses 与 city_losses 同理为空——没有可引用的分省、分市灾害损失表。"
)


def _get(row: dict, *names):
    """interim 的键名在不同数据源版本里可能不同，逐个试。"""
    for name in names:
        if name in row and row[name] is not None:
            return row[name]
    return None


def _split_time(text):
    """'2023-08-13T05:12:00.000Z' → ('2023-08-13', '05:12:00')。"""
    if not text:
        return None, None
    stamp = str(text).replace("Z", "")
    if "T" in stamp:
        date, _, rest = stamp.partition("T")
        return date, rest[:8] or None
    return stamp[:10] or None, None


def _manifest_urls(source_id):
    """数据源 manifest 里记的原始下载地址，用作出处。"""
    path = Path(RAW) / source_id / "manifest.json"
    if not path.exists():
        return []
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return []
    urls = []
    for entry in (manifest or {}).values():
        url = entry.get("url") if isinstance(entry, dict) else None
        if url and url not in urls:
            urls.append(url)
    return urls


def _load_quakes():
    """读地震目录的 interim：优先 usgs_quakes_cn，没有就退回 usgs_quakes。"""
    for name in ("usgs_quakes_cn", "usgs_quakes"):
        try:
            data = load_interim(name)
        except FileNotFoundError:
            continue
        rows = data.get("quakes") if isinstance(data, dict) else data
        if rows is None and isinstance(data, dict):
            for key in ("earthquakes", "events", "items"):
                if isinstance(data.get(key), list):
                    rows = data[key]
                    break
        return name, list(rows or [])
    raise FileNotFoundError(
        "interim 'usgs_quakes_cn' missing – run: python -m pipeline process usgs_quakes_cn"
    )


def build() -> None:
    w = world()
    g = grid(w)
    proj = projection(w)
    source_id, quakes = _load_quakes()

    province_of_cell = {}
    for cell, owner in enumerate(w["owner"]):
        if owner >= 0:
            province_of_cell[cell] = w["province_codes"][owner]
    province_names = w["province_names"]
    county_names = w["county_names"]
    county_province = w["county_province"]
    county_prefecture = w["county_prefecture"]
    prefecture_names = w["prefecture_names"]

    earthquakes = []
    for q in quakes:
        if not isinstance(q, dict):
            continue
        mag = _get(q, "magnitude", "mag", "magnitude_value")
        try:
            mag = float(mag)
        except (TypeError, ValueError):
            continue
        if mag < MIN_MAGNITUDE:
            continue
        lat = _get(q, "lat", "latitude")
        lon = _get(q, "lon", "longitude")
        try:
            lat = float(lat)
            lon = float(lon)
        except (TypeError, ValueError):
            continue
        depth = _get(q, "depth_km", "depth")
        try:
            depth = float(depth)
        except (TypeError, ValueError):
            depth = None
        stamp = _get(q, "time", "date", "datetime")
        date, clock = _split_time(stamp)

        cell = land_cell_for(g, w, lon, lat)
        if cell < 0 or w["owner"][cell] < 0:
            # 目录的检索框覆盖整个东亚与东南亚，只留下震中落在我国陆地（含邻海）上的。
            continue
        province = province_of_cell.get(cell)
        county_index = w["county"][cell] if cell >= 0 else -1
        county_code = w["county_codes"][county_index] if county_index >= 0 else None
        prefecture_code = county_prefecture.get(county_code) if county_code else None

        province_name = province_names.get(province) if province else None
        province_short = cn_common.short_province(province_name) if province_name else None
        prefecture_name = prefecture_names.get(prefecture_code) if prefecture_code else None
        prefecture_short = cn_common.short_city(prefecture_name) if prefecture_name else None

        place = None
        if province_name:
            place = province_name + (county_names.get(county_code) or "") if county_code else province_name

        # 标题：2023年甘肃张掖 6.1 级地震
        head = [f"{date[:4]}年"] if date else []
        if province_short and prefecture_short and prefecture_short != province_short:
            head.append(province_short + prefecture_short)
        elif province_short:
            head.append(province_short)
        title = "".join(head) + f" {mag:g} 级地震"

        x = y = None
        if cell >= 0:
            px, py = proj(lon, lat)
            x, y = round(px, 2), round(py, 2)

        earthquakes.append({
            "id": f"eq-{_get(q, 'id', 'event_id') or (date or '') + '-' + f'{mag:g}'}",
            "type": "earthquake",
            "incident_type": "Earthquake",
            "name": title,
            "date": date,
            "time": clock,
            "magnitude": mag,
            "magnitude_type": _get(q, "magnitude_type", "magType", "mag_type", "type"),
            "lat": lat,
            "lon": lon,
            "depth_km": depth,
            "place": place,
            "place_en": _get(q, "place"),
            "state": province_short,
            "province": province,
            "province_name": province_name,
            "county": county_code,
            "county_name": county_names.get(county_code) if county_code else None,
            "cell": cell if cell >= 0 else None,
            "x": x,
            "y": y,
            # USGS 目录里没有这些，一律 null。
            "deaths": None,
            "missing": None,
            "injured": None,
            "affected": None,
            "direct_loss_yuan": None,
        })

    earthquakes.sort(key=lambda e: (e.get("date") or "", e.get("magnitude") or 0))
    truncated = len(earthquakes) > MAX_EVENTS
    if truncated:
        earthquakes.sort(key=lambda e: (-(e["magnitude"] or 0), e.get("date") or ""))
        earthquakes = earthquakes[:MAX_EVENTS]
        earthquakes.sort(key=lambda e: (e.get("date") or "", e.get("magnitude") or 0))

    sources = ["usgs://earthquake.usgs.gov/fdsnws/event/1/query"]
    sources += _manifest_urls(source_id)

    # ---- 前端兼容段：fema / noaa -------------------------------------------
    # 四川版的这两个键是前端的表格口径。这里用**同一批** USGS 地震目录重排：
    # 县市区一行一行数「被记录的事件数」，按震中落到的县市区计数。
    # 不是另一批灾害，也不补任何伤亡或损失数字。
    per_county = {code: {"total": 0, "earthquake": 0, "last_date": None}
                  for code in w["county_codes"]}
    per_state = {}
    for code in w["province_codes"]:
        short = cn_common.short_province(w["province_names"][code])
        per_state[short] = {"total": 0, "statewide": 0, "by_type": {"earthquake": 0}}
    for eq in earthquakes:
        county = eq.get("county")
        if county and county in per_county:
            rec = per_county[county]
            rec["total"] += 1
            rec["earthquake"] += 1
            date = eq.get("date")
            if date and (rec["last_date"] is None or date > rec["last_date"]):
                rec["last_date"] = date
        state = eq.get("state")
        if state and state in per_state:
            rec = per_state[state]
            rec["total"] += 1
            rec["by_type"]["earthquake"] += 1

    columns = ["geoid", "total", "earthquake", "last_date"]
    rows = [[code, rec["total"], rec["earthquake"], rec["last_date"]]
            for code, rec in per_county.items()]

    events = [{
        "id": eq["id"],
        "title": eq["name"],
        "type": "earthquake",
        "incident_type": "Earthquake",
        "date": eq.get("date"),
        "state": eq.get("state"),
        "county": eq.get("county"),
        "cell": eq.get("cell"),
        "magnitude": eq.get("magnitude"),
        "deaths": eq.get("deaths"),
        "loss_yuan": eq.get("direct_loss_yuan"),
    } for eq in earthquakes]

    years = sorted({(eq.get("date") or "")[:4] for eq in earthquakes if eq.get("date")})
    by_year = []
    for year in years:
        count = sum(1 for eq in earthquakes if (eq.get("date") or "").startswith(year))
        by_year.append({"year": int(year), "events": count, "cost_usd": None,
                        "deaths": None, "cost_known": 0,
                        "unit": "元（直接经济损失）"})

    noaa_states = {}
    for short, rec in per_state.items():
        noaa_states[short] = {
            "count": {"earthquake": rec["by_type"]["earthquake"]},
            "cost_usd": {"earthquake": None},
        }

    # The front end reads the window as ISO dates and prints the year part, so
    # it is published in that shape.
    fema = {
        "window": [f"{int(years[0])}-01-01" if years else None,
                   f"{int(years[-1])}-12-31" if years else None],
        "as_of": max((eq.get("date") or "" for eq in earthquakes), default=None),
        "rule": ("全国没有公开的、可按县逐条查询的官方灾害登记册，中国的灾害统计分散在应急管理部、"
                 "水利部与气象部门的年报口径里。这里统计的是 USGS ComCat 目录里震级 ≥ "
                 f"{MIN_MAGNITUDE:g}、震中落在我国陆地区块上的地震，按震中落到的县市区计数；"
                 "同一事件只计一次。这是「被记录的事件数」，不是损失程度，也不等于灾害发生次数。"
                 "USGS 的目录不含死亡、失踪、受伤与直接经济损失，所以这些字段是 null。"),
        "types": EVENT_TYPES,
        "counties": {"columns": columns, "rows": rows},
        "states": per_state,
        "recent_days": RECENT_DAYS,
        "recent": [],
        "events": events,
        "province_losses": {},
        "city_losses": {},
        "notes": ("fema 段是同一批 USGS 地震按前端的表格口径重排，不是另一批灾害；"
                  "顶层 events 为空，因为没有与 FEMA / EM-DAT 对应的官方灾害计数口径。"),
    }

    noaa = {
        "years": [int(years[0]) if years else None, int(years[-1]) if years else None],
        "final": False,
        "unit": "元（直接经济损失，当年价格）",
        "rule": ("同一批 USGS 地震目录按发生年份汇总。USGS 不公布直接经济损失，"
                 "所以每年的金额合计是 null，只给事件数。"),
        "types": [{"id": t["id"], "name": t["name"]} for t in EVENT_TYPES],
        "states": noaa_states,
        "national": {
            "events": len(earthquakes),
            "cost_usd": None,
            "deaths": None,
            "by_year": by_year,
            "costliest": [],
            "cost_note": "USGS 的目录不含直接经济损失，也不含遇难人数，合计是 null。",
        },
    }

    out = {
        "version": 1,
        "vintage": f"USGS ComCat 目录（{source_id}），震级 ≥ {MIN_MAGNITUDE:g}",
        "notes": NOTES.format(count=len(earthquakes), limit=MAX_EVENTS, mag=MIN_MAGNITUDE),
        "sources": sources,
        "rule": (
            f"只收录 USGS ComCat 目录里震级 ≥ {MIN_MAGNITUDE:g}、震中落在我国陆地区块上的地震，按发生日期排序；"
            f"超过 {MAX_EVENTS} 条时按震级从大到小截断并在 notes 里写明。"
            "USGS 不提供人员伤亡与经济损失，所以这些字段是 null。"
        ),
        "earthquakes": earthquakes,
        "events": [],
        "province_losses": {},
        "city_losses": {},
        "fema": fema,
        "noaa": noaa,
    }
    write_web("disasters.json", out)
    save_interim("_disasters", out)
    print("    disasters: %d earthquakes (M ≥ %g)" % (len(earthquakes), MIN_MAGNITUDE))
