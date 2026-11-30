"""lenses.json — the map's data overlays for all of China.

Every lens says how it was computed and which published source it came from.
County statistics are shown on the hexes that county owns; provincial
statistics are shown on the whole province; the land lenses come straight from
the world's land-cover shares.  Missing data stays null, never zero.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from ..core.paths import WEB_DATA
from ..core.store import load_interim, write_web
from .cn_geo import county_cells, grid, projection, world

REQUIRES = ["_world", "counties.json", "cities.json", "usgs_quakes_cn", "nbs_province_panel"]
PRODUCES = ["lenses.json", "lenses/"]

GROUPS = [
    {"id": "people", "name": "人口"},
    {"id": "prosperity", "name": "财富"},
    {"id": "knowledge", "name": "知识"},
    {"id": "life", "name": "生活"},
    {"id": "hazards", "name": "灾害"},
    {"id": "land", "name": "土地"},
]

DOMAIN_NOTE = " 颜色覆盖各格子数值的第 2—98 百分位，超出部分用两端颜色表示。"

VINTAGE = ("第七次全国人口普查（2020）、分县地区生产总值汇编、国家统计局分省年度数据、"
           "MODIS 陆地覆盖（2024）与 SRTM 高程")


def nice(v: float, up: bool) -> float:
    """v rounded outward (up or down) to 2 significant digits."""
    if v == 0:
        return 0
    mag = 10 ** (math.floor(math.log10(abs(v))) - 1)
    return round((math.ceil if up else math.floor)(v / mag) * mag, 10)


def percentile_domain(values: list, log: bool) -> list[float] | None:
    """[2nd, 98th] percentile of the non-null hex values, rounded outward."""
    vals = sorted(v for v in values if v is not None and (v > 0 or not log))
    if not vals:
        return None
    lo, hi = vals[int(0.02 * (len(vals) - 1))], vals[int(0.98 * (len(vals) - 1))]
    lo, hi = nice(lo, False), nice(hi, True)
    return [lo, hi] if hi > lo else [lo, nice(vals[-1], True)]


def _table(name: str) -> list:
    path = WEB_DATA / name
    if not path.exists():
        return []
    doc = json.loads(path.read_text(encoding="utf-8"))
    return doc if isinstance(doc, list) else []


def _county_table() -> dict:
    """counties.json -> {geoid: {column: value}}."""
    path = WEB_DATA / "counties.json"
    if not path.exists():
        return {}
    doc = json.loads(path.read_text(encoding="utf-8"))
    cols = doc["columns"]
    out = {}
    for row in doc["rows"]:
        rec = dict(zip(cols, row))
        out[rec.get("geoid")] = rec
    return out


def _panel_values(indicator: str) -> dict:
    """{province code: the latest published value} for one panel indicator."""
    try:
        panel = load_interim("nbs_province_panel")
    except FileNotFoundError:
        return {}
    values = ((panel.get("indicators") or {}).get(indicator) or {}).get("values") or {}
    out = {}
    for code, by_period in values.items():
        if not by_period:
            continue
        latest = max(by_period)
        out[code] = by_period[latest]
    return out


def build() -> None:
    w = world()
    g = grid(w)
    proj = projection(w)
    size = g.size
    owner = w["owner"]
    cells_of = county_cells(w)
    county_codes = w["county_codes"]
    province_codes = w["province_codes"]
    county_names = w["county_names"]

    counties = _county_table()
    cities = {c["id"]: c for c in _table("cities.json") if isinstance(c, dict) and c.get("id")}

    county_val = {}
    for code in county_codes:
        rec = counties.get(code, {})
        row = {"name": county_names.get(code, code)}
        for key in ("population", "density", "gdp", "gdp_per_capita", "urban_rate", "employed"):
            row[key] = rec.get(key)
        jobs = (cities.get(code) or {}).get("jobs") or {}
        row["science_jobs"] = (jobs.get("professional") or 0) + (jobs.get("information") or 0) or None
        row["culture_jobs"] = (jobs.get("arts") or 0) + (jobs.get("education") or 0) or None
        row["agri_jobs"] = jobs.get("agriculture") or None
        row["industry_jobs"] = sum(jobs.get(k) or 0 for k in ("manufacturing", "construction", "mining")) or None
        row["employed"] = (cities.get(code) or {}).get("employed") or row.get("employed")
        county_val[code] = row

    def spread_county(pick) -> list:
        """A county value painted on the hexes that county owns."""
        values = [None] * size
        for ci, cells in cells_of.items():
            code = county_codes[ci] if ci < len(county_codes) else None
            v = pick(county_val.get(code, {}))
            if v is None:
                continue
            for c in cells:
                values[c] = v
        return values

    def per_hex_population() -> list:
        """Each county's people spread over its hexes (the hexes are equal in area)."""
        values = [None] * size
        for ci, cells in cells_of.items():
            code = county_codes[ci] if ci < len(county_codes) else None
            pop = county_val.get(code, {}).get("population")
            if not pop or not cells:
                continue
            share = pop / len(cells)
            for c in cells:
                values[c] = share
        return values

    def spread_province(values_by_province: dict) -> list:
        """A provincial value painted on every hex of that province."""
        values = [None] * size
        for idx, code in enumerate(province_codes):
            v = values_by_province.get(code)
            if v is None:
                continue
            for c in range(size):
                if owner[c] == idx:
                    values[c] = v
        return values

    pct = w["pct"]
    cover = w["cover"]

    def land_share(key):
        return [round(pct[key][i] / 100, 4) if owner[i] >= 0 and cover[i] else None for i in range(size)]

    quakes = [None] * size
    try:
        records = load_interim("usgs_quakes_cn").get("quakes") or []
    except FileNotFoundError:
        records = []
    for q in records:
        try:
            x, y = proj(float(q["lon"]), float(q["lat"]))
        except (KeyError, TypeError, ValueError):
            continue
        c = g.cell_at(x, y)
        if c < 0:
            continue
        quakes[c] = (quakes[c] or 0) + 1

    income_by_prov = _panel_values("disposable_income")
    grain_by_prov = _panel_values("grain_output")
    students_by_prov = _panel_values("higher_edu_students")

    lenses = [
        {
            "id": "density", "group": "people", "name": "人口密度", "icon": "l-people", "emoji": "👥",
            "unit": "人 / 平方公里", "format": "float", "scale": "log", "higher_is": "neutral",
            "ramp": ["#1b1035", "#4b2377", "#9a3b8a", "#e0645e", "#f9b24a", "#fff3a8"],
            "source": "census_county_2020",
            "description": "每个县级单位的人口 ÷ 行政区面积（平方公里）。格子显示它所属县级单位的数值。",
            "values": spread_county(lambda r: r["density"]),
        },
        {
            "id": "population", "group": "people", "name": "人口", "icon": "l-people", "emoji": "👥",
            "unit": "人", "format": "int", "scale": "log", "higher_is": "neutral",
            "ramp": ["#12182e", "#25406e", "#3a72a8", "#63a9cf", "#a6d7e6", "#eaf7fb"],
            "source": "census_county_2020",
            "description": "县级单位的常住人口按其占有的格子数平均分摊到格子上，即每个格子的平均人口。",
            "values": per_hex_population(),
        },
        {
            "id": "gdp", "group": "prosperity", "name": "地区生产总值", "icon": "y-gold", "emoji": "💰",
            "unit": "元", "format": "usd", "scale": "log", "higher_is": "good",
            "ramp": ["#2b1a05", "#6b3f0c", "#a86a15", "#d99b2c", "#f2c95c", "#fdf3c4"],
            "source": "county_gdp",
            "description": "县级单位的地区生产总值（当年价，人民币）。",
            "values": spread_county(lambda r: r["gdp"]),
        },
        {
            "id": "gdp_per_capita", "group": "prosperity", "name": "人均地区生产总值",
            "icon": "l-income", "emoji": "💵",
            "unit": "元 / 人", "format": "usd", "scale": "log", "higher_is": "good",
            "ramp": ["#2b1a05", "#6b3f0c", "#a86a15", "#d99b2c", "#f2c95c", "#fdf3c4"],
            "source": "county_gdp",
            "description": "地区生产总值 ÷ 常住人口。",
            "values": spread_county(lambda r: r["gdp_per_capita"]),
        },
        {
            "id": "income", "group": "prosperity", "name": "居民人均可支配收入", "icon": "l-income", "emoji": "💵",
            "unit": "元", "format": "usd", "scale": "linear", "higher_is": "good",
            "ramp": ["#3a1c0b", "#7a4413", "#b8781f", "#e3b23c", "#f6e27f", "#fffbe0"],
            "source": "nbs_province_panel",
            "description": "各省居民人均可支配收入，显示在该省的格子上（县级不单独公布这项收入统计）。",
            "values": spread_province(income_by_prov),
        },
        {
            "id": "urban_rate", "group": "prosperity", "name": "城镇化率", "icon": "l-developed", "emoji": "🏙️",
            "unit": "占比", "format": "pct", "scale": "linear", "higher_is": "neutral",
            "ramp": ["#121218", "#2c2c3c", "#4b4b66", "#727294", "#a3a3c2", "#e2e2f0"],
            "source": "census_county_2020",
            "description": "城镇人口占常住人口的比重。",
            "values": spread_county(lambda r: r["urban_rate"]),
        },
        {
            "id": "grain", "group": "prosperity", "name": "粮食产量", "icon": "l-food", "emoji": "🌾",
            "unit": "万吨", "format": "float", "scale": "linear", "higher_is": "good",
            "ramp": ["#22300c", "#3f5212", "#647a1c", "#93a52c", "#c2cd5e", "#eef3b5"],
            "source": "nbs_province_panel",
            "description": "各省全年粮食总产量，显示在该省的格子上（县级不单独公布粮食产量）。",
            "values": spread_province(grain_by_prov),
        },
        {
            "id": "universities", "group": "knowledge", "name": "普通高等学校在校生", "icon": "l-degrees", "emoji": "🎓",
            "unit": "万人", "format": "float", "scale": "log", "higher_is": "good",
            "ramp": ["#08203e", "#0f4c81", "#2a7fc1", "#5fa8e0", "#a6d1f2", "#eaf5ff"],
            "source": "nbs_province_panel",
            "description": "各省普通高等学校在校学生数（万人），显示在该省的格子上。",
            "values": spread_province(students_by_prov),
        },
        {
            "id": "science_jobs", "group": "knowledge", "name": "科技从业人员", "icon": "l-science", "emoji": "🔬",
            "unit": "人", "format": "int", "scale": "log", "higher_is": "good",
            "ramp": ["#04203a", "#0d4a7a", "#1f7bb5", "#48a7d8", "#93cdec", "#e8f6ff"],
            "source": "census_county_2020",
            "description": "科学研究和技术服务业、信息传输软件和信息技术服务业的从业人员人数。",
            "values": spread_county(lambda r: r["science_jobs"]),
        },
        {
            "id": "culture_jobs", "group": "knowledge", "name": "文教从业人员", "icon": "l-culture", "emoji": "🎭",
            "unit": "人", "format": "int", "scale": "log", "higher_is": "good",
            "ramp": ["#2a1338", "#4d2168", "#7a3593", "#a559b8", "#cd8ed6", "#f2dcf6"],
            "source": "census_county_2020",
            "description": "文化体育娱乐业与教育的从业人员人数。",
            "values": spread_county(lambda r: r["culture_jobs"]),
        },
        {
            "id": "employment", "group": "life", "name": "十五岁及以上就业人口", "icon": "l-commute", "emoji": "👷",
            "unit": "人", "format": "int", "scale": "log", "higher_is": "neutral",
            "ramp": ["#1d2a1e", "#37502f", "#5a7a45", "#87a562", "#b7cd8c", "#e9f3c6"],
            "source": "census_county_2020",
            "description": "第七次全国人口普查「按行业分组的人口」合计，即十五岁及以上就业人口；"
                           "全国没有逐县逐年的完整就业统计，这里用普查口径：长表抽样人数按本县实际抽样率放大到全人口。",
            "values": spread_county(lambda r: r["employed"]),
        },
        {
            "id": "agri_jobs", "group": "life", "name": "农业从业人员", "icon": "l-food", "emoji": "🌾",
            "unit": "人", "format": "int", "scale": "log", "higher_is": "neutral",
            "ramp": ["#22300c", "#3f5212", "#647a1c", "#93a52c", "#c2cd5e", "#eef3b5"],
            "source": "census_county_2020",
            "description": "农、林、牧、渔业的从业人员人数。",
            "values": spread_county(lambda r: r["agri_jobs"]),
        },
        {
            "id": "industry_jobs", "group": "life", "name": "工业从业人员", "icon": "l-production", "emoji": "⚙️",
            "unit": "人", "format": "int", "scale": "log", "higher_is": "neutral",
            "ramp": ["#2e1a0b", "#5c3411", "#8d551a", "#b8802f", "#ddaa5c", "#f6dfae"],
            "source": "census_county_2020",
            "description": "制造业、建筑业与采矿业的从业人员人数。",
            "values": spread_county(lambda r: r["industry_jobs"]),
        },
        {
            "id": "quakes", "group": "hazards", "name": "地震频次", "icon": "l-disasters", "emoji": "🌪️",
            "unit": "次（M4.0 及以上）", "format": "int", "scale": "linear", "higher_is": "bad",
            "ramp": ["#1a0b0b", "#4a1616", "#7d2424", "#b03a3a", "#dc6b6b", "#f6bdbd"],
            "source": "usgs_quakes_cn",
            "description": "1900 年以来该格子内记录的 4.0 级及以上地震次数（USGS ComCat 目录）。"
                           "这是历史记录，不是地震预报。",
            "values": quakes,
        },
        {
            "id": "forest", "group": "land", "name": "森林覆盖", "icon": "l-forest", "emoji": "🌲",
            "unit": "占比", "format": "pct", "scale": "linear", "higher_is": "good",
            "ramp": ["#0b1f0f", "#14401c", "#1f6b2b", "#3a9443", "#7fc07a", "#d5efcd"],
            "source": "gibs_landcover_cn",
            "description": "格子里 MODIS 陆地覆盖中各类森林的平均占比。",
            "values": land_share("forest"),
        },
        {
            "id": "farmland", "group": "land", "name": "耕地比重", "icon": "l-farmland", "emoji": "🚜",
            "unit": "占比", "format": "pct", "scale": "linear", "higher_is": "neutral",
            "ramp": ["#141d05", "#2f4510", "#557019", "#84a02a", "#b8cf55", "#eef7b8"],
            "source": "gibs_landcover_cn",
            "description": "格子里 MODIS 陆地覆盖中耕地（12）与耕地/自然镶嵌（14）的平均占比。",
            "values": land_share("crop"),
        },
        {
            "id": "developed", "group": "land", "name": "城镇建设用地", "icon": "l-developed", "emoji": "🏙️",
            "unit": "占比", "format": "pct", "scale": "linear", "higher_is": "neutral",
            "ramp": ["#121218", "#2c2c3c", "#4b4b66", "#727294", "#a3a3c2", "#e2e2f0"],
            "source": "gibs_landcover_cn",
            "description": "格子里 MODIS 陆地覆盖中城镇用地（13）的平均占比。",
            "values": land_share("developed"),
        },
        {
            "id": "grassland", "group": "land", "name": "草地比重", "icon": "l-farmland", "emoji": "🐑",
            "unit": "占比", "format": "pct", "scale": "linear", "higher_is": "neutral",
            "ramp": ["#22301a", "#3e5227", "#5f7836", "#8a9f4d", "#b6c472", "#e6efb0"],
            "source": "gibs_landcover_cn",
            "description": "格子里 MODIS 陆地覆盖中稀树草原（9）与草地（10）的平均占比。",
            "values": land_share("grass"),
        },
        {
            "id": "elevation", "group": "land", "name": "平均海拔", "icon": "l-mountain", "emoji": "🏔️",
            "unit": "米", "format": "int", "scale": "linear", "higher_is": "neutral",
            "ramp": ["#1d4d3a", "#3f7a4a", "#7fa35b", "#c2bd77", "#e3ded0", "#fbfaf7"],
            "source": "terrain_tiles_cn",
            "description": "格子里陆地采样点的平均海拔（米）。",
            "values": [w["elev"][i] if owner[i] >= 0 and w["elev"][i] > -4000 else None for i in range(size)],
        },
    ]

    for lens in lenses:
        lens["domain"] = percentile_domain(lens["values"], lens["scale"] == "log")
        lens["description"] += DOMAIN_NOTE

    groups = [g for g in GROUPS if any(l["group"] == g["id"] for l in lenses)]
    # A lens' values are one number per hex, and all nineteen of them are a third of a megabyte.
    # The map opens on the terrain and needs none of them, so each lens keeps its values in its
    # own file and the browser fetches that file when the lens is picked.
    for lens in lenses:
        write_web(f"lenses/{lens['id']}.json", {"id": lens["id"], "values": lens["values"]})
        lens.pop("values", None)
    write_web("lenses.json", {
        "vintage": VINTAGE,
        "groups": groups,
        "lenses": lenses,
    })


