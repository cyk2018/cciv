"""The 2020 national census, county by county.

Source: 《中国统计年鉴》county tables for the Seventh National Population
Census (2020), distributed as open data in the GitHub repository
YTBeeE/China_census (which mirrors the yearbook's 七普（年鉴） worksheet).

Two files are used:
  census_county_2020_v1.xlsx      the full 153-column 七普（年鉴） table
  census_county_2010-2020_v1.csv   the same counties with 2010 and 2020 totals

Everything here is the census' own published figures: population by age, sex
and education, the eight occupation groups, the twenty industry groups, and
housing.  No value is estimated.

One caveat, spelled out because it decides how the table may be used: the
worksheet carries two different kinds of rows side by side.

  * The short form was filled in by every household, so its figures are real
    counts: 人口数_合计, the nineteen age bands, the seven education levels,
    the household counts, 家庭户数.
  * The long form was filled in by a 10% sample of households, so its figures
    are *sample counts*: 十五岁以上人口, the marriage status columns, the seven
    occupation groups, the twenty industry groups and 各种行业人口总计.

The long-form columns are therefore roughly a tenth of the population they
describe.  Each row therefore also carries the two numbers that make the
conversion auditable: `pop_15plus` (the short form's population-level count of
people aged 15 and over), `sample_15plus` (the long form's sample count of the
same people) and `long_form_scale` = pop_15plus / sample_15plus, the factor
that restores a row's sample counts to population level.
"""

from __future__ import annotations

import csv
import json

from ..core.source import Source, SourceInfo
from ._resource_util import num, xlsx_rows

REPO = "https://raw.githubusercontent.com/YTBeeE/China_census/main/data/census/"
XLSX = REPO + "census_county_2020_v1.xlsx"
XLSX_2010 = REPO + "census_county_2010_v1.xlsx"
CSV_URL = REPO + "census_county_2010-2020_v1.csv"

# Two blocks of 2010 rows are rotated in the sixth-census yearbook, and the
# companion CSV copied the Harbin block, so two files agreeing proves nothing.
#
# Harbin: the rows labelled 平房区 / 松北区 / 香坊区 hold each other's 2010
# block.  The rotation is visible inside each row -- the row labelled 平房区
# carries 916 408 people in a district of 93 km², the row labelled 香坊区 only
# 236 848 and 59 % urban -- and the three totals sum to the same city total, so
# it is a row shift, not a boundary adjustment.  Published sixth-census figures
# (哈尔滨市 2010 年第六次全国人口普查主要数据公报, transcribed at
# xzqh.org/html/show/hl/32696.html): 平房区 190 253, 松北区 236 848,
# 香坊区 916 408.
#
# Yili: 伊宁市 and 奎屯市 hold each other's row.  The yearbook's 伊宁市 row has
# 166 261 people and 87.5 % urban while its 奎屯市 row has 515 082 and 71.6 %,
# but 奎屯 is the almost fully urban industrial city (98.0 % in 2020) and 伊宁
# the prefectural seat with rural territory.  《新疆维吾尔自治区 2010 年人口
# 普查资料》 lists 伊宁市 515 082 (257 515 m / 257 567 f, 160 651 households)
# and 奎屯市 166 261 (83 979 m / 82 282 f, 60 443 households), matching the
# swapped rows exactly; xzqh.org/html/show/xj/20460.html agrees.
#
# Each entry says which source row actually holds this division's 2010 block
# and which 2010 columns travel with it.  Only the 2010 columns move; the 2020
# columns in the same rows are correct.
POP_2010_CORRECTIONS = {
    "230108": {"name": "平房区", "row_from": "230109", "population": 190253},
    "230109": {"name": "松北区", "row_from": "230110", "population": 236848},
    "230110": {"name": "香坊区", "row_from": "230108", "population": 916408},
    "654002": {"name": "伊宁市", "row_from": "654003", "population": 515082,
               "fields": ("pop_2010", "pop_2010_source", "households_2010")},
    "654003": {"name": "奎屯市", "row_from": "654002", "population": 166261,
               "fields": ("pop_2010", "pop_2010_source", "households_2010")},
}
CORRECTION_NOTE = (
    "六普年鉴与配套 CSV 把哈尔滨平房区、松北区、香坊区的 2010 年数据整体轮换了一行"
    "（户规模、城镇化与年龄构成也随行错位）；已按哈尔滨市 2010 年第六次全国人口普查"
    "公报恢复为平房区 190 253、松北区 236 848、香坊区 916 408。"
)
YILI_CORRECTION_NOTE = (
    "六普年鉴把伊宁市与奎屯市的 2010 年整行对调（人口与户数都随行互换）；已按"
    "《新疆维吾尔自治区 2010 年人口普查资料》恢复为伊宁市 515 082 人、"
    "奎屯市 166 261 人。"
)
POP_2010_FIELDS = (
    "pop_2010",
    "pop_2010_source",
    "hh_size_2010",
    "share_014_2010",
    "share_1564_2010",
    "share_65_2010",
)

