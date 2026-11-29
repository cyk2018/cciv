"""The game-concept → real-data mapping for the whole of China, in one place.

Every number the map shows is either a published figure (the 2020 census, the
GDP series, the national statistical panel) or a documented derivation whose
rule is quoted in the Almanac.  Missing data is null, never zero.

The central piece is the county table: 2 848 county-level divisions matched
across three independent sources by their six-digit administrative code (the
census) and by their name inside their province and prefecture (the GDP
series).
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from ..core.paths import ROOT
from ..core.store import load_interim

# The 20 industry keys the app expects, with the Chinese names used here.
# They are the census' own 国民经济行业分类 门类, minus 国际组织 and with
# 批发和零售业 split into 批发业 and 零售业.
INDUSTRIES = {
    "agriculture": "农、林、牧、渔业",
    "mining": "采矿业",
    "construction": "建筑业",
    "manufacturing": "制造业",
    "wholesale": "批发业",
    "retail": "零售业",
    "transportation": "交通运输、仓储和邮政业",
    "utilities": "电力、热力、燃气及水生产和供应业",
    "information": "信息传输、软件和信息技术服务业",
    "finance": "金融业",
    "real_estate": "房地产业",
    "professional": "科学研究和技术服务业",
    "management": "水利、环境和公共设施管理业",
    "admin": "租赁和商务服务业",
    "education": "教育",
    "health": "卫生和社会工作",
    "arts": "文化、体育和娱乐业",
    "accommodation": "住宿和餐饮业",
    "other": "居民服务、修理和其他服务业",
    "public_admin": "公共管理、社会保障和社会组织",
}

# The census' 20 industry groups → the app's 19 keys.
CENSUS_INDUSTRY_TO_APP = {
    "农林牧渔业": "agriculture",
    "采矿业": "mining",
    "制造业": "manufacturing",
    "电力热力燃气及水生产和供应业": "utilities",
    "建筑业": "construction",
    "交通运输仓储和邮政业": "transportation",
    "住宿和餐饮业": "accommodation",
    "信息传输软件和信息技术服务业": "information",
    "金融业": "finance",
    "房地产业": "real_estate",
    "租赁和商务服务业": "admin",
    "科学研究和技术服务业": "professional",
    "水利环境和公共设施管理业": "management",
    "居民服务修理和其服务业": "other",
    "教育": "education",
    "卫生和社会工作": "health",
    "文化体育和娱乐业": "arts",
    "公共管理社会保障和社会组织": "public_admin",
}

# 批发业's share of the 批发和零售业 employment, from the Fifth National
# Economic Census (2023): 2 993.3 万 of 5 325.7 万 workers are in 批发业.
WHOLESALE_SHARE = 2993.3 / 5325.7
WHOLESALE_SOURCE = (
    "国家统计局《第五次全国经济普查公报（第三号）——批发和零售业企业法人单位"
    "从业人员按行业中类分组》：批发业 2 993.3 万人、零售业 2 332.4 万人，"
    "合计 5 325.7 万人；本项目按此比例把普查的「批发和零售业」拆成批发业与零售业。"
)

YIELDS = [
    {
        "key": "food",
        "icon": "y-food",
        "emoji": "🌾",
        "label": "粮食",
        "color": "#7fbf3f",
        "unit": "workers",
        "industries": ["agriculture"],
        "description": "农、林、牧、渔业从业人员人数（第七次全国人口普查分县行业人口）。",
    },
    {
        "key": "production",
        "icon": "y-production",
        "emoji": "⚙️",
        "label": "产能",
        "color": "#d9823b",
        "unit": "workers",
        "industries": ["manufacturing", "construction", "mining"],
        "description": "第二产业从业人员人数（制造业、建筑业、采矿业）。",
    },
    {
        "key": "gold",
        "icon": "y-gold",
        "emoji": "💰",
        "label": "财富",
        "color": "#c9a45c",
        "unit": "usd",
        "industries": [],
        "description": "地区生产总值（当年价格，人民币），即地图上的「金币」。",
    },
    {
        "key": "science",
        "icon": "y-science",
        "emoji": "🔬",
        "label": "科技",
        "color": "#5aa9e6",
        "unit": "workers",
        "industries": ["professional", "information"],
        "description": "科学研究和技术服务业、信息传输软件和信息技术服务业从业人员人数。",
    },
    {
        "key": "culture",
        "icon": "y-culture",
        "emoji": "🎭",
        "label": "文教",
        "color": "#b07fd4",
        "unit": "workers",
        "industries": ["arts", "education"],
        "description": "文化体育娱乐业与教育从业人员人数。",
    },
]

# The published rule the employment split follows, quoted in the Almanac.
JOB_RULE = (
    "县级就业人数取自第七次全国人口普查（2020）的分县行业表。该表的「十五岁以上人口」"
    "「各种职业人口总计」「各种行业人口总计」以及二十个行业门类、七个职业大类，都是 10% "
    "住户抽样得到的长表人数，不是人口数；本项目按每一行自己的实际抽样率把它们放大到"
    "全人口口径：放大系数 = 本县短表十五岁及以上常住人口 ÷ 本县长表抽样十五岁及以上人数。"
    "该系数的中位数是 10.3，与长表 10% 的设计抽样率一致；抽样人数不足 300 人的县改用"
    "所在省的实际抽样率。全国按同一规则还原的就业人口约 6.50 亿，与普查全国行按设计"
    "抽样率 10% 直接还原的 6.56 亿相差约 1%。在放大之后："
    "①普查的二十个行业门类直接对应地图上的十九个行业键；"
    "②「批发和零售业」按《第五次全国经济普查公报》公布的批发业、零售业从业人员结构拆分；"
    "③「国际组织」人数极少，未单列，其人数并入「居民服务、修理和其他服务业」；"
    "④从业人员只覆盖十五岁及以上人口，因此县级「就业人数」严格说是十五岁及以上就业人口。"
)

# 长表抽样人数低于这个数时，本行的抽样率本身就不稳定，改用所在省的实际抽样率。
MIN_SAMPLE_15PLUS = 300

# 省级行政区简称：DataV 的全称 → 统计口径的简称。
_PROVINCE_ETHNIC = ("维吾尔", "壮族", "回族", "特别行政区", "自治区", "省", "市")


def short_province(name: str) -> str:
    """"广西壮族自治区" → "广西"; "北京市" → "北京"."""
    n = name
    for suf in ("特别行政区",):
        if n.endswith(suf):
            return n[: -len(suf)]
    for ethnic in ("维吾尔", "壮族", "回族"):
        if ethnic in n:
            n = n.replace(ethnic, "")
    for suf in ("自治区", "省", "市"):
        if n.endswith(suf):
            n = n[: -len(suf)]
            break
    return n


# 地级行政区的简称（统计口径）。多数是去掉「市」「地区」或取自治州名前两字，
# 少数有专门写法。
# 国家统计局的写法：自治州一律写作「×州」，盟写作「×盟」；下面是少数另有
# 通行简称的。
_CITY_ALIASES = {
    "巴音郭楞蒙古自治州": "巴州",
    "博尔塔拉蒙古自治州": "博州",
    "克孜勒苏柯尔克孜自治州": "克州",
    "西双版纳傣族自治州": "西双版纳",
    "神农架林区": "神农架",
    "长白山保护开发示范区": "长白山",
}
for _full, _short in {
    "大理白族自治州": "大理州",
    "恩施土家族苗族自治州": "恩施州",
    "海南藏族自治州": "海南州",
    "临夏回族自治州": "临夏州",
    "伊犁哈萨克自治州": "伊犁州",
    "凉山彝族自治州": "凉山州",
    "延边朝鲜族自治州": "延边州",
    "德宏傣族景颇族自治州": "德宏州",
    "怒江傈僳族自治州": "怒江州",
    "文山壮族苗族自治州": "文山州",
    "昌吉回族自治州": "昌吉州",
    "果洛藏族自治州": "果洛州",
    "楚雄彝族自治州": "楚雄州",
    "海北藏族自治州": "海北州",
    "海西蒙古族藏族自治州": "海西州",
    "湘西土家族苗族自治州": "湘西州",
    "玉树藏族自治州": "玉树州",
    "甘南藏族自治州": "甘南州",
    "甘孜藏族自治州": "甘孜州",
    "红河哈尼族彝族自治州": "红河州",
    "迪庆藏族自治州": "迪庆州",
    "阿坝藏族羌族自治州": "阿坝州",
    "黄南藏族自治州": "黄南州",
    "黔东南苗族侗族自治州": "黔东南州",
    "黔南布依族苗族自治州": "黔南州",
    "黔西南布依族苗族自治州": "黔西州",
}.items():
    _CITY_ALIASES.setdefault(_full, _short)


def short_city(name: str) -> str:
    """"苏州市" → "苏州"; "阿坝藏族羌族自治州" → "阿坝州"."""
    if name in _CITY_ALIASES:
        return _CITY_ALIASES[name]
    for suf in ("特别行政区",):
        if name.endswith(suf):
            return name[: -len(suf)]
    if name.endswith("自治州"):
        return name[:2]
    if name.endswith("地区"):
        return name[: -len("地区")]
    if name.endswith("市"):
        return name[: -len("市")]
    return name


# The GDP data source groups its county rows under the prefecture name with
# only the administrative suffix removed ("大理白族自治州" → "大理白族").
_SITE_CITY_STRIP = ("自治州", "地区", "盟", "林区", "保护区", "开发区", "示范区", "市")


def site_city(name: str) -> str:
    """The prefecture label the GDP source uses for its county rows."""
    for suf in _SITE_CITY_STRIP:
        if name.endswith(suf) and len(name) > len(suf):
            return name[: -len(suf)]
    return name


# 县级单位名的归一化（用于与 GDP 数据源对齐）。
_COUNTY_STRIP = ("特别行政区", "自治县", "自治旗", "林区", "区", "县", "旗", "市")


def norm_county(name: str) -> str:
    """A key for matching county names across sources."""
    n = name
    for suf in _COUNTY_STRIP:
        if n.endswith(suf) and len(n) > len(suf):
            n = n[: -len(suf)]
            break
    return n


# 分县普查表用的是 2020 年的「统计用区划代码」，DataV 用的是民政部现行的
# 行政区划代码，两者在改名时往往同步、在改代码时则对不上。这里先按代码找，
# 名字对不上时再按「省 + 地级区 + 去后缀的县名」找一次。
_CENSUS_STRIP = ("特别行政区", "自治县", "自治旗", "林区", "区", "县", "旗", "市")


def base_county(name: str) -> str:
    """A county name without its administrative suffix ("海门区" → "海门")."""
    n = (name or "").strip()
    for suf in _CENSUS_STRIP:
        if n.endswith(suf) and len(n) > len(suf):
            return n[: -len(suf)]
    return n


def _census_index(census: dict) -> dict:
    """Name-based ways into the census' county table."""
    by_name: dict[tuple, list] = {}
    by_province: dict[tuple, list] = {}
    for row in (census.get("counties") or {}).values():
        name = row.get("name") or ""
        by_name.setdefault((row.get("province"), row.get("city"), base_county(name)), []).append(row)
        by_province.setdefault((row.get("province"), base_county(name)), []).append(row)
    return {"by_name": by_name, "by_province": by_province}


