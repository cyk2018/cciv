"""A province-level panel of published statistics.

Source: datacn.org, which republishes the National Bureau of Statistics'
provincial series as open CSV (one file per indicator, one row per
province-year).  Every value keeps the unit the publisher used.

These are the figures the map cannot derive from the census: income,
urbanisation, unemployment, grain output, trade, research spending and so on.
"""

from __future__ import annotations

import csv
import io

from ..core.source import Source, SourceInfo

BASE = "https://datacn.org/api/dataset/{slug}/download?format=csv"

# slug -> the file name it is cached under
DATASETS = {
    "nbs-provincial-gdp": "gdp",
    "nbs-provincial-gdp-growth": "gdp_growth",
    "nbs-provincial-gdp-per-capita": "gdp_per_capita",
    "nbs-provincial-population": "population",
    "nbs-provincial-urbanization": "urbanization",
    "nbs-provincial-disposable-income": "disposable_income",
    "nbs-provincial-avg-wage": "avg_wage",
    "nbs-provincial-unemployment": "unemployment",
    "nbs-provincial-higher-edu": "higher_edu",
    "nbs-provincial-import-export": "import_export",
    "nbs-provincial-grain-output": "grain_output",
    "nbs-provincial-forest-coverage": "forest_coverage",
    "nbs-provincial-retail-sales": "retail_sales",
    "nbs-provincial-fiscal-revenue": "fiscal_revenue",
    "nbs-provincial-fixed-asset-invest": "fixed_asset_invest",
    "nbs-provincial-rd-expenditure": "rd_expenditure",
    "nbs-provincial-patent-grants": "patent_grants",
    "nbs-provincial-internet-penetration": "internet_penetration",
    "nbs-provincial-aging-ratio": "aging_ratio",
    "nbs-provincial-birth-rate": "birth_rate",
    "nbs-provincial-death-rate": "death_rate",
    "nbs-provincial-doctors": "doctors",
    "nbs-provincial-hospital-beds": "hospital_beds",
    "nbs-provincial-edu-expenditure": "edu_expenditure",
    "nbs-provincial-electricity-consumption": "electricity_consumption",
    "nbs-provincial-energy-consumption": "energy_consumption",
    "nbs-provincial-freight-volume": "freight_volume",
    "nbs-provincial-highway-mileage": "highway_mileage",
    "nbs-provincial-housing-price": "housing_price",
    "nbs-provincial-cpi": "cpi",
    "nbs-provincial-precipitation": "precipitation",
    "nbs-provincial-temperature": "temperature",
    "nbs-provincial-water-resources": "water_resources",
}


class NbsProvincePanel(Source):
    info = SourceInfo(
        id="nbs_province_panel",
        title="分省统计指标面板（国家统计局）",
        publisher="国家统计局 · datacn.org 公开整理",
        homepage="https://datacn.org/",
        license="政府公开信息（合理引用）",
        description=(
            "31 个省级行政区的地区生产总值、人口、城镇化率、居民可支配收入、城镇登记失业率、"
            "普通高校在校生、进出口总额、粮食产量、森林覆盖率、研发经费等 32 项年度指标。"
        ),
        used_for=["省级经济面板", "收入", "城镇化率", "失业率", "粮食产量", "进出口"],
    )

    def fetch(self, force: bool = False) -> None:
        for slug, name in DATASETS.items():
            self.download(BASE.format(slug=slug), f"{name}.csv", force=force)

    def process(self) -> dict:
        indicators = {}
        provinces = {}
        for slug, name in DATASETS.items():
            path = self.raw_dir / f"{name}.csv"
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8-sig")
            reader = csv.DictReader(io.StringIO(text))
            for row in reader:
                code = (row.get("region_code") or "").strip()
                period = (row.get("period") or "").strip()
                try:
                    value = float(row.get("value") or "")
                except ValueError:
                    continue
                if not code or not period:
                    continue
                ind = (row.get("indicator_code") or name).strip()
                unit = (row.get("unit") or "").strip()
                label = (row.get("indicator_name") or ind).strip()
                indicators.setdefault(ind, {"name": label, "unit": unit, "dataset": slug})
                values = indicators[ind].setdefault("values", {})
                values.setdefault(code, {})[period] = value
                prov = provinces.setdefault(code, {"name": (row.get("region_name") or "").strip(), "values": {}})
                prov["values"].setdefault(ind, {})[period] = value
        return {
            "vintage": "国家统计局分省年度数据（datacn.org 整理，最新至 2023 年）",
            "indicators": indicators,
            "provinces": provinces,
            "_files": [f"{name}.csv" for name in DATASETS.values()],
        }