# Column indices of the 七普（年鉴） worksheet.
C_CODE, C_PROV, C_CITY, C_COUNTY = 0, 1, 2, 3
C_POP, C_MALE, C_FEMALE = 4, 5, 6
C_SEX_RATIO, C_MINORITY = 7, 8
C_URBAN, C_RURAL, C_URBAN_CORE = 9, 10, 11
C_HOUSEHOLDS, C_HH_POP, C_HH_SIZE = 12, 13, 14
C_AGE_START = 20  # 19 five-year bands, male then female
C_SHARE_014, C_SHARE_1564, C_SHARE_65, C_SHARE_FEM = 58, 59, 60, 61
C_EDU_START = 69  # 7 levels, male then female
C_AVG_EDU, C_AVG_EDU_M, C_AVG_EDU_F = 83, 84, 85
C_ILLIT, C_ILLIT_M, C_ILLIT_F = 86, 87, 88
C_ILLIT_RATE = 89
C_OCC_TOTAL = 92
C_OCC_START = 93  # 7 occupation groups
C_IND_TOTAL = 100
C_IND_START = 101  # 20 industry groups
C_SAMPLE_15PLUS = 121  # 十五岁以上人口（长表抽样数）
C_FERTILITY, C_FERTILITY_SURV = 136, 137
C_ROOMS, C_FLOOR_AREA = 139, 140

AGE_BANDS = ["0-4", "5-9", "10-14", "15-19", "20-24", "25-29", "30-34", "35-39", "40-44",
             "45-49", "50-54", "55-59", "60-64", "65-69", "70-74", "75-79", "80-84", "85+"]
AGE_BANDS = ["0岁", "1-4岁", "5-9岁", "10-14岁", "15-19岁", "20-24岁", "25-29岁", "30-34岁",
             "35-39岁", "40-44岁", "45-49岁", "50-54岁", "55-59岁", "60-64岁", "65-69岁",
             "70-74岁", "75-79岁", "80-84岁", "85岁以上"]

EDUCATION_LEVELS = ["未上过学", "学前教育", "小学", "初中", "高中", "大学专科", "本科及以上"]

# The age bands of people aged 15 and over — the short form's own count.
AGE_15PLUS_BANDS = AGE_BANDS[4:]

OCCUPATIONS = [
    "单位负责人", "专业技术人员", "办事人员", "社会生产和生活服务人员",
    "农林牧渔业生产及辅助人员", "生产制造及有关人员", "不便分类的从业人员",
]

INDUSTRIES = [
    "农林牧渔业", "采矿业", "制造业", "电力热力燃气及水生产和供应业", "建筑业",
    "批发和零售业", "交通运输仓储和邮政业", "住宿和餐饮业",
    "信息传输软件和信息技术服务业", "金融业", "房地产业", "租赁和商务服务业",
    "科学研究和技术服务业", "水利环境和公共设施管理业", "居民服务修理和其服务业",
    "教育", "卫生和社会工作", "文化体育和娱乐业", "公共管理社会保障和社会组织",
    "国际组织",
]


def _cell(row, idx):
    """The value of column `idx` of an xlsx row (rows are keyed by column letter)."""
    letters = ""
    n = idx + 1
    while n:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return row.get(letters, "")


def _int(row, idx):
    v = num(_cell(row, idx))
    return int(round(v)) if v is not None else None


def _base_name(name: str) -> str:
    """A division name without its administrative suffix ("库车县" → "库车").

    The yearbook spells 市 with the variant glyph 巿 in 28 of its rows, so that
    is folded back first.
    """
    n = (name or "").strip().replace("巿", "市")
    for suf in ("特别行政区", "自治县", "自治旗", "林区", "区", "县", "旗", "市"):
        if n.endswith(suf) and len(n) > len(suf):
            return n[: -len(suf)]
    return n


