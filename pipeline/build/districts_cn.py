"""districts.json — industry specialisation of every county of China, as strategy-game districts.

The census publishes no establishment-level employment table, so the specialisation is computed from
the industry jobs this project derives for every county-level division (cities.json `jobs`, see
cn_common.JOB_RULE).  The location quotient compares a county's share of jobs in a district's
industries with the same share for the whole country.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..core.paths import WEB_DATA
from ..core.store import write_web
from . import cn_common
from .cn_geo import grid, world

REQUIRES = ["_world", "cities.json", "infrastructure.json"]
PRODUCES = ["districts.json"]

MIN_LQ = 1.25
MIN_JOBS = 3000
MIN_SHARE = 0.01
SPECIALTY_LQ = 3.0
SPECIALTY_JOBS = 1500
SPECIALTY_SHARE = 0.004
MAX_PER_CITY = 5
TOP_INDUSTRIES = 8
BADGE_LQ = 4.0
BADGE_SHARE = 0.03

IDS = ["campus", "commercial_hub", "industrial_zone", "harbor", "theater_square",
       "entertainment_complex", "aerodrome", "government_plaza", "encampment", "aqueduct"]

# 省级行政中心的市辖区：用于给「省会 / 首都」的城市类型加标注。
# 只用省会和直辖市的政府驻地市辖区，找不到就跳过，不影响其他街区。
CAPITAL_SEATS = {
    "北京市": "东城区", "天津市": "和平区", "上海市": "黄浦区", "重庆市": "渝中区",
    "河北省": "长安区", "山西省": "杏花岭区", "内蒙古自治区": "回民区", "辽宁省": "和平区",
    "吉林省": "南关区", "黑龙江省": "道里区", "江苏省": "秦淮区", "浙江省": "上城区",
    "安徽省": "蜀山区", "福建省": "鼓楼区", "江西省": "东湖区", "山东省": "历下区",
    "河南省": "金水区", "湖北省": "江岸区", "湖南省": "芙蓉区", "广东省": "越秀区",
    "广西壮族自治区": "青秀区", "海南省": "龙华区", "四川省": "锦江区", "贵州省": "南明区",
    "云南省": "五华区", "西藏自治区": "城关区", "陕西省": "新城区", "甘肃省": "城关区",
    "青海省": "城东区", "宁夏回族自治区": "兴庆区", "新疆维吾尔自治区": "天山区",
    "香港特别行政区": "中西区", "澳门特别行政区": "花地玛堂区",
}

RULE_TEXT = (
    "中国不发布分行业建制单位的逐县就业表，因此街区按本项目为每个县级单位还原的行业就业人数计算"
    "（推导规则见 Almanac 的就业说明）。区位商 = 该县级单位在街区各行业中的就业占比 ÷ 全国同一占比。"
    f"当街区的区位商不低于 {MIN_LQ:g} 且就业不少于 {MIN_JOBS:,} 人或占本市就业的 {MIN_SHARE:.0%} 以上时入选；"
    f"或者当街区列出的某一专长行业的区位商不低于 {SPECIALTY_LQ:g}、就业不少于 {SPECIALTY_JOBS:,} 人"
    f"（或占 {SPECIALTY_SHARE:.1%}）时，以该专长入选。街区按「超出全国常规水平的就业人数」排序"
    f"（就业 − 就业 ÷ 区位商），每个城市最多 {MAX_PER_CITY} 个。港口街区还要求本市有港口或与海湖水面相邻；"
    "空港街区要求本市范围内有民航机场。城市类型取自最强的街区；若某个街区区位商不低于 "
    f"{BADGE_LQ:g} 且占本市就业 {BADGE_SHARE:.0%} 以上，则取其中最强的那个。没有街区达标即「多元化」。"
)


def _district(id, name, color, industries, sub, badge, labels, description, caveat=None):
    return {
        "id": id, "name": name, "icon": "d-" + id.replace("_", "-"), "color": color,
        "naics": list(industries), "own": [1],
        "sub": sub,
        "badge": {"id": badge[0], "label": badge[1], "labels": labels},
        "description": description, "caveat": caveat,
    }


CATALOG = [
    _district("campus", "科教园区", "#4a7bd0", ["professional", "information", "education"],
              {"professional": "科研机构", "information": "软件与信息服务", "education": "高等学校"},
              ("scientific", "知识之城"),
              {"professional": "科研之城", "information": "科技之城", "education": "大学城"},
              "科学研究、软件与信息服务、高等教育：实验室、高校与信息企业集中的城区。"),
    _district("commercial_hub", "金融商务区", "#d0a23a", ["finance", "real_estate", "admin"],
              {"finance": "金融业", "real_estate": "房地产业", "admin": "商务服务"},
              ("commercial", "金融之城"),
              {"finance": "金融中心", "real_estate": "置业之城", "admin": "商务之城"},
              "银行、证券、保险、房地产与商务服务：城市的经济指挥中枢。"),
    _district("industrial_zone", "工业园区", "#c2643a", ["manufacturing", "mining"],
              {"manufacturing": "制造业", "mining": "采矿业"},
              ("industrial", "工业重镇"),
              {"manufacturing": "制造之城", "mining": "矿业之城"},
              "制造业与采矿业：从电子信息、装备制造到钢铁、有色与能源的工厂与矿山。"),
    _district("harbor", "港口区", "#3f7fa8", ["transportation"],
              {"transportation": "水上运输"},
              ("maritime", "港口城市"),
              {"transportation": "港口城市"},
              "沿海与沿江的水运枢纽：北方海港、长江与珠江口内河港，以及运河沿线码头。",
              "只有本市有港口或与海、湖水面相邻时才会出现。"),
    _district("theater_square", "文创街区", "#a05ab8", ["arts", "information"],
              {"arts": "文化体育娱乐", "information": "数字内容"},
              ("cultural", "文创之城"),
              {"arts": "艺术之城", "information": "数字文创之城"},
              "文化、体育、娱乐与数字内容：剧院、博物馆、影视与游戏企业。"),
    _district("entertainment_complex", "休闲度假区", "#d0703a", ["accommodation", "retail", "arts"],
              {"accommodation": "住宿餐饮", "arts": "娱乐", "retail": "零售"},
              ("entertainment", "度假之城"),
              {"accommodation": "度假之城", "arts": "游乐之城", "retail": "消费之城"},
              "住宿餐饮、零售与娱乐：围绕景区与城市商圈的休闲消费。"),
    _district("aerodrome", "空港经济区", "#7f8fa6", ["transportation", "wholesale"],
              {"transportation": "航空运输", "wholesale": "批发贸易"},
              ("aviation", "航空枢纽"),
              {"transportation": "航空之城", "wholesale": "商贸之城"},
              "航空运输与围绕机场的批发、物流与临空产业。",
              "只有本市范围内有民航机场时才会出现。"),
    _district("government_plaza", "政务中心", "#6a7a8a", ["public_admin", "management"],
              {"public_admin": "公共管理", "management": "公共事务"},
              ("governmental", "政务之城"),
              {"public_admin": "省会/直辖市驻地", "management": "政务之城"},
              "公共管理与社会组织：省、市、县各级政府的行政中心。"),
    _district("encampment", "驻军地", "#8a4a3a", [], {}, ("militaristic", "军事城镇"),
              {"": "驻军地"},
              "军事设施与驻军：由 military.json 补充，不参与就业区位商排序。"),
    _district("aqueduct", "能源基地", "#3fa7d6", ["utilities"],
              {"utilities": "电力生产与供应"},
              ("utility", "能源之城"),
              {"utilities": "能源之城"},
              "电力、热力、燃气与水生产供应：火电基地、水电站与新能源大省。"),
]


def _water_cities(w, cities):
    """Cities whose footprint touches sea or lake water."""
    out = set()
    owner = w["owner"]
    for c in cities:
        for cell in c.get("footprint") or []:
            for nb in (cell - 1, cell + 1, cell - w["grid"]["cols"], cell + w["grid"]["cols"]):
                if 0 <= nb < len(owner) and owner[nb] == -1:
                    out.add(c["id"])
                    break
            if c["id"] in out:
                break
    return out


def _infrastructure():
    """{county code: {"ports": n, "airports": n}} from infrastructure.json."""
    out = {}
    path = WEB_DATA / "infrastructure.json"
    if not path.exists():
        return out
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return out
    for key in ("ports", "airports"):
        for item in doc.get(key) or []:
            county = item.get("county")
            if not county:
                continue
            row = out.setdefault(county, {"ports": 0, "airports": 0})
            row[key] += 1
    return out


def build() -> None:
    w = world()
    cities = json.loads((WEB_DATA / "cities.json").read_text(encoding="utf-8"))
    industries = dict(cn_common.INDUSTRIES)
    nation = {k: 0 for k in industries}
    for c in cities:
        for k, v in (c.get("jobs") or {}).items():
            if k in nation:
                nation[k] += int(v or 0)
    nat_total = sum(nation.values()) or 1
    nat_share = {k: nation[k] / nat_total for k in industries}

    def lq(emp_in, emp_total, keys):
        if not emp_total or not keys:
            return None
        share = emp_in / emp_total
        base = sum(nat_share.get(k, 0) for k in keys)
        return (share / base) if base else None

    water = _water_cities(w, cities)
    infra = _infrastructure()
    seats = {}
    for city in cities:
        prov = (city.get("states") or [""])[0]
        want = CAPITAL_SEATS.get(prov)
        if want and city.get("name") == want:
            seats[city["id"]] = prov
    catalog = CATALOG
    out_cities = {}
    out_counties = {}

    for c in cities:
        jobs = {k: int(v or 0) for k, v in (c.get("jobs") or {}).items()}
        total = sum(jobs.values())
        if total <= 0:
            out_cities[c["id"]] = None
            continue
        top = []
        for key in industries:
            emp = jobs.get(key, 0)
            if emp < max(300, total * 0.004):
                continue
            v = lq(emp, total, [key])
            if v is None:
                continue
            top.append({"naics": key, "emp": emp, "lq": round(v, 2), "avg_pay": None,
                        "oty_pct": None, "suppressed": 0, "lower_bound": False})
        top.sort(key=lambda r: -r["lq"])

        dists = []
        for d in catalog:
            keys = d["naics"]
            if not keys:
                continue
            if d["id"] == "harbor" and c["id"] not in water and not infra.get(c["id"], {}).get("ports"):
                continue
            if d["id"] == "aerodrome" and not infra.get(c["id"], {}).get("airports"):
                continue
            emp = sum(jobs.get(k, 0) for k in keys)
            if emp <= 0:
                continue
            v = lq(emp, total, keys)
            if v is None:
                continue
            share = emp / total
            # strongest speciality inside the district
            sub = sub_lq = sub_emp = None
            for sk in d["sub"]:
                se = jobs.get(sk, 0)
                if se <= 0:
                    continue
                sv = lq(se, total, [sk])
                if sv is None:
                    continue
                if sub_lq is None or sv > sub_lq:
                    sub, sub_lq, sub_emp = sk, sv, se
            broad = v >= MIN_LQ and (emp >= MIN_JOBS or share >= MIN_SHARE)
            spec = bool(sub and sub_lq and sub_lq >= SPECIALTY_LQ and sub_emp and
                        (sub_emp >= SPECIALTY_JOBS or sub_emp / total >= SPECIALTY_SHARE) and emp >= MIN_JOBS / 2)
            if not (broad or spec):
                continue
            strength = max(emp - emp / v if v else 0,
                           (sub_emp - sub_emp / sub_lq) if (sub_emp and sub_lq) else 0)
            dists.append({
                "id": d["id"], "lq": round(v, 2), "emp": emp, "share": round(share, 4),
                "avg_pay": None,
                "sub": sub, "sub_lq": round(sub_lq, 2) if sub_lq else None,
                "sub_emp": sub_emp, "sub_lower_bound": False,
                "via": "broad" if broad else "specialty",
                "strength": int(round(strength)), "suppressed": 0, "lower_bound": False,
            })
        dists.sort(key=lambda x: -x["strength"])
        dists = dists[:MAX_PER_CITY]

        badge = None
        if dists:
            strong = [x for x in dists if x["lq"] >= BADGE_LQ and x["share"] >= BADGE_SHARE]
            pick = (strong or dists)[0]
            d = next(x for x in catalog if x["id"] == pick["id"])
            label = d["badge"]["label"]
            basis = None
            if pick["sub"] and pick["sub_lq"] and pick["sub_lq"] >= SPECIALTY_LQ:
                label = d["badge"]["labels"].get(pick["sub"], label)
                basis = "specialty"
            if d["id"] == "government_plaza" and c["id"] in seats:
                prov = seats[c["id"]]
                label = "首都" if prov in ("北京市", "上海市", "天津市", "重庆市") else "省会"
            sub_name = d["sub"].get(pick["sub"], "") if pick["sub"] else ""
            text = (f"{sub_name or d['name']}：占本市就业的 {pick['share'] * 100:.1f}%，"
                    f"为全国同一行业占比的 {pick['lq']:.1f} 倍")
            badge = {"id": d["badge"]["id"], "label": label, "district": d["id"],
                     "basis": basis or "jobs", "text": text}

        row = {
            "emp": total,
            "avg_pay": None,
            "counties": [1, 1],
            "top": top[:TOP_INDUSTRIES],
            "districts": dists,
            "badge": badge,
        }
        out_cities[c["id"]] = row
        out_counties[c["id"]] = {"emp": total,
                                 "districts": [[d["id"], d["lq"], d["emp"]] for d in dists]}

    industries_out = {k: {"title": v, "emp": nation[k]} for k, v in industries.items()}

    doc = {
        "version": 1,
        "vintage": "第七次全国人口普查（2020）分县行业就业；行业就业按公开规则推导",
        "year": 2020,
        "sources": ["census_county_2020", "datav_boundaries_cn"],
        "rule": {
            "min_lq": MIN_LQ, "min_jobs": MIN_JOBS, "min_share": MIN_SHARE,
            "specialty_lq": SPECIALTY_LQ, "specialty_jobs": SPECIALTY_JOBS,
            "specialty_share": SPECIALTY_SHARE, "max_per_city": MAX_PER_CITY,
            "harbor_needs_water": True, "badge_lq": BADGE_LQ, "badge_share": BADGE_SHARE,
            "college_share": None, "text": RULE_TEXT,
            "county_note": "县级沿用同一规则；港口街区不设水面检验，但本市有港口时优先入选。",
        },
        "catalog": catalog,
        "industries": industries_out,
        "national": {"emp": nat_total, "avg_pay": None},
        "cities": out_cities,
        "counties": out_counties,
    }
    write_web("districts.json", doc)
    n_badge = sum(1 for r in out_cities.values() if r and r["badge"])
    print(f"    districts: {len(out_cities)} counties, {n_badge} with a city type, "
          f"{sum(len(r['districts']) for r in out_cities.values() if r)} districts")


def check(web_dir: Path) -> list:
    web_dir = Path(web_dir)
    p = web_dir / "districts.json"
    if not p.exists():
        return [("NOTE", "districts.json: missing (optional, skipped)")]
    out = []
    bad = lambda m: out.append(("FAIL", "districts.json: " + m))  # noqa: E731
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as exc:
        return [("FAIL", "districts.json: invalid JSON (%s)" % exc)]
    for k in ("version", "vintage", "year", "sources", "rule", "catalog", "industries", "national", "cities", "counties"):
        if k not in doc:
            bad("missing key %r" % k)
    if out:
        return out
    ids = [d.get("id") for d in doc["catalog"]]
    if ids != IDS:
        bad("catalog ids %s != %s" % (ids, IDS))
    cities_path = web_dir / "cities.json"
    city_ids = {c["id"] for c in json.loads(cities_path.read_text(encoding="utf-8"))} if cities_path.exists() else None
    if city_ids is not None and city_ids != set(doc["cities"]):
        bad("cities keys differ from cities.json")
    counts = {}
    for cid, row in doc["cities"].items():
        if row is None:
            continue
        if not isinstance(row.get("emp"), int) or row["emp"] <= 0:
            bad("city %s: emp must be a positive int" % cid)
        for d in row.get("districts") or []:
            counts[d.get("id")] = counts.get(d.get("id"), 0) + 1
            if d.get("id") not in ids:
                bad("city %s: unknown district %r" % (cid, d.get("id")))
        b = row.get("badge")
        if b and b.get("district") not in {d.get("id") for d in row.get("districts") or []}:
            bad("city %s: badge names a district it does not have" % cid)
        for t in row.get("top") or []:
            if t.get("naics") not in doc["industries"]:
                bad("city %s: top industry %r not in industries" % (cid, t.get("naics")))
    out.append(("PASS", "districts.json: %d cities, %d districts" % (
        len([r for r in doc["cities"].values() if r]), sum(counts.values()))))
    out.append(("NOTE", "districts.json: " + ", ".join("%s %d" % (k, v) for k, v in counts.items())))
    return out
