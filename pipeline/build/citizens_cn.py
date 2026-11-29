"""citizens.json — the City View's person icons for every county of China.

Every row is the county's own seventh census: the age structure, the
education structure and the employment structure are all published per
county, so nothing here is scaled up from a prefecture.  The employment
structure is the one derived number: the census' industry table is a 10%
long-form sample, and each row is restored to population level with that
row's own sampling factor (see cn_common.long_form_scale).  A county the
census does not publish a row for gets null, and the app says so instead of
drawing an empty row.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from ..core.paths import WEB_DATA
from ..core.store import write_web
from . import cn_common

REQUIRES = ["_world", "cities.json", "states.json"]
PRODUCES = ["citizens.json"]

FIGURES = {"age": 10, "education": 10, "workforce": 12}
SPECIALIST_HIGH = 1.5
SPECIALIST_LOW = 0.67
MIN_SHARE = 0.01
MAX_HIGH, MAX_LOW = 4, 2

AGE_BANDS = {
    "child": ["0岁", "1-4岁", "5-9岁", "10-14岁"],
    "young": ["15-19岁", "20-24岁", "25-29岁", "30-34岁", "35-39岁", "40-44岁",
              "45-49岁", "50-54岁", "55-59岁"],
    "elder60": ["60-64岁"],
    "elder": ["65-69岁", "70-74岁", "75-79岁", "80-84岁", "85岁以上"],
}

EDUCATION_BANDS = {
    "primary": ["未上过学", "学前教育", "小学"],
    "junior": ["初中"],
    "highschool": ["高中"],
    "university": ["大学专科", "本科及以上"],
}

# 三次产业：第二产业含采矿业、制造业、电力热力燃气及水生产和供应业与建筑业。
SECONDARY_KEYS = ("mining", "manufacturing", "utilities", "construction")

GROUPS = {
    "age": [
        {"key": "child", "label": "少年儿童（0—14 岁）", "icon": "c-child", "lines": "七普分县表：0—14 岁人口"},
        {"key": "young", "label": "劳动年龄人口（15—59 岁）", "icon": "c-young", "lines": "七普分县表：15—59 岁人口"},
        {"key": "elder60", "label": "低龄老年（60—64 岁）", "icon": "c-midlife", "lines": "七普分县表：60—64 岁人口"},
        {"key": "elder", "label": "老年（65 岁及以上）", "icon": "c-elder", "lines": "七普分县表：65 岁及以上人口"},
    ],
    "education": [
        {"key": "primary", "label": "小学及以下", "icon": "c-edu0", "lines": "七普分县表：未上过学、学前教育与小学"},
        {"key": "junior", "label": "初中", "icon": "c-edu1", "lines": "七普分县表：初中"},
        {"key": "highschool", "label": "高中与中专", "icon": "c-edu2", "lines": "七普分县表：高中"},
        {"key": "university", "label": "大学专科及以上", "icon": "c-edu3", "lines": "七普分县表：大学专科与本科及以上"},
    ],
    "workforce": [
        {"key": "primary", "label": "第一产业从业人员", "icon": "c-farmer", "lines": "七普分县表：农、林、牧、渔业"},
        {"key": "secondary", "label": "第二产业从业人员", "icon": "c-maker", "lines": "七普分县表：采矿、制造、电力燃气水与建筑"},
        {"key": "tertiary", "label": "第三产业从业人员", "icon": "c-clerk", "lines": "七普分县表：其余十五个行业门类"},
    ],
}
ROW_LABELS = {
    "age": "常住人口按年龄分组（第七次全国人口普查）",
    "education": "6 岁及以上人口按受教育程度分组（第七次全国人口普查）",
    "workforce": "十五岁及以上就业人口按三次产业分组（第七次全国人口普查）",
}

VINTAGE = "第七次全国人口普查（2020）分县表"

RULE_TEXT = (
    "图标数量用最大余数法取整，每一行的图标总数固定（年龄 10 个、受教育程度 10 个、就业 12 个），前端只负责画。"
    "「专长」是占比达到全国平均的 1.5 倍以上、或不足 0.67 倍的类别（两地都低于 1% 的类别视为噪声略去），"
    "最多列出 4 个偏高项与 2 个偏低项。年龄与受教育程度来自第七次全国人口普查的分县表，"
    "就业结构来自同一张表的「按行业分组的人口」（十五岁及以上人口），行业门类按国家统计局的三次产业划分归并；"
    "该表是 10% 住户抽样的长表，因此就业人数按本县实际的抽样率（短表 15+ 人口 ÷ 长表抽样 15+ 人数）"
    "放大到全人口口径后才参与占比计算。"
    "普查未发布分县数据的县市区（例如香港、澳门的各区，以及 2021 年后新设、普查时还没独立的临平区、钱塘区）"
    "在本文件里是 null，页面会直接说明没有这张表，不会画成 0。"
)


def largest_remainder(values, n):
    keys = list(values)
    vals = [max(0.0, float(values[k] or 0)) for k in keys]
    total = sum(vals)
    if total <= 0 or n <= 0:
        return {k: 0 for k in keys}
    quotas = [v * n / total for v in vals]
    base = [math.floor(q) for q in quotas]
    left = n - sum(base)
    order = sorted(range(len(keys)), key=lambda i: (-(quotas[i] - base[i]), -vals[i], i))
    for i in order[:left]:
        base[i] += 1
    return dict(zip(keys, base))


def _total(value) -> int:
    """A census cell is {m, f, total}; some tables carry a plain number."""
    if value is None:
        return 0
    if isinstance(value, dict):
        return int(value.get("total") or 0)
    return int(value or 0)


def _row(counts, total, name):
    if not total or total <= 0 or any(v is None for v in counts.values()):
        return None
    out = {"total": int(round(total)), "counts": {k: int(round(v)) for k, v in counts.items()}}
    out["shares"] = {k: round(v / out["total"], 3) for k, v in out["counts"].items()}
    if name in FIGURES:
        out["figures"] = largest_remainder(out["counts"], FIGURES[name])
    if name == "education":
        out["bachelors_plus"] = round((counts.get("university") or 0) / total, 4)
    return out


def _specialists(row, nat):
    hi, lo = [], []
    for name, a in row.items():
        if not isinstance(a, dict) or "counts" not in a:
            continue
        b = nat.get(name)
        if not b:
            continue
        for k, n in a["counts"].items():
            s = n / a["total"]
            ns = b["counts"].get(k, 0) / b["total"]
            if not ns or (s < MIN_SHARE and ns < MIN_SHARE):
                continue
            ratio = s / ns
            item = {"row": name, "key": k, "share": round(s, 3), "national": round(ns, 3), "ratio": round(ratio, 2)}
            if ratio >= SPECIALIST_HIGH:
                hi.append(item)
            elif ratio <= SPECIALIST_LOW:
                lo.append(item)
    hi.sort(key=lambda x: -x["ratio"])
    lo.sort(key=lambda x: x["ratio"])
    return hi[:MAX_HIGH] + lo[:MAX_LOW]


def _age_row(age: dict):
    if not age:
        return None
    counts = {k: sum(_total(age.get(band)) for band in bands) for k, bands in AGE_BANDS.items()}
    return _row(counts, sum(counts.values()), "age")


def _education_row(education: dict):
    if not education:
        return None
    counts = {k: sum(_total(education.get(band)) for band in bands) for k, bands in EDUCATION_BANDS.items()}
    return _row(counts, sum(counts.values()), "education")


def _workforce_row(jobs: dict):
    if not jobs:
        return None
    total = sum(jobs.values())
    if not total:
        return None
    primary = jobs.get("agriculture") or 0
    secondary = sum(jobs.get(k) or 0 for k in SECONDARY_KEYS)
    tertiary = total - primary - secondary
    return _row({"primary": primary, "secondary": secondary, "tertiary": tertiary}, total, "workforce")


def _national_rows(census: dict, counties: dict) -> dict:
    """The nation's own structure.

    Age and education come from the census' 31 provincial rows, which add up
    to the published national figures.  The workforce comes from the counties
    instead, so that the national employment total is exactly the sum of what
    the map shows county by county.
    """
    age_counts = {k: 0 for k in AGE_BANDS}
    edu_counts = {k: 0 for k in EDUCATION_BANDS}
    work_counts = {"primary": 0, "secondary": 0, "tertiary": 0}
    for row in (census.get("provinces") or {}).values():
        age = row.get("age") or {}
        for key, bands in AGE_BANDS.items():
            age_counts[key] += sum(_total(age.get(band)) for band in bands)
        education = row.get("education") or {}
        for key, bands in EDUCATION_BANDS.items():
            edu_counts[key] += sum(_total(education.get(band)) for band in bands)
    for row in counties.values():
        jobs = row.get("jobs") or {}
        total = sum(jobs.values())
        secondary = sum(jobs.get(k) or 0 for k in SECONDARY_KEYS)
        work_counts["primary"] += jobs.get("agriculture") or 0
        work_counts["secondary"] += secondary
        work_counts["tertiary"] += total - (jobs.get("agriculture") or 0) - secondary
    return {
        "age": _row(age_counts, sum(age_counts.values()), "age"),
        "education": _row(edu_counts, sum(edu_counts.values()), "education"),
        "workforce": _row(work_counts, sum(work_counts.values()), "workforce"),
    }


def build() -> None:
    table = cn_common.county_table()
    counties = table["counties"]
    national = _national_rows(table["census"], counties)
    national["specialists"] = []

    cities = json.loads((WEB_DATA / "cities.json").read_text(encoding="utf-8"))
    out = {}
    with_data = 0
    for city in cities:
        code = city["id"]
        row = counties.get(code) or {}
        parts = {
            "age": _age_row(row.get("age") or {}),
            "education": _education_row(row.get("education") or {}),
            "workforce": _workforce_row(row.get("jobs") or {}),
        }
        if all(v is None for v in parts.values()):
            out[code] = None
            continue
        with_data += 1
        parts["specialists"] = _specialists(parts, national)
        parts["reliable"] = True
        out[code] = parts

    doc = {
        "version": 1,
        "vintage": VINTAGE,
        "year": 2020,
        "sources": ["census_county_2020"],
        "figures": dict(FIGURES),
        "rows": dict(ROW_LABELS),
        "groups": {k: [dict(g) for g in v] for k, v in GROUPS.items()},
        "rule": {
            "specialist_high": SPECIALIST_HIGH, "specialist_low": SPECIALIST_LOW, "min_share": MIN_SHARE,
            "max_high": MAX_HIGH, "max_low": MAX_LOW,
            "text": RULE_TEXT,
            "county_note": (
                "年龄与受教育程度直接来自第七次全国人口普查分县表；就业结构来自同一张表的"
                "「按行业分组的人口」，该表是 10% 住户抽样的长表，已按本县实际抽样率放大到全人口口径。"
            ),
        },
        "national": national,
        "cities": out,
    }
    write_web("citizens.json", doc)
    print(f"    citizens: {len(out)} counties, {with_data} with their own census rows")


def check(web_dir) -> list:
    web_dir = Path(web_dir)
    p = web_dir / "citizens.json"
    if not p.exists():
        return [("NOTE", "citizens.json: missing (optional, skipped)")]
    out = []
    bad = lambda m: out.append(("FAIL", "citizens.json: " + m))  # noqa: E731
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as exc:
        return [("FAIL", "citizens.json: invalid JSON (%s)" % exc)]
    for key in ("version", "vintage", "year", "sources", "figures", "groups", "national", "cities"):
        if key not in doc:
            bad("missing %r" % key)
    if out:
        return out
    for name, gs in GROUPS.items():
        got = [g["key"] for g in doc["groups"].get(name, [])]
        if got != [g["key"] for g in gs]:
            bad("groups.%s keys differ" % name)
    for cid, row in (doc["cities"] or {}).items():
        if row is None:
            continue
        for name, gs in GROUPS.items():
            r = row.get(name)
            if r is None:
                continue
            keys = [g["key"] for g in gs]
            if list(r.get("counts", {})) != keys:
                bad("%s: %s categories differ" % (cid, name))
            if name in FIGURES:
                f = r.get("figures") or {}
                if sum(f.values()) != FIGURES[name]:
                    bad("%s: %s figures sum to %s" % (cid, name, sum(f.values())))
    out.append(("NOTE", "citizens.json: %d counties, %d with their own census rows"
                % (len(doc["cities"]), sum(1 for r in doc["cities"].values() if r))))
    return out