def _float(row, idx):
    return num(_cell(row, idx))


class CensusCounty2020(Source):
    info = SourceInfo(
        id="census_county_2020",
        title="第七次全国人口普查（2020）分县数据",
        publisher="国家统计局 · 《中国统计年鉴》七普（年鉴）表（经 YTBeeE/China_census 公开整理）",
        homepage="https://github.com/YTBeeE/China_census",
        license="政府公开信息（合理引用）；整理仓库以 MIT 许可发布",
        description=(
            "2020 年 11 月 1 日零时点的分县常住人口，按年龄、性别、受教育程度、职业大类和"
            "二十个行业门类公布，并含家庭户、住房与 2010 年对照人口。"
            "短表各列为人口数；「十五岁以上人口」「各种职业人口总计」「各种行业人口总计」"
            "及二十个行业门类、七个职业大类为 10% 住户抽样的长表人数，需按本行 long_form_scale"
            "（短表 15+ 人口 ÷ 长表抽样 15+ 人数）放大到全人口口径。"
        ),
        used_for=["县级人口", "年龄结构", "受教育程度", "行业就业", "职业结构", "人口增长"],
    )

    def fetch(self, force: bool = False) -> None:
        self.download(XLSX, "census_county_2020_v1.xlsx", force=force, expect_binary=True)
        self.download(XLSX_2010, "census_county_2010_v1.xlsx", force=force, expect_binary=True)
        self.download(CSV_URL, "census_county_2010-2020_v1.csv", force=force)

    def process(self) -> dict:
        rows = list(xlsx_rows(self.raw_dir / "census_county_2020_v1.xlsx"))
        # The first row is the header of the 七普（年鉴） table.
        header = rows[0]
        body = rows[1:]

        provinces = {}
        prefectures = {}
        counties = {}
        national = {}

        for row in body:
            code = _cell(row, C_CODE)
            if not code or code == "NA":
                if code == "NA":
                    national = _national(row)
                continue
            name_prov = _cell(row, C_PROV)
            name_city = _cell(row, C_CITY)
            name_county = _cell(row, C_COUNTY)
            rec = _record(row)
            if code.endswith("0000"):
                provinces[code] = dict(rec, name=name_prov, kind="province")
            elif code.endswith("00"):
                prefectures[code] = dict(rec, name=name_city, province=name_prov)
            else:
                counties[code] = dict(rec, name=name_county, province=name_prov, city=name_city)

        # The 2010 comparison, from two files.
        #
        # The companion CSV holds, for every county, the 2010 figure its own
        # 2020 census bulletin published — the repo's boundary-adjusted baseline.
        # A few of its rows cover *several* divisions at once ("130108;130111;
        # 130171"), because those units could not be separated; the aggregate is
        # then kept for the group and the individual divisions fall back to the
        # sixth census yearbook.
        path = self.raw_dir / "census_county_2010-2020_v1.csv"
        merged_groups = {}
        if path.exists():
            with path.open(encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f):
                    raw_code = (row.get("county_code") or "").strip()
                    codes = [c.strip() for c in raw_code.split(";") if c.strip()]
                    if not codes:
                        continue
                    pop_2010 = int(float(row["popu_2010"])) if row.get("popu_2010") else None
                    if len(codes) > 1:
                        merged_groups[raw_code] = {
                            "codes": codes,
                            "name": (row.get("county") or "").strip(),
                            "pop_2010": pop_2010,
                            "pop_2020": int(float(row["popu_2020"])) if row.get("popu_2020") else None,
                        }
                        continue
                    rec = counties.get(codes[0])
                    if not rec:
                        continue
                    rec["pop_2010"] = pop_2010
                    rec["pop_2010_source"] = "2020_census_bulletin" if pop_2010 else None
                    rec["pop_2020_csv"] = int(float(row["popu_2020"])) if row.get("popu_2020") else None
                    for key, col in (("hh_size_2020", "household_2020"), ("hh_size_2010", "household_2010")):
                        v = row.get(col)
                        rec[key] = float(v) if v else None
                    for key, col in (("share_014_2010", "age_0_14_2010"), ("share_1564_2010", "age_15_59_2010"),
                                     ("share_65_2010", "age_65_2010")):
                        v = row.get(col)
                        rec[key] = float(v) if v else None
                    rec["coord"] = (row.get("coord") or "")[:4000] or None

        # The sixth census yearbook gives every 2010 unit as it stood then; it
        # fills in the divisions the CSV could not hand out one by one.  A unit
        # that was renamed or re-coded between the two censuses (库车县 became
        # 库车市, 鄯善县 moved from 652122 to 650421) is matched by code first
        # and by name inside its province second.
        path_2010 = self.raw_dir / "census_county_2010_v1.xlsx"
        pop_2010_yearbook = {}
        by_name = {}
        if path_2010.exists():
            for row in list(xlsx_rows(path_2010))[1:]:
                code = str(_cell(row, 1) or "").strip()
                if len(code) != 6:
                    continue
                value = _int(row, 2)
                if value is None:
                    continue
                name = str(_cell(row, 0) or "").strip()
                pop_2010_yearbook[code] = {"name": name, "population": value,
                                           "households": _int(row, 11)}
                by_name.setdefault((code[:2], _base_name(name)), []).append(
                    {"code": code, "name": name, "population": value,
                     "households": _int(row, 11)}
                )
        for code, rec in list(counties.items()) + list(prefectures.items()):
            if rec.get("pop_2010") is not None:
                continue
            hit = pop_2010_yearbook.get(code)
            if hit is None:
                candidates = by_name.get((code[:2], _base_name(rec.get("name") or ""))) or []
                if len(candidates) == 1:
                    hit = candidates[0]
            if hit is not None:
                rec["pop_2010"] = hit["population"]
                rec["pop_2010_source"] = "census_2010_yearbook"
                rec["households_2010"] = hit["households"]

        # Restore the three rotated Harbin rows.  The whole 2010 block moves,
        # not just the total, because household size and the age shares were
        # rotated with it.
        # Snapshot first: the three rows point at each other, so writing in
        # place would let an already-rewritten row feed the next one.
        rotated = {
            code: {key: counties[code].get(key) for key in fix.get("fields", POP_2010_FIELDS)}
            for code, fix in POP_2010_CORRECTIONS.items()
            if code in counties
        }
        for code, fix in POP_2010_CORRECTIONS.items():
            rec = counties.get(code)
            source = rotated.get(fix["row_from"])
            if rec is None or source is None:
                continue
            for key in fix.get("fields", POP_2010_FIELDS):
                rec[key] = source.get(key)
            rec["pop_2010"] = fix["population"]
            rec["pop_2010_source"] = "sixth_census_bulletin_corrected"
            rec["pop_2010_note"] = (
                YILI_CORRECTION_NOTE if code.startswith("6540") else CORRECTION_NOTE
            )

        return {
            "vintage": "第七次全国人口普查（2020 年 11 月 1 日零时）",
            "pop_2010_yearbook": pop_2010_yearbook,
            "merged_2010_groups": merged_groups,
            "national": national,
            "provinces": provinces,
            "prefectures": prefectures,
            "counties": counties,
            "_files": [p.name for p in sorted(self.raw_dir.glob("*")) if p.is_file() and p.name != "manifest.json"],
        }