def _census_row(census: dict, index: dict, code: str, prov_name: str,
                pref_name: str, name: str) -> dict:
    """The census row of one county, matched by code first and by name second.

    The code is usually right even when the division was renamed (芜湖县 became
    湾沚区, 沙县 became 沙县区).  It is wrong where the census' statistical code
    was reused by another division — 孟津区 and 吉利区 both sit under 410306 —
    and there the name decides.
    """
    row = (census.get("counties") or {}).get(code) or (census.get("prefectures") or {}).get(code)
    if row is not None and base_county(row.get("name") or "") != base_county(name):
        alternatives = index["by_name"].get((prov_name, pref_name, base_county(name))) or []
        alternatives = [r for r in alternatives if base_county(r.get("name") or "") == base_county(name)]
        if len(alternatives) == 1:
            return alternatives[0]
    if row is not None:
        return row
    hits = index["by_name"].get((prov_name, pref_name, base_county(name))) or []
    hits = [r for r in hits if base_county(r.get("name") or "") == base_county(name)]
    if len(hits) == 1:
        return hits[0]
    hits = index["by_province"].get((prov_name, base_county(name))) or []
    hits = [r for r in hits if base_county(r.get("name") or "") == base_county(name)]
    if len(hits) == 1:
        return hits[0]
    return {}


