"""counties.json — the 2 874 county-level divisions, column-oriented.

This is what the Explorer's county table and the county-level lenses read.
Every column is a published figure or a documented derivation; missing data is
null, never zero.
"""

from __future__ import annotations

from ..core.store import save_interim, write_web
from . import cn_common
from .cn_geo import county_cells, grid, projection, world

REQUIRES = ["_world", "datav_boundaries_cn", "census_county_2020", "county_gdp"]
PRODUCES = ["counties.json"]

VINTAGE = "第七次全国人口普查（2020）、经济大观分县 GDP 汇编、国家统计局分省年度数据"


def build() -> None:
    w = world()
    g = grid(w)
    proj = projection(w)
    table = cn_common.county_table()
    counties = table["counties"]
    cells_of = county_cells(w)
    areas = cn_common.county_areas()

    fields = [
        {"key": "geoid", "label": "行政区划代码", "format": "text", "unit": None, "higher_is": "neutral", "source": "datav_boundaries_cn", "description": "国家统计局公布的六位行政区划代码。"},
        {"key": "name", "label": "名称", "format": "text", "unit": None, "higher_is": "neutral", "source": "datav_boundaries_cn", "description": "县级行政区名称。"},
        {"key": "state", "label": "省级行政区", "format": "text", "unit": None, "higher_is": "neutral", "source": "datav_boundaries_cn", "description": "所属省级行政区的简称（与 states.json 的 abbr 一致）。"},
        {"key": "province", "label": "省级行政区全称", "format": "text", "unit": None, "higher_is": "neutral", "source": "datav_boundaries_cn", "description": "所属省级行政区的全称。"},
        {"key": "prefecture", "label": "地级行政区", "format": "text", "unit": None, "higher_is": "neutral", "source": "datav_boundaries_cn", "description": "所属地级市、自治州或直辖市。"},
        {"key": "metro", "label": "所属县级单位", "format": "text", "unit": None, "higher_is": "neutral", "source": "datav_boundaries_cn", "description": "县级单位自身在地图上的编号：全国版里每个县级单位就是一个统计单元。"},
        {"key": "population", "label": "常住人口", "format": "int", "unit": "人", "higher_is": "neutral", "source": "census_county_2020", "description": "第七次全国人口普查（2020）常住人口。"},
        {"key": "pop_2010", "label": "2010 年人口", "format": "int", "unit": "人", "higher_is": "neutral", "source": "census_county_2020", "description": "第六次全国人口普查（2010）常住人口，用于计算十年人口变化。"},
        {"key": "pop_year", "label": "人口年份", "format": "text", "unit": None, "higher_is": "neutral", "source": "census_county_2020", "description": "上面这个人口数字对应的年份。"},
        {"key": "land_km2", "label": "面积", "format": "km2", "unit": "平方公里", "higher_is": "neutral", "source": "datav_boundaries_cn", "description": "行政区面积（平方公里），由边界在地图投影上量算。"},
        {"key": "density", "label": "人口密度", "format": "float", "unit": "人/平方公里", "higher_is": "neutral", "source": "census_county_2020", "description": "常住人口 ÷ 行政区面积。"},
        {"key": "gdp", "label": "地区生产总值", "format": "money", "unit": "元", "higher_is": "neutral", "source": "county_gdp", "description": "县级行政区当年价格的生产总值（当年价）。"},
        {"key": "gdp_year", "label": "GDP 年份", "format": "text", "unit": None, "higher_is": "neutral", "source": "county_gdp", "description": "地区生产总值对应的年份。"},
        {"key": "gdp_per_capita", "label": "人均生产总值", "format": "usd", "unit": "元/人", "higher_is": "good", "source": "county_gdp", "description": "地区生产总值 ÷ 常住人口。"},
        {"key": "gdp_growth", "label": "GDP 增速", "format": "pct", "unit": "%", "higher_is": "good", "source": "county_gdp", "description": "地区生产总值实际增速。"},
        {"key": "urban_rate", "label": "城镇化率", "format": "pct", "unit": "0..1", "higher_is": "neutral", "source": "census_county_2020", "description": "城镇人口占常住人口的比重。"},
        {"key": "employed", "label": "就业人口", "format": "int", "unit": "人", "higher_is": "neutral", "source": "census_county_2020", "description": "普查「按行业分组的人口」合计（长表抽样人数已按本县实际抽样率放大到全人口口径），即十五岁及以上就业人口。"},
        {"key": "share_65", "label": "65 岁以上比重", "format": "pct", "unit": "%", "higher_is": "neutral", "source": "census_county_2020", "description": "65 岁及以上人口占常住人口的比重。"},
        {"key": "avg_years_education", "label": "平均受教育年限", "format": "float", "unit": "年", "higher_is": "good", "source": "census_county_2020", "description": "人口的平均受教育年限。"},
        {"key": "grain_10k_t", "label": "粮食产量", "format": "float", "unit": "万吨", "higher_is": "good", "source": "nbs_province_panel", "description": "全年粮食总产量：县级不公布（此处为空），分省值见省级面板。"},
        {"key": "forest", "label": "森林覆盖", "format": "pct", "unit": "0..1", "higher_is": "good", "source": "gibs_landcover_cn", "description": "格子上 MODIS 陆地覆盖中森林类别的平均占比。"},
        {"key": "crop", "label": "耕地比重", "format": "pct", "unit": "0..1", "higher_is": "neutral", "source": "gibs_landcover_cn", "description": "格子上 MODIS 陆地覆盖中耕地类别的平均占比。"},
        {"key": "pasture", "label": "草地比重", "format": "pct", "unit": "0..1", "higher_is": "neutral", "source": "gibs_landcover_cn", "description": "格子上 MODIS 陆地覆盖中草地类别的平均占比。"},
        {"key": "developed", "label": "城镇建设用地", "format": "pct", "unit": "0..1", "higher_is": "neutral", "source": "gibs_landcover_cn", "description": "格子上 MODIS 陆地覆盖中城镇用地类别的平均占比。"},
        {"key": "cell", "label": "地图格子", "format": "int", "unit": None, "higher_is": "neutral", "source": "cciv", "description": "该县级行政区在地图上的代表格子。"},
    ]

    columns = [f["key"] for f in fields]
    rows = []
    for idx, code in enumerate(w["county_codes"]):
        row = counties.get(code) or {}
        name = row.get("name") or w["county_names"].get(code, code)
        cells = cells_of.get(idx, [])
        pop = row.get("population")
        pop_2010 = row.get("pop_2010")
        land_km2 = areas.get(code)
        density = (float(pop) / float(land_km2)) if (pop and land_km2) else None
        gdp = row.get("gdp")
        pct = w["pct"]

        def share(key):
            vals = [pct[key][c] for c in cells if pct.get(key) and pct[key][c] is not None]
            return round(sum(vals) / len(vals) / 100.0, 4) if vals else None

        rows.append([
            code,
            name,
            row.get("province_short"),
            row.get("province_name"),
            row.get("prefecture_name"),
            code,
            int(pop) if pop else None,
            int(pop_2010) if pop_2010 else None,
            str(row.get("population_year")) if row.get("population_year") else None,
            round(float(land_km2), 1) if land_km2 else None,
            round(density, 1) if density else None,
            int(gdp) if gdp else None,
            str(row.get("gdp_year")) if row.get("gdp_year") else None,
            row.get("gdp_per_capita"),
            row.get("gdp_growth"),
            row.get("urban_rate"),
            row.get("employed"),
            row.get("share_65"),
            row.get("avg_years_education"),
            None,
            share("forest"),
            share("crop"),
            share("pasture"),
            share("developed"),
            cells[0] if cells else None,
        ])

    write_web("counties.json", {"vintage": VINTAGE, "fields": fields, "columns": columns, "rows": rows})
    save_interim("_counties", {"columns": columns, "rows": rows})
