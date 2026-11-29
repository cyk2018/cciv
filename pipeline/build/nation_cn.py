"""nation.json — China as a whole: the top bar's yields and the industry list."""

from __future__ import annotations

import json

from ..core.paths import WEB_DATA
from ..core.store import write_web
from . import cn_common

REQUIRES = ["_world", "cities.json", "states.json"]
PRODUCES = ["nation.json"]

YEAR = 2020


def _panel(panel, code, indicator, period=None):
    values = ((panel.get("indicators") or {}).get(indicator) or {}).get("values") or {}
    by_prov = values.get(code) or {}
    if not by_prov:
        return None
    if period and period in by_prov:
        return by_prov[period]
    return by_prov[max(by_prov)]


def _common_year(gdp_provinces: dict) -> int | None:
    """The most recent year every province publishes a GDP and an industry split for."""
    years = None
    for prov in gdp_provinces.values():
        have = set(prov.get("yearly") or {}) & set(prov.get("ind_yearly") or {})
        years = have if years is None else (years & have)
    if not years:
        return None
    return int(max(years))


def build() -> None:
    cities = json.loads((WEB_DATA / "cities.json").read_text(encoding="utf-8"))
    table = cn_common.county_table()
    panel = table["panel"]
    census = table["census"]
    gdp_provinces = table["gdp_provinces"]
    provinces = census.get("provinces") or {}

    # --- population and its 2010–2020 change --------------------------------
    population = sum((row.get("population") or 0) for row in provinces.values())
    pop_2010 = pop_2020 = 0
    for code in provinces:
        a = _panel(panel, code, "population", "2010")
        b = _panel(panel, code, "population", "2020")
        if a and b:
            pop_2010 += a
            pop_2020 += b
    growth = round(pop_2020 / pop_2010 - 1, 5) if pop_2010 and pop_2020 else None
    growth_years = [2010, 2020] if growth is not None else None

    urban = sum((row.get("urban") or 0) for row in provinces.values())
    urban_rate = (urban / population) if (urban and population) else None

    # --- employment from the census' industry table ------------------------
    # The county rows, summed: the national employment total is then exactly
    # the total the map shows county by county.  (The census' own provincial
    # rows would add the same thing with the provincial sampling factor.)
    jobs = {k: 0 for k in cn_common.INDUSTRIES}
    for row in (table["counties"] or {}).values():
        for k, v in (row.get("jobs") or {}).items():
            jobs[k] += int(v or 0)
    employed = sum(jobs.values()) or None

    # --- GDP ---------------------------------------------------------------
    year = _common_year(gdp_provinces)
    gdp = pri = sec = ter = 0
    gdp_years = []
    for prov in gdp_provinces.values():
        if year is None:
            break
        v = (prov.get("yearly") or {}).get(str(year))
        ind = (prov.get("ind_yearly") or {}).get(str(year)) or {}
        if v is None:
            continue
        gdp += v
        pri += ind.get("pri") or 0
        sec += ind.get("sec") or 0
        ter += ind.get("ter") or 0
        gdp_years.append(str(year))
    gdp_value = int(round(gdp * 1e8)) if gdp else None
    # Every province's yearly GDP, summed: the same-year national denominator for county shares
    # (county GDP years range from 2014 to 2025, so dividing by the latest year would mix vintages).
    gdp_by_year = {}
    for y in range(2015, (year or 2025) + 1):
        vals = [(prov.get("yearly") or {}).get(str(y)) for prov in gdp_provinces.values()]
        if vals and all(v is not None for v in vals):
            gdp_by_year[str(y)] = int(round(sum(vals) * 1e8))
    gdp_by_industry = None
    if gdp_value:
        gdp_by_industry = cn_common.split_gdp_by_industry(
            gdp_value,
            int(round(pri * 1e8)) if pri else None,
            int(round(sec * 1e8)) if sec else None,
            int(round(ter * 1e8)) if ter else None,
        )

    yields = cn_common.yields_from_jobs(jobs, gdp_value)

    # --- income, prices, unemployment (population-weighted) ------------------
    def weighted(indicator):
        num = den = 0.0
        for code, row in provinces.items():
            v = _panel(panel, code, indicator)
            pop = row.get("population") or 0
            if v is None or not pop:
                continue
            num += float(v) * pop
            den += pop
        return num / den if den else None

    median_income = weighted("disposable_income")
    home_value = weighted("housing_price")
    unemployment = weighted("unemployment_rate")

    write_web("nation.json", {
        "vintage": "第七次全国人口普查（2020）、分省年度数据与分县地区生产总值汇编",
        "year": YEAR,
        "gdp_vintage": f"分省地区生产总值（{year} 年，当年价格）" if year else "分省地区生产总值",
        "gdp_by_year": gdp_by_year or None,
        "nation": {
            "population": int(population) if population else None,
            "yields": yields,
            "jobs": jobs,
            "employed": int(employed) if employed else None,
            "median_income": int(round(median_income)) if median_income else None,
            "median_rent": None,
            "home_value": int(round(home_value)) if home_value else None,
            "unemployment": round(unemployment, 3) if unemployment is not None else None,
            "rent_burden": None,
            "urban_rate": round(urban_rate, 4) if urban_rate is not None else None,
            "gdp": gdp_value,
            "gdp_year": year,
            "gdp_by_industry": gdp_by_industry,
            "gdp_undisclosed": None,
            "gdp_estimated": [k for k in (gdp_by_industry or {}) if k != "agriculture"],
            "growth": growth,
            "growth_years": growth_years,
        },
        "yields": cn_common.YIELDS,
        "industries": cn_common.INDUSTRIES,
        "rural_income_yuan": None,
        "rules": {
            "employment": cn_common.JOB_RULE,
        },
    })
    print(f"    nation: population {population:,.0f}, GDP {gdp_value or 0:,} ({year}), employed {employed:,}")