# 三沙市的 2020 年普查只发布了市级一行：西沙区（含永兴岛等驻点）是三沙市的
# 市辖区，南沙区无常住人口、普查也未单列。因此西沙区承担三沙市的普查数。
CENSUS_PREFECTURE_ROWS = {"460301": "460300"}


def research_dir() -> Path:
    return ROOT / "data" / "research"


def load_research(name: str) -> dict:
    path = research_dir() / f"{name}.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def yields_from_jobs(jobs: dict, gdp):
    """The five map yields from a jobs breakdown and a GDP figure."""
    def total(*keys):
        return int(round(sum(jobs.get(k, 0) for k in keys))) if jobs else 0

    return {
        "food": total("agriculture"),
        "production": total("manufacturing", "construction", "mining"),
        "gold": gdp,
        "science": total("professional", "information"),
        "culture": total("arts", "education"),
    }


def long_form_scale(row: dict, province_row: dict | None = None):
    """The factor that restores one census row's long-form sample to population level.

    第七普的短表给了真实的十五岁及以上人口，长表给了同一批人的抽样人数，两者之比
    就是该行实际的抽样率。长表抽样人数太少的县，这个比值本身就不稳定，改用所在省
    的实际抽样率。
    """
    row = row or {}
    scale = row.get("long_form_scale")
    sample = row.get("sample_15plus") or 0
    if scale and sample >= MIN_SAMPLE_15PLUS:
        return scale
    return (province_row or {}).get("long_form_scale")