# ---------------------------------------------------------------------------------------------- check


def check(web_dir) -> list:
    web_dir = Path(web_dir)
    p = web_dir / "lenses.json"
    if not p.exists():
        return [("NOTE", "lenses.json: missing (optional, skipped)")]
    out = []
    bad = lambda m: out.append(("FAIL", "lenses.json: " + m))  # noqa: E731
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as exc:
        return [("FAIL", "lenses.json: invalid JSON (%s)" % exc)]
    lenses = doc.get("lenses")
    if not isinstance(lenses, list) or not lenses:
        return [("FAIL", "lenses.json: no lenses")]
    ids = [l.get("id") for l in lenses]
    if len(set(ids)) != len(ids):
        bad("duplicate lens ids")
    groups = {g["id"] for g in doc.get("groups", [])}
    for l in lenses:
        for key in ("id", "group", "name", "unit", "format", "scale", "ramp", "description"):
            if key not in l:
                bad("lens %r: missing %r" % (l.get("id"), key))
        if l.get("format") == "category":
            if not l.get("categories"):
                bad("lens %r: categorical lens without categories" % l.get("id"))
        elif l.get("domain") is None:
            bad("lens %r: no domain" % l.get("id"))
        if l.get("group") not in groups:
            bad("lens %r: group %r is not in groups" % (l.get("id"), l.get("group")))
    # The values live one file per lens; every lens must have its file, with one value per hex.
    filled = 0
    for l in lenses:
        vp = web_dir / "lenses" / ("%s.json" % l.get("id"))
        if not vp.exists():
            bad("lens %r: no lenses/%s.json" % (l.get("id"), l.get("id")))
            continue
        try:
            values = json.loads(vp.read_text(encoding="utf-8")).get("values")
        except ValueError as exc:
            bad("lens %r: invalid values file (%s)" % (l.get("id"), exc))
            continue
        if not isinstance(values, list):
            bad("lens %r: values file has no values" % l.get("id"))
            continue
        filled += sum(1 for v in values if v is not None)
    out.append(("NOTE", "lenses.json: %d lenses, %d non-null values in lenses/*.json" % (len(lenses), filled)))
    return out
