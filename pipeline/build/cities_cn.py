"""cities.json — the 2 874 county-level cities of China, on the map.

A "city" here is a county-level division (县市区) and its government seat, so
the map keeps a consistent banner density from the Pearl River Delta to the
Tibetan plateau.  Every figure comes from the census, the GDP series or the
national statistical panel; the industry breakdown is the census' own
"population by industry" table (see cn_common.JOB_RULE).
"""

from __future__ import annotations

import math

from ..core.store import save_interim, write_web
from . import cn_common
from .cn_geo import county_cells, grid, land_cell_for, projection, world

REQUIRES = ["_world", "datav_boundaries_cn", "census_county_2020", "county_gdp"]
PRODUCES = ["cities.json", "cities-detail.json", "jobs.json"]

YEAR = 2024
# The seat of the State Council sits in 东城区; marking every Beijing district as
# "capital" would put the capitol landmark on 16 city tiles at once.
CAPITAL_CODE = "110101"

# Five fields of a city record that only the City View screen reads (its rank in the national
# tables, the five counties with the closest population, the census population series and the
# industry split of its GDP).  They are a third of cities.json, and the map's first paint does
# not need them, so they live in their own file and are fetched when a city is opened.
DETAIL_FIELDS = ("ranks", "peers", "pop_series", "gdp_by_industry", "gdp_estimated")


def build() -> None:
    w = world()
    g = grid(w)
    proj = projection(w)
    table = cn_common.county_table()
    counties = table["counties"]
    bounds = table["bounds"]
    cells_of = county_cells(w)
    county_codes = w["county_codes"]

    cities = []
    for code in county_codes:
        row = counties.get(code) or {}
        name = row.get("name") or w["county_names"].get(code, code)
        prov_name = row.get("province_name") or ""
        feat = bounds["counties"].get(code) or {}
        center = feat.get("center")
        if center:
            lon, lat = float(center[0]), float(center[1])
        else:
            lon, lat = _ring_centroid(feat.get("rings") or [])
        x, y = proj(lon, lat)
        cell = land_cell_for(g, w, lon, lat)
        my_cells = cells_of.get(county_codes.index(code), [])

        pop = row.get("population")
        pop_2010 = row.get("pop_2010")
        gdp = row.get("gdp")
        jobs = row.get("jobs") or {k: 0 for k in cn_common.INDUSTRIES}
        employed = row.get("employed")
        yields = row.get("yields") or cn_common.yields_from_jobs(jobs, gdp)

        gdp_by_industry = cn_common.split_gdp_by_industry(
            gdp, row.get("gdp_pri"), row.get("gdp_sec"), row.get("gdp_ter")
        ) if gdp else None
        estimated = None
        if gdp_by_industry:
            estimated = [k for k in gdp_by_industry if k != "agriculture"]

        # One boundary basis for the chart and the badge, as in county_table().
        change = cn_common.population_growth(row)
        series = {}
        if change["growth_pop_2010"]:
            series["2010"] = int(change["growth_pop_2010"])
        if change["growth_base_2020"]:
            series["2020"] = int(change["growth_base_2020"])
        growth = change["growth"]

        cities.append({
            "id": code,
            "name": name,
            "full": f"{name}（{prov_name}）",
            "states": [prov_name],
            "metro": False,
            "capital": code == CAPITAL_CODE,
            "x": round(x, 2),
            "y": round(y, 2),
            "cell": cell,
            "population": int(pop) if pop else None,
            "employed": int(employed) if employed else None,
            "yields": yields,
            "jobs": jobs,
            "median_income": None,
            "median_rent": None,
            "home_value": None,
            "unemployment": None,
            "rent_burden": None,
            "gdp": int(gdp) if gdp else None,
            "gdp_year": row.get("gdp_year"),
            "gdp_by_industry": gdp_by_industry,
            "gdp_undisclosed": None,
            "gdp_estimated": estimated,
            "growth": growth,
            "growth_basis": change["growth_basis"],
            "growth_years": change["growth_years"],
            "counties": [code],
            "footprint": sorted(my_cells),
            "pop_series": series or None,
            "urban_rate": row.get("urban_rate"),
            "tourism_revenue_yi": None,
            "grain_10k_t": None,
            "gdp_cred": row.get("gdp_cred"),
            "gdp_src": row.get("gdp_src"),
            "ranks": {},
            "peers": [],
        })

    # ranks and peers
    cities.sort(key=lambda c: -(c["population"] or 0))

    def rank_of(key):
        values = [(c[key], c["id"]) for c in cities if c.get(key) is not None]
        values.sort(key=lambda t: (-t[0], t[1]))
        return {cid: i + 1 for i, (_, cid) in enumerate(values)}

    ranks = {
        "population": rank_of("population"),
        "gdp": rank_of("gdp"),
        "gdp_per_capita": {},
        "growth": {},
    }
    gpc = sorted((c["gdp"] / c["population"], c["id"]) for c in cities if c["population"] and c["gdp"])
    for i, (_, cid) in enumerate(gpc):
        ranks["gdp_per_capita"][cid] = i + 1
    grw = sorted((c["growth"], c["id"]) for c in cities if c.get("growth") is not None)
    for i, (_, cid) in enumerate(grw):
        ranks["growth"][cid] = i + 1
    for key in ("food", "production", "gold", "science", "culture"):
        vals = sorted(((c["yields"].get(key), c["id"]) for c in cities if c["yields"].get(key) is not None),
                      key=lambda t: (-(t[0] or 0), t[1]))
        ranks[key] = {cid: i + 1 for i, (_, cid) in enumerate(vals)}
    for c in cities:
        c["ranks"] = {k: ranks.get(k, {}).get(c["id"])
                      for k in ("population", "gdp", "gdp_per_capita", "growth",
                                "food", "production", "gold", "science", "culture")}

    pops = sorted((c["population"] or 0, c["id"]) for c in cities)
    for c in cities:
        p = c["population"] or 1
        scored = sorted(((abs(math.log(p / max(q, 1))), cid) for q, cid in pops if cid != c["id"]))
        c["peers"] = [cid for _, cid in scored[:5]]

    # The City View's fields move out of the map's city list.
    detail = {}
    for c in cities:
        detail[c["id"]] = {k: c.pop(k) for k in DETAIL_FIELDS if k in c}

    # The employment table (where residents work) is half of cities.json, and only the detail screens read
    # it: the city panel's industry list, the City View's specialisation and the advisors' economy view.
    # It moves to its own file, which the app fetches after the first frame, so the map's own data — the
    # part every visitor needs — stays small.  The industry order travels with the numbers, so the file
    # says which column is which industry.
    job_rows = {}
    for c in cities:
        jobs = c.get("jobs") or {}
        job_rows[c["id"]] = [int(jobs.get(k) or 0) for k in cn_common.INDUSTRIES]

    write_web("cities.json", [{k: v for k, v in c.items() if k != "jobs"} for c in cities])
    write_web("cities-detail.json", detail)
    write_web("jobs.json", {"industries": list(cn_common.INDUSTRIES), "jobs": job_rows})
    save_interim("_cities", {"cities": cities, "year": YEAR})


def _ring_centroid(rings):
    """A representative point for a county whose centre the boundary file lacks."""
    pts = [p for ring in rings for p in ring]
    if not pts:
        return 110.0, 35.0
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
