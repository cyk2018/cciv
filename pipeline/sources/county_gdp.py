"""County-, city- and province-level gross regional product.

Source: 经济大观 (shujudaguan.cn), a public data site that publishes the
National Bureau of Statistics' provincial and prefecture series together with
the GDP published by each local statistical bureau.  Its own metadata says the
provenance is "国家统计局公开接口 + 各地统计局发布", and every row carries the
source it came from ("official" / "panel" / "rating" / "third") plus a
credibility grade (A / B).  Those flags are kept and shown in the Almanac.

Two structures are read from the same file:
  * the county table (2 847 counties with GDP, growth and per-capita GDP), and
  * the 名录基线 roster — the official 《2023年统计用区划和城乡划分代码》 county
    list (2 988 units) with a GDP column, which also carries the development
    zones (开发区) that the county table leaves out.
"""

from __future__ import annotations

import json

from ..core.source import Source, SourceInfo

DATA_URL = "https://shujudaguan.cn/data.js"
HOMEPAGE = "https://shujudaguan.cn/"

# 名录基线 row layout: [name, gdp(亿元), growth(%), pc(万元), kind, year, src, cred]
ROSTER_KIND = {0: "county", 1: "special", 2: "special", 3: "development_zone"}


class CountyGdp(Source):
    info = SourceInfo(
        id="county_gdp",
        title="分县与分市地区生产总值（GDP）",
        publisher="经济大观 shujudaguan.cn（汇编自国家统计局公开接口与各地统计局发布）",
        homepage=HOMEPAGE,
        license="公开数据汇编（合理引用）；每条记录自带来源与可信度标注",
        description=(
            "31 个省级行政区、351 个地级行政区与 2848 个有数据的县级行政区的地区生产总值、"
            "实际增速、人均地区生产总值与三次产业增加值，并附各行的来源与可信度等级；"
            "另附国家统计局《2023年统计用区划和城乡划分代码》的县级名录基线。"
        ),
        used_for=["县级 GDP", "人均 GDP", "GDP 增速", "三次产业", "省与地级面板"],
    )

    def fetch(self, force: bool = False) -> None:
        self.download(DATA_URL, "data.js", force=force)

    def process(self) -> dict:
        text = (self.raw_dir / "data.js").read_text(encoding="utf-8")
        marker = "window.APP_DATA = "
        start = text.index(marker) + len(marker)
        doc, _end = json.JSONDecoder().raw_decode(text[start:])

        provinces = {}
        for p in doc.get("provinces") or []:
            provinces[p["name"]] = {
                "name": p["name"],
                "gdp2025": p.get("gdp2025"),
                "yearly": p.get("yearly") or {},
                "industry": p.get("industry") or {},
                "ind_yearly": p.get("indYearly") or {},
                "pop": p.get("pop"),
                "pc": p.get("pc"),
                "ready": p.get("ready"),
            }

        cities = {}
        for c in doc.get("cities") or []:
            cities[c["name"]] = {
                "name": c["name"],
                "prov": c.get("prov"),
                "gdp": c.get("gdp"),
                "growth": c.get("growth"),
                "growth_kind": c.get("growthKind"),
                "yearly": c.get("yearly") or {},
                "industry": c.get("industry") or {},
                "ind_yearly": c.get("indYearly") or {},
                "industry_year": c.get("industryYear"),
                "industry_src": c.get("industrySrc"),
                "pop": c.get("pop"),
                "pc": c.get("pc"),
                "rank": c.get("rank"),
                "region": c.get("region"),
                "tier": c.get("tier"),
                "role": c.get("role"),
                "src": c.get("src"),
                "note": c.get("note"),
            }

        counties = []
        for c in doc.get("counties") or []:
            counties.append({
                "name": c.get("name"),
                "city": c.get("city"),
                "prov": c.get("prov"),
                "year": c.get("year"),
                "gdp": c.get("gdp"),
                "growth": c.get("growth"),
                "growth_kind": c.get("growthKind"),
                "pc": c.get("pc"),
                "pop": c.get("pop"),
                "pri": c.get("pri"),
                "sec": c.get("sec"),
                "ter": c.get("ter"),
                "ind_year": c.get("indYear"),
                "cred": c.get("cred"),
                "cred_flags": c.get("credFlags") or [],
                "src": c.get("src"),
                "note": c.get("note"),
                "rank": c.get("rank"),
                "city_total": c.get("cityTotal"),
                "city_cover": c.get("cityCover"),
            })

        roster = []
        roster_meta = (doc.get("roster") or {}).get("meta") or {}
        for prov in (doc.get("roster") or {}).get("provinces") or []:
            for city in prov.get("cities") or []:
                for row in city.get("c") or []:
                    if len(row) < 8:
                        continue
                    roster.append({
                        "name": row[0],
                        "city": city.get("n"),
                        "prov": prov.get("n"),
                        "gdp": row[1],
                        "growth": row[2],
                        "pc": row[3],
                        "kind": ROSTER_KIND.get(row[4], "county"),
                        "year": row[5] or None,
                        "src": row[6] or None,
                        "cred": row[7] or None,
                    })

        meta = doc.get("meta") or {}
        return {
            "vintage": f"经济大观数据快照（构建于 {meta.get('built', '未知')}）",
            "meta": {k: v for k, v in meta.items() if not isinstance(v, (list, dict))},
            "roster_meta": {k: v for k, v in roster_meta.items() if not isinstance(v, (list, dict))},
            "provinces": provinces,
            "cities": cities,
            "counties": counties,
            "roster": roster,
            "_files": ["data.js"],
        }