def jobs_from_census(row: dict, scale: float | None = None) -> dict:
    """One census row's long-form industry sample → population-level employment.

    The census' 20 industry groups become the app's 19 industry keys, and the
    row's sample counts are first restored to population level with the row's
    sampling factor (see long_form_scale).

    批发和零售业 is split with the Fifth National Economic Census shares;
    国际组织 is folded into 居民服务、修理和其他服务业.
    """
    row = row or {}
    if scale is None:
        scale = row.get("long_form_scale")
    industries = row.get("industries_sample") or {}
    if not industries or not scale:
        return {}
    jobs = {k: 0 for k in INDUSTRIES}
    for census_name, raw in industries.items():
        value = int(round(int(raw or 0) * scale))
        key = CENSUS_INDUSTRY_TO_APP.get(census_name)
        if key:
            jobs[key] += value
        elif census_name == "批发和零售业":
            wholesale = int(round(value * WHOLESALE_SHARE))
            jobs["wholesale"] += wholesale
            jobs["retail"] += value - wholesale
        elif census_name == "国际组织":
            jobs["other"] += value
    return jobs


GROWTH_YEARS = (2010, 2020)


def population_growth(row: dict) -> dict:
    """The 2010→2020 change on one boundary basis.

    The companion 2010-2020 table re-counts both ends of the decade after the
    same boundary edits (a district split off after 2010 gets its parent's
    earlier share, a merged district gets both), so its two counts must be
    paired with each other.  Mixing its 2010 count with the published 2020
    census total silently produces fake booms: 金州区 would read +212 %
    instead of +85 %.  The published 2020 count is used only when the table
    has no 2020 row for that division.

    Returns the rate, the two ends actually used, and which basis they are on;
    `population` in the UI stays the published census figure regardless.
    """
    row = row or {}
    pop_2010 = row.get("pop_2010")
    published = row.get("population")
    paired = row.get("pop_2020_csv")
    base = paired or published
    if not pop_2010 or not base:
        return {"growth": None, "growth_years": None, "growth_basis": None,
                "growth_base_2020": None, "growth_pop_2010": pop_2010}
    return {
        "growth": round(base / pop_2010 - 1, 4),
        "growth_years": list(GROWTH_YEARS),
        "growth_basis": "boundary_adjusted" if paired else "published",
        "growth_base_2020": base,
        "growth_pop_2010": pop_2010,
    }


def _gdp_index(gdp_interim: dict) -> dict:
    """(province, city, county) -> GDP row.

    Two structures are merged: the county table (rich: growth, per-capita GDP,
    credibility) and the 名录基线 roster (complete: every county of the 2023
    statistical division list, including the ones the county table omits).
    """
    merged: dict[tuple, dict] = {}

    def put(row: dict) -> None:
        key = (row.get("prov"), row.get("city"), row.get("name"))
        if not all(key):
            return
        cur = merged.setdefault(key, {})
        for k, v in row.items():
            if v is not None and cur.get(k) is None:
                cur[k] = v

    for row in gdp_interim.get("counties") or []:
        put(row)
    for row in gdp_interim.get("roster") or []:
        put(row)

    exact = {}
    loose = {}
    by_province: dict[str, list] = {}
    for key, row in merged.items():
        prov, city, name = key
        exact.setdefault(key, row)
        loose.setdefault((prov, city, norm_county(name)), row)
        by_province.setdefault(prov, []).append(row)
    return {"exact": exact, "loose": loose, "province": by_province}