def _national(row):
    age = {}
    for i, band in enumerate(AGE_BANDS):
        m = _int(row, C_AGE_START + i * 2)
        f = _int(row, C_AGE_START + i * 2 + 1)
        if m is not None or f is not None:
            age[band] = {"m": m, "f": f, "total": (m or 0) + (f or 0)}
    pop_15plus = sum((v.get("total") or 0) for k, v in age.items() if k in AGE_15PLUS_BANDS)
    sample_15plus = _int(row, C_SAMPLE_15PLUS)
    return {
        "population": _int(row, C_POP),
        "pop_15plus": pop_15plus or None,
        "sample_15plus": sample_15plus,
        "long_form_rate": round(sample_15plus / pop_15plus, 6) if (pop_15plus and sample_15plus) else None,
        "long_form_scale": round(pop_15plus / sample_15plus, 4) if (pop_15plus and sample_15plus) else None,
        "male": _int(row, C_MALE),
        "female": _int(row, C_FEMALE),
        "urban": _int(row, C_URBAN),
        "rural": _int(row, C_RURAL),
        "share_014": _float(row, C_SHARE_014),
        "share_1564": _float(row, C_SHARE_1564),
        "share_65": _float(row, C_SHARE_65),
        "avg_years_education": _float(row, C_AVG_EDU),
        "illiterate_rate": _float(row, C_ILLIT_RATE),
    }


