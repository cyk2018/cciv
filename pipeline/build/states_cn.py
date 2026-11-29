"""states.json — the 34 province-level divisions of China (the map's regions).

Same economic shape as a city, aggregated from the census, the GDP series and
the national statistical panel, plus the land-cover shares of the province's
hexes and its mapped power stations.
"""

from __future__ import annotations

import json

from ..core.paths import WEB_DATA
from ..core.store import load_interim, write_web
from . import cn_common
from .cn_geo import grid, province_cells, projection, world

REQUIRES = ["_world", "datav_boundaries_cn", "census_county_2020", "county_gdp", "nbs_province_panel"]
PRODUCES = ["states.json"]

YEAR = 2024


def _panel(table, code, indicator, period=None):
    values = ((table["panel"].get("indicators") or {}).get(indicator) or {}).get("values") or {}
    by_prov = values.get(code) or {}
    if not by_prov:
        return None
    if period and period in by_prov:
        return by_prov[period]
    latest = max(by_prov)
    return by_prov[latest]


def _panel_year(table, code, indicator) -> int | None:
    values = ((table["panel"].get("indicators") or {}).get(indicator) or {}).get("values") or {}
    by_prov = values.get(code) or {}
    return int(max(by_prov)) if by_prov else None


def build() -> None:
    w = world()
    g = grid(w)
    proj = projection(w)
    table = cn_common.county_table()
    counties = table["counties"]
    cells_of = province_cells(w)
    province_codes = w["province_codes"]
    province_names = w["province_names"]
    gdp_provinces = table["gdp_provinces"]
    census_provinces = table["census"].get("provinces") or {}

    resources = None
    try:
        resources = load_interim("_resources")
    except FileNotFoundError:
        resources = None

    states = []
    for index, code in enumerate(province_codes):
        name = province_names[code]
        short = cn_common.short_province(name)
        prov_gdp = gdp_provinces.get(short) or {}
        yearly = prov_gdp.get("yearly") or {}
        ind_yearly = prov_gdp.get("ind_yearly") or {}
        years = sorted(set(yearly) & set(ind_yearly))
        gdp_year = int(years[-1]) if years else None
        gdp_yi = yearly.get(str(gdp_year)) if gdp_year else None
        ind = ind_yearly.get(str(gdp_year)) or {} if gdp_year else {}
        gdp = int(round(gdp_yi * 1e8)) if gdp_yi else None

        crow = census_provinces.get(code) or {}
        population = crow.get("population")
        urban = crow.get("urban")
        urban_rate = (urban / population) if (urban and population) else None
        if urban_rate is None:
            v = _panel(table, code, "urbanization_rate")
            urban_rate = (v / 100.0) if v is not None else None

        members = [r for r in counties.values() if r["province"] == code]
        jobs = {k: 0 for k in cn_common.INDUSTRIES}
        for row in members:
            for k, v in (row.get("jobs") or {}).items():
                jobs[k] += int(v or 0)
        employed = sum(jobs.values()) or None

        gdp_by_industry = cn_common.split_gdp_by_industry(
            gdp, ind.get("pri"), ind.get("sec"), ind.get("ter")
        ) if gdp else None
        estimated = None
        if gdp_by_industry:
            estimated = [k for k in gdp_by_industry if k not in ("agriculture",)]

        pop_2010 = _panel(table, code, "population", "2010")
        pop_2020 = _panel(table, code, "population", "2020")
        growth = growth_years = None
        if pop_2010 and pop_2020:
            growth = round(pop_2020 / pop_2010 - 1, 4)
            growth_years = [2010, 2020]

        cells = cells_of.get(index, [])
        label = None
        if cells:
            xs = [g.center(*g.col_row(c))[0] for c in cells]
            ys = [g.center(*g.col_row(c))[1] for c in cells]
            label = {"x": round(sum(xs) / len(xs), 1), "y": round(sum(ys) / len(ys), 1), "angle": 0.0, "size": 40.0}

        universities = _panel(table, code, "higher_edu_students")

        states.append({
            "fips": code,
            "abbr": cn_common.short_province(name),
            "name": name,
            "population": population,
            "yields": cn_common.yields_from_jobs(jobs, gdp),
            "jobs": jobs,
            "employed": employed,
            "median_income": _panel(table, code, "disposable_income"),
            "median_rent": None,
            "home_value": _panel(table, code, "housing_price"),
            "unemployment": _panel(table, code, "unemployment_rate"),
            "rent_burden": None,
            "gdp": gdp,
            "gdp_year": gdp_year,
            "gdp_by_industry": gdp_by_industry,
            "gdp_undisclosed": None,
            "gdp_estimated": estimated,
            "growth": growth,
            "growth_years": growth_years,
            "urban_rate": urban_rate,
            "ranks": {},
            "label": label,
            "land": _land_shares(w, cells),
            "energy": _energy(resources, cells),
            "tourism_revenue_yi": None,
            "higher_edu_students": universities,
            "higher_edu_year": _panel_year(table, code, "higher_edu_students"),
            "rd_expenditure_yi": _panel(table, code, "rd_expenditure"),
            "edu_expenditure_yi": _panel(table, code, "edu_expenditure"),
            "grain_10k_t": _panel(table, code, "grain_output"),
            "import_export_yi": _panel(table, code, "import_export"),
            "gdp_source": (prov_gdp.get("gdp2025") and "经济大观汇编（国家统计局与各地统计局发布）") if prov_gdp else None,
            "gdp_note": prov_gdp.get("note"),
        })

    for key in ("food", "production", "gold", "science", "culture"):
        vals = sorted(((s["yields"].get(key), s["fips"]) for s in states if s["yields"].get(key) is not None),
                      key=lambda t: (-(t[0] or 0), t[1]))
        ranks = {fips: i + 1 for i, (_, fips) in enumerate(vals)}
        for s in states:
            s["ranks"][key] = ranks.get(s["fips"])

    write_web("states.json", states)


def _land_shares(w, cells):
    keys = ("forest", "crop", "pasture", "grass", "shrub", "wetland", "developed")
    out = {}
    for k in keys:
        arr = w["pct"].get(k) or []
        vals = [arr[c] for c in cells if arr[c] is not None]
        out[k] = round(sum(vals) / len(vals) / 100.0, 4) if vals else None
    return out


def _energy(resources, cells):
    if not resources:
        return None
    cellset = set(cells or [])
    units = {}
    for spec in resources.get("types") or []:
        if isinstance(spec, dict) and spec.get("key"):
            units[spec["key"]] = spec.get("unit")
    by_type = {}
    sites = {}
    for item in resources.get("items", []):
        if item.get("cell") not in cellset:
            continue
        t = item.get("type")
        if t not in by_type:
            by_type[t] = 0
            sites[t] = 0
        sites[t] += 1
        if item.get("value") and units.get(t) == "MW":
            by_type[t] += item["value"]
    if not by_type:
        return None
    return {
        "unit": "MW",
        "total": sum(by_type.values()),
        "by_type": by_type,
        "sites": sites,
        "note": "只统计地图上画出来的电厂（按每类资源设定的门槛筛选，含在运、规划与口径未注明）；"
                "这是地图上可见的装机容量，不是全省的发电装机总量。",
    }