def _match_gdp(gdp_index: dict, prov_short: str, pref_name: str, name: str):
    """Find the GDP row of a county: by prefecture first, then by province."""
    exact = gdp_index["exact"]
    loose = gdp_index["loose"]
    city = site_city(pref_name)
    row = exact.get((prov_short, city, name))
    if row is not None:
        return row
    row = loose.get((prov_short, city, norm_county(name)))
    if row is not None:
        return row
    # 省级直辖县级单位在 GDP 数据源里归在「省直辖县级行政区划」下，
    # 所以退回省内按名字唯一匹配。
    candidates = gdp_index["province"].get(prov_short) or []
    hits = [r for r in candidates if r.get("name") == name]
    if len(hits) == 1:
        return hits[0]
    hits = [r for r in candidates if norm_county(r.get("name") or "") == norm_county(name)]
    if len(hits) == 1:
        return hits[0]
    return None


def county_table() -> dict:
    """Every county-level division with its census, GDP and administrative data.

    Keys are the six-digit administrative codes; the values are the merged rows
    every builder reads.
    """
    bounds = load_interim("datav_boundaries_cn")
    census = load_interim("census_county_2020")
    gdp = load_interim("county_gdp")
    panel = load_interim("nbs_province_panel")

    gdp_index = _gdp_index(gdp)
    census_index = _census_index(census)
    gdp_cities = gdp.get("cities") or {}
    gdp_provinces = gdp.get("provinces") or {}

    rows = {}
    unmatched_gdp = []
    for code, feat in sorted(bounds["counties"].items()):
        prov_code = feat["province"]
        prov_name = bounds["provinces"][prov_code]["name"]
        pref_code = feat["prefecture"]
        pref_feat = bounds["prefectures"].get(pref_code)
        pref_name = pref_feat["name"] if pref_feat else prov_name
        is_municipality = prov_code in ("110000", "120000", "310000", "500000")

        # 地级市本身即县级单位时（东莞、中山、儋州、嘉峪关…），普查表里它是市级行。
        c = _census_row(census, census_index, code, prov_name, pref_name, feat["name"])
        if not c:
            pref_row = CENSUS_PREFECTURE_ROWS.get(code)
            if pref_row:
                c = (census.get("prefectures") or {}).get(pref_row) or {}
        pop = c.get("population")

        gdp_row = _match_gdp(gdp_index, short_province(prov_name), pref_name, feat["name"])
        if gdp_row is None:
            unmatched_gdp.append((code, feat["name"], pref_name))

        scale = long_form_scale(c, census.get("provinces", {}).get(prov_code))
        jobs = jobs_from_census(c, scale)
        employed = sum(jobs.values()) or None

        gdp_yi = gdp_row.get("gdp") if gdp_row else None
        gdp_year = gdp_row.get("year") if gdp_row else None
        gdp_value = int(round(gdp_yi * 1e8)) if gdp_yi else None

        pop_2010 = c.get("pop_2010")
        pop_2020_csv = c.get("pop_2020_csv")
        change = population_growth(c)
        growth = change["growth"]

        row = {
            "code": code,
            "name": feat["name"],
            "province": prov_code,
            "province_name": prov_name,
            "province_short": short_province(prov_name),
            "prefecture": pref_code,
            "prefecture_name": pref_name,
            "prefecture_short": short_city(pref_name),
            "municipality": is_municipality,
            "center": feat.get("center"),
            "population": pop,
            "population_year": 2020 if pop else None,
            "pop_2010": pop_2010,
            "pop_2020_csv": pop_2020_csv,
            "growth": growth,
            "growth_basis": change["growth_basis"],
            "growth_years": change["growth_years"],
            "growth_base_2020": change["growth_base_2020"],
            "urban": c.get("urban"),
            "rural": c.get("rural"),
            "urban_rate": c.get("urban_rate"),
            "male": c.get("male"),
            "female": c.get("female"),
            "sex_ratio": c.get("sex_ratio"),
            "households": c.get("households"),
            "household_size": c.get("household_size"),
            "share_014": c.get("share_014"),
            "share_1564": c.get("share_1564"),
            "share_65": c.get("share_65"),
            "avg_years_education": c.get("avg_years_education"),
            "illiterate_rate": c.get("illiterate_rate"),
            "education": c.get("education") or {},
            "age": c.get("age") or {},
            "occupations": c.get("occupations_sample") or {},
            "industries_census": c.get("industries_sample") or {},
            "pop_15plus": c.get("pop_15plus"),
            "sample_15plus": c.get("sample_15plus"),
            "long_form_scale": scale,
            "long_form_rate": c.get("long_form_rate"),
            "housing": c.get("housing") or {},
            "floor_area_per_capita": c.get("floor_area_per_capita"),
            "migrant_out_of_province": c.get("migrant_out_of_province"),
            "jobs": jobs,
            "employed": employed,
            "gdp": gdp_value,
            "gdp_year": gdp_year,
            "gdp_yi": gdp_yi,
            "gdp_growth": gdp_row.get("growth") if gdp_row else None,
            "gdp_per_capita": int(gdp_value / pop) if (gdp_value and pop) else None,
            "gdp_pc_10k": gdp_row.get("pc") if gdp_row else None,
            "gdp_cred": gdp_row.get("cred") if gdp_row else None,
            "gdp_src": gdp_row.get("src") if gdp_row else None,
            "gdp_note": gdp_row.get("note") if gdp_row else None,
            "gdp_pri": gdp_row.get("pri") if gdp_row else None,
            "gdp_sec": gdp_row.get("sec") if gdp_row else None,
            "gdp_ter": gdp_row.get("ter") if gdp_row else None,
        }
        row["yields"] = yields_from_jobs(jobs, gdp_value)
        rows[code] = row

    if unmatched_gdp:
        print(f"    ! {len(unmatched_gdp)} counties have no GDP row "
              f"(first: {unmatched_gdp[:5]})")

    return {
        "counties": rows,
        "bounds": bounds,
        "census": census,
        "gdp": gdp,
        "panel": panel,
        "gdp_cities": gdp_cities,
        "gdp_provinces": gdp_provinces,
    }