def _record(row):
    pop = _int(row, C_POP)
    urban = _int(row, C_URBAN)
    rural = _int(row, C_RURAL)
    rec = {
        "population": pop,
        "male": _int(row, C_MALE),
        "female": _int(row, C_FEMALE),
        "sex_ratio": _float(row, C_SEX_RATIO),
        "minority_pct": _float(row, C_MINORITY),
        "urban": urban,
        "rural": rural,
        "urban_core": _int(row, C_URBAN_CORE),
        "urban_rate": round(urban / pop, 4) if (urban is not None and pop) else None,
        "households": _int(row, C_HOUSEHOLDS),
        "household_pop": _int(row, C_HH_POP),
        "household_size": _float(row, C_HH_SIZE),
        "share_014": _float(row, C_SHARE_014),
        "share_1564": _float(row, C_SHARE_1564),
        "share_65": _float(row, C_SHARE_65),
        "share_fem_1549": _float(row, C_SHARE_FEM),
        "migrant_out_of_province": _int(row, 68),
        "avg_years_education": _float(row, C_AVG_EDU),
        "illiterate": _int(row, C_ILLIT),
        "illiterate_rate": _float(row, C_ILLIT_RATE),
        "avg_rooms": _float(row, C_ROOMS),
        "floor_area_per_capita": _float(row, C_FLOOR_AREA),
    }

    age = {}
    for i, band in enumerate(AGE_BANDS):
        m = _int(row, C_AGE_START + i * 2)
        f = _int(row, C_AGE_START + i * 2 + 1)
        if m is not None or f is not None:
            age[band] = {"m": m, "f": f, "total": (m or 0) + (f or 0)}
    rec["age"] = age

    edu = {}
    for i, level in enumerate(EDUCATION_LEVELS):
        m = _int(row, C_EDU_START + i * 2)
        f = _int(row, C_EDU_START + i * 2 + 1)
        if m is not None or f is not None:
            edu[level] = {"m": m, "f": f, "total": (m or 0) + (f or 0)}
    rec["education"] = edu

    rec["occupation_total_sample"] = _int(row, C_OCC_TOTAL)
    occ = {}
    for i, name in enumerate(OCCUPATIONS):
        v = _int(row, C_OCC_START + i)
        if v is not None:
            occ[name] = v
    rec["occupations_sample"] = occ

    rec["industry_total_sample"] = _int(row, C_IND_TOTAL)
    ind = {}
    for i, name in enumerate(INDUSTRIES):
        v = _int(row, C_IND_START + i)
        if v is not None:
            ind[name] = v
    rec["industries_sample"] = ind

    # The short form gives the real number of people aged 15 and over; the
    # long form gives the sample count of the same people.  Their ratio is
    # the row's sampling factor.
    pop_15plus = sum((v.get("total") or 0) for k, v in age.items() if k in AGE_15PLUS_BANDS)
    sample_15plus = _int(row, C_SAMPLE_15PLUS)
    rec["pop_15plus"] = pop_15plus or None
    rec["sample_15plus"] = sample_15plus
    if pop_15plus and sample_15plus:
        rec["long_form_rate"] = round(sample_15plus / pop_15plus, 6)
        rec["long_form_scale"] = round(pop_15plus / sample_15plus, 4)
    else:
        rec["long_form_rate"] = None
        rec["long_form_scale"] = None

    housing = {
        "有管道自来水": _int(row, 142),
        "有厨房": _int(row, 143),
        "有厕所": _int(row, 144),
        "有洗澡设施": _int(row, 145),
        "有电梯": _int(row, 146),
        "拥有家用汽车": _int(row, 147),
        "来源_租赁": _int(row, 148),
        "来源_自建": _int(row, 149),
        "来源_购买": _int(row, 150),
        "来源_继承或赠予": _int(row, 151),
        "来源_其他": _int(row, 152),
    }
    rec["housing"] = {k: v for k, v in housing.items() if v is not None}
    return rec
