"""Administrative boundaries of the People's Republic of China.

Source: DataV.GeoAtlas (阿里云 DataV 地图选择器), which serves the official
administrative divisions of the People's Republic of China as GeoJSON with
6-digit adcodes.  No API key, no registration.

The national file (100000_full.json) carries the 34 province-level outlines
plus the nine-dash line (100000_JD); every province file carries its
prefecture-level cities, and every city file its county-level districts.
"""

from __future__ import annotations

import json
import urllib.error
from concurrent.futures import ThreadPoolExecutor

from ..core.fetch import file_record, record_files
from ..core.source import Source, SourceInfo

BASE = "https://geo.datav.aliyun.com/areas_v3/bound/"

NATIONAL = "100000"
MUNICIPALITIES = ("110000", "120000", "310000", "500000")
SPECIAL = ("710000", "810000", "820000")


def _rings(geom):
    t, c = geom["type"], geom["coordinates"]
    polys = [c] if t == "Polygon" else c if t == "MultiPolygon" else []
    return [[(round(x, 5), round(y, 5)) for x, y in ring] for poly in polys for ring in poly]


def _kind(code):
    if code in MUNICIPALITIES:
        return "municipality"
    if code in SPECIAL:
        return "special"
    if code[:2] in ("15", "65"):
        return "autonomous"
    if code[:2] in ("71", "81", "82"):
        return "special"
    return "province"


class DatavBoundariesCn(Source):
    info = SourceInfo(
        id="datav_boundaries_cn",
        title="全国行政区划边界（DataV.GeoAtlas）",
        publisher="DataV.GeoAtlas / 阿里云（区划代码来自民政部）",
        homepage="https://geo.datav.aliyun.com/areas_v3/bound/100000_full.json",
        license="可免费使用，需署名（公开行政区划代码）",
        description=(
            "中华人民共和国 34 个省级行政区的轮廓（含台湾、香港、澳门与南海诸岛），"
            "地级行政区，以及 2848 个县级行政区的 GeoJSON 边界。"
        ),
        used_for=["陆地与水域", "省与县市区边界", "城市落位", "九段线"],
    )

    def _download(self, name):
        """Fetch one boundary file (parallel; the manifest is written once at the end)."""
        import urllib.request

        target = self.raw_dir / name
        if target.exists() and target.stat().st_size > 0:
            return
        url = BASE + name
        req = urllib.request.Request(url, headers={"User-Agent": "cciv/1.0 (China civ map; open-data build)"})
        tmp = target.with_suffix(".part")
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                tmp.write_bytes(r.read())
        except urllib.error.HTTPError as exc:
            # Taiwan / Hong Kong / Macau have no _full.json (no sub-divisions).
            exc.close()
            tmp.unlink(missing_ok=True)
            return
        tmp.replace(target)

    def fetch(self, force=False):
        if force:
            for p in self.raw_dir.glob("*.json"):
                p.unlink()
        self._download(NATIONAL + "_full.json")
        national = json.loads((self.raw_dir / (NATIONAL + "_full.json")).read_text(encoding="utf-8"))
        provinces = [str(f["properties"]["adcode"]) for f in national["features"]
                     if f["properties"].get("level") == "province"]
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(self._download, [c + "_full.json" for c in provinces]))

        city_codes = []
        for code in provinces:
            path = self.raw_dir / (code + "_full.json")
            if not path.exists():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            city_codes += [str(f["properties"]["adcode"]) for f in data["features"]
                           if f["properties"].get("level") == "city"]
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(self._download, [c + "_full.json" for c in city_codes]))

        records = {}
        for p in sorted(self.raw_dir.glob("*.json")):
            if p.name == "manifest.json":
                continue
            records[p.name] = file_record(p, BASE + p.name)
        record_files(self.id, records)

    def process(self):
        national = json.loads((self.raw_dir / (NATIONAL + "_full.json")).read_text(encoding="utf-8"))

        provinces = {}
        prefectures = {}
        counties = {}
        outline = []
        nine_dash = []

        for feat in national["features"]:
            props = feat["properties"]
            code = str(props.get("adcode"))
            if code == NATIONAL + "_JD":
                nine_dash = _rings(feat["geometry"])
                continue
            if props.get("level") != "province":
                continue
            rings = _rings(feat["geometry"])
            provinces[code] = {
                "code": code,
                "name": props["name"],
                "center": props.get("center"),
                "rings": rings,
                "kind": _kind(code),
            }
            outline.extend(rings)

        for code in sorted(provinces):
            path = self.raw_dir / (code + "_full.json")
            if not path.exists():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            for feat in data["features"]:
                props = feat["properties"]
                level = props.get("level")
                ccode = str(props.get("adcode"))
                if level == "city":
                    prefectures[ccode] = {
                        "code": ccode,
                        "name": props["name"],
                        "center": props.get("center"),
                        "rings": _rings(feat["geometry"]),
                        "province": code,
                        "has_counties": bool(props.get("childrenNum")),
                    }
                elif level == "district":
                    counties[ccode] = {
                        "code": ccode,
                        "name": props["name"],
                        "center": props.get("center"),
                        "rings": _rings(feat["geometry"]),
                        "province": code,
                        "prefecture": code,
                    }

        for code, pref in list(prefectures.items()):
            path = self.raw_dir / (code + "_full.json")
            if not path.exists():
                counties[code] = {
                    "code": code,
                    "name": pref["name"],
                    "center": pref["center"],
                    "rings": pref["rings"],
                    "province": pref["province"],
                    "prefecture": code,
                }
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            for feat in data["features"]:
                props = feat["properties"]
                if props.get("level") != "district":
                    continue
                ccode = str(props.get("adcode"))
                counties[ccode] = {
                    "code": ccode,
                    "name": props["name"],
                    "center": props.get("center"),
                    "rings": _rings(feat["geometry"]),
                    "province": pref["province"],
                    "prefecture": code,
                }

        return {
            "vintage": "DataV.GeoAtlas 行政区划边界（2024 年区划代码）",
            "national": {"outline": outline, "nine_dash": nine_dash},
            "provinces": provinces,
            "prefectures": prefectures,
            "counties": counties,
            "_files": [p.name for p in sorted(self.raw_dir.glob("*.json")) if p.name != "manifest.json"],
        }