_MIX_CACHE = {}


def national_industry_mix() -> dict:
    """The nation's industry structure, from the census' own employment counts.

    The secondary sector is split into mining / manufacturing / construction and
    the tertiary sector into the sixteen service industries, both by their share
    of that sector's employment.  This is what splits a place's published
    three-sector value added across the app's 19 industry keys.
    """
    if "mix" in _MIX_CACHE:
        return _MIX_CACHE["mix"]
    census = load_interim("census_county_2020")
    totals = Counter()
    for row in census["counties"].values():
        for name, value in (row.get("industries_sample") or {}).items():
            key = CENSUS_INDUSTRY_TO_APP.get(name)
            if key:
                totals[key] += int(value or 0)
    secondary = {k: totals.get(k, 0) for k in ("mining", "manufacturing", "construction")}
    sec_total = sum(secondary.values()) or 1
    tertiary_keys = [k for k in INDUSTRIES if k not in ("agriculture", "mining", "manufacturing", "construction")]
    tertiary = {k: totals.get(k, 0) for k in tertiary_keys}
    ter_total = sum(tertiary.values()) or 1
    mix = {
        "secondary": {k: v / sec_total for k, v in secondary.items()},
        "tertiary": {k: v / ter_total for k, v in tertiary.items()},
        "secondary_employment": dict(secondary),
        "tertiary_employment": dict(tertiary),
    }
    _MIX_CACHE["mix"] = mix
    return mix


def split_gdp_by_industry(gdp, pri, sec, ter) -> dict | None:
    """Split a place's three-sector value added across the app's 19 industry keys.

    One industry value added is published per sector, so the split inside the
    secondary and tertiary sectors follows the nation's own industry structure
    (see national_industry_mix).  The result is a documented allocation, not a
    published figure, and the caller marks it as estimated.
    """
    if not gdp:
        return None
    mix = national_industry_mix()
    out = {}
    if pri is not None:
        out["agriculture"] = pri
    if sec is not None:
        for k, share in mix["secondary"].items():
            out[k] = sec * share
    if ter is not None:
        for k, share in mix["tertiary"].items():
            out[k] = ter * share
    if not out:
        return None
    total = sum(out.values())
    if not total:
        return None
    scale = gdp / total
    return {k: int(round(v * scale)) for k, v in out.items() if v}


_AREA_CACHE = {}


def county_areas() -> dict:
    """{county code: area in km²}, measured on the map projection."""
    if "areas" in _AREA_CACHE:
        return _AREA_CACHE["areas"]
    from .cn_geo import projection, world

    bounds = load_interim("datav_boundaries_cn")
    w = world()
    proj = projection(w)
    out = {}
    for code, feat in bounds["counties"].items():
        total = 0.0
        for ring in feat["rings"]:
            pts = [proj(float(a), float(b)) for a, b in ring]
            if len(pts) < 3:
                continue
            acc = 0.0
            for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
                acc += x1 * y2 - x2 * y1
            total += abs(acc) / 2.0
        out[code] = total or None
    _AREA_CACHE["areas"] = out
    return out
