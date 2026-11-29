"""中国电厂：WRI 全球电厂数据库（Global Power Plant Database）。

来源是 World Resources Institute 的公开电厂数据库，下载页
https://datasets.wri.org/datasets/global-power-plant-database 。
该页现在只提供三个压缩包（v1.1 / v1.2 / v1.3），最新的是 v1.3.0（2022 年 1 月发布），
CSV 在压缩包内；早年的
https://wri.blob.core.windows.net/public/datasets/powerplants/GlobalPowerPlantsDatabase.csv
直链已失效（TLS 握手失败），因此这里直接取官方的 v1.3 压缩包。

v1.3 的真实表头是：
country, country_long, name, gppd_idnr, capacity_mw, latitude, longitude, primary_fuel,
other_fuel1..3, commissioning_year, owner, source, url, geolocation_source, wepp_id,
year_of_capacity_data, generation_gwh_2013..2019, generation_data_source,
estimated_generation_gwh_*, estimated_generation_note_*

注意这一版没有 technology / status / source_id 三列（那是 WRI 后续版本与 GEM 数据库的
字段名），因此：technology 取 primary_fuel（同一信息的新版字段名），status 与 source_id
一律为 null，绝不臆造。坐标只保留有经纬度的记录。
"""

from __future__ import annotations

import csv
import zipfile

from ..core.fetch import file_record, record_files
from ..core.source import Source, SourceInfo

DATASET_PAGE = "https://datasets.wri.org/datasets/global-power-plant-database"
ZIP_URL = (
    "https://datasets.wri.org/private-admin/dataset/53623dfd-3df6-4f15-a091-67457cdb571f"
    "/resource/66bcdacc-3d0e-46ad-9271-a5a76b1853d2/download/globalpowerplantdatabasev130.zip"
)
ZIP_NAME = "globalpowerplantdatabasev130.zip"
CSV_NAME = "global_power_plant_database.csv"

# WRI 的 primary_fuel 只有以下几种，逐一给出中文名（纯翻译，不改数值）。
FUEL_ZH = {
    "Coal": "煤",
    "Gas": "天然气",
    "Hydro": "水力",
    "Nuclear": "核能",
    "Oil": "石油",
    "Solar": "太阳能",
    "Wind": "风能",
    "Geothermal": "地热",
    "Petcoke": "石油焦",
    "Waste": "垃圾焚烧",
    "Biomass": "生物质",
    "Wave and Tidal": "潮汐与波浪能",
}


def _num(text):
    """WRI 的数字列有时写成 "290.0"、"2000.0"，能转就转，空就返回 None。"""
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return int(value) if value.is_integer() else value


class PowerPlantsCn(Source):
    info = SourceInfo(
        id="power_plants_cn",
        title="中国电厂（WRI 全球电厂数据库）",
        publisher="World Resources Institute（WRI）",
        homepage=DATASET_PAGE,
        license="CC BY 4.0（署名即可自由使用）",
        description=(
            "WRI 全球电厂数据库 v1.3.0（2022 年 1 月发布）中的中国电厂：名称、装机容量、"
            "经纬度、燃料类型、投产年份、业主与原始数据来源；只保留有经纬度的记录。"
            "容量为各电厂自报年份（year_of_capacity_data）的额定容量，单位兆瓦。"
            "该版数据库没有 status 与 source_id 字段，这两项一律为空。"
        ),
        used_for=["电厂点位", "能源结构", "装机容量", "碳排放与转型"],
    )

    def fetch(self, force: bool = False) -> None:
        """下载官方 v1.3 压缩包，并把包里的 CSV 解出来放到同一个 raw 目录。"""
        zip_path = self.download(ZIP_URL, ZIP_NAME, force=force, expect_binary=True)
        csv_path = self.raw_dir / CSV_NAME
        if force or not csv_path.exists():
            with zipfile.ZipFile(zip_path) as archive:
                member = "global_power_plant_database.csv"
                for name in archive.namelist():
                    if name.lower().endswith(".csv"):
                        member = name
                        break
                csv_path.parent.mkdir(parents=True, exist_ok=True)
                csv_path.write_bytes(archive.read(member))
            record_files(self.id, {
                CSV_NAME: {**file_record(csv_path, ZIP_URL), "extracted_from": ZIP_NAME}
            })

    def process(self) -> dict:
        path = self.raw_dir / CSV_NAME
        plants = []
        with path.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                country = (row.get("country") or "").strip()
                if country not in ("CHN", "China", "中国"):
                    continue
                lat = _num(row.get("latitude"))
                lon = _num(row.get("longitude"))
                if lat is None or lon is None:
                    continue  # 没有坐标的电厂无法落位，直接丢弃
                fuel = (row.get("primary_fuel") or "").strip()
                plants.append({
                    "name": (row.get("name") or "").strip(),
                    "country": (row.get("country_long") or country).strip(),
                    "country_code": country,
                    "capacity_mw": _num(row.get("capacity_mw")),
                    "latitude": lat,
                    "longitude": lon,
                    "fuel": fuel or None,
                    "fuel_zh": FUEL_ZH.get(fuel),
                    "technology": fuel or None,  # v1.3 的 primary_fuel 即新版的 technology
                    "status": None,  # 这一版数据库没有状态字段
                    "type": None,  # 这一版数据库没有类型字段
                    "source": (row.get("source") or "").strip() or None,
                    "source_id": None,  # 这一版数据库没有数字来源编号
                    "commissioning_year": _num(row.get("commissioning_year")),
                    "owner": (row.get("owner") or "").strip() or None,
                    "gppd_idnr": (row.get("gppd_idnr") or "").strip() or None,
                    "url": (row.get("url") or "").strip() or None,
                    "geolocation_source": (row.get("geolocation_source") or "").strip() or None,
                    "year_of_capacity_data": _num(row.get("year_of_capacity_data")),
                    "generation_gwh_2019": _num(row.get("generation_gwh_2019")),
                })

        years = [p["year_of_capacity_data"] for p in plants if p["year_of_capacity_data"]]
        span = f"{min(years)}–{max(years)}" if years else "中国记录未标注容量申报年份"
        return {
            "vintage": f"WRI 全球电厂数据库 v1.3.0（2022 年 1 月发布；{span}）",
            "plants": plants,
            "_files": [ZIP_NAME, CSV_NAME],
        }
