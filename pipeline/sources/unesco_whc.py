"""位于中国的世界遗产（UNESCO 世界遗产编号），取自 Wikidata 的 SPARQL 端点。

UNESCO 官网（whc.unesco.org）有 Cloudflare 保护，直接抓取会返回 403，
所以改用 Wikidata 官方的 SPARQL 端点查询：

    https://query.wikidata.org/sparql?format=json&query=...

查询模板（来自任务说明，已验证可用，8 秒内返回）：

    SELECT ?item ?itemLabel ?coord ?whid ?date WHERE {
      ?item wdt:P757 ?whid .
      ?item wdt:P17 wd:Q148 .
      OPTIONAL { ?item wdt:P625 ?coord . }
      OPTIONAL { ?item wdt:P571 ?date . }
      SERVICE wikibase:label { bd:serviceParam wikibase:language "zh,en". }
    }

在此基础上做了三处收紧，都只是让「世界遗产」这件事更准确，数据本身仍来自
Wikidata，没有加工或补写：

* `?item wdt:P1435 wd:Q9259`（heritage designation = World Heritage Site）：
  P757 在 Wikidata 上也被用于其它名录，只加 P757 会把「全国重点文物保护单位」
  等条目一起带进来；加上这一句才是真正被列为世界遗产的条目。
* `?item rdfs:label ?enLabel`（lang = en）：补上英文标签，英文标签单独取，
  不依赖标签服务的回退顺序。
* `?item wdt:P361 ?parent`（part of）：同一个 UNESCO 编号在 Wikidata 里可能
  对应好几个条目（例如「澳门历史城区」的各个组成部分），用它挑出那条
  「本身不是别的遗产地的组成部分」的条目。

请求必须带 User-Agent（Wikidata 的使用条款要求），并接受
application/sparql-results+json。

`since` 取自 P571（inception，条目的起始时间）。Wikidata 并没有为这些条目
保存「列入世界遗产名录的年份」，所以多数条目的 `since` 是 null——不编造。
"""

from __future__ import annotations

import json
import re
from urllib.parse import quote

from ..core.source import Source, SourceInfo

ENDPOINT = "https://query.wikidata.org/sparql"
RAW_FILE = "wikidata_whc_cn.json"

QUERY = """SELECT ?item ?itemLabel ?enLabel ?coord ?whid ?incep ?parent WHERE {
  ?item wdt:P757 ?whid .
  ?item wdt:P17 wd:Q148 .
  ?item wdt:P1435 wd:Q9259 .
  OPTIONAL { ?item wdt:P625 ?coord . }
  OPTIONAL { ?item wdt:P571 ?incep . }
  OPTIONAL { ?item wdt:P361 ?parent . }
  OPTIONAL { ?item rdfs:label ?enLabel . FILTER(lang(?enLabel)="en") }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "zh". }
}"""

HEADERS = {
    "User-Agent": "cciv/1.0 (China civ map; open-data build)",
    "Accept": "application/sparql-results+json",
}

# Wikidata 的坐标写法是 Point(<lon> <lat>)，注意经度在前。
COORD_RE = re.compile(r"Point\(\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)\s*\)")

# 没有任何标签的条目在 Wikidata 上只显示成 Q 编号（例如 Q9696155）。
QID_RE = re.compile(r"^Q\d+$")


def parse_coord(text: str | None) -> tuple[float, float] | None:
    """'Point(116.39 39.91)' → (lon, lat)；解析不出来就返回 None。"""
    if not text:
        return None
    m = COORD_RE.search(text)
    if not m:
        return None
    try:
        return float(m.group(1)), float(m.group(2))
    except ValueError:
        return None


def _year(text: str | None) -> int | None:
    """'1420-01-01T00:00:00Z' → 1420。公元前记为负数。"""
    if not text:
        return None
    head = text.lstrip("-").split("-", 1)[0]
    try:
        year = int(head)
    except ValueError:
        return None
    return -year if text.startswith("-") else year


def _rank(candidate: dict) -> tuple:
    """同一 UNESCO 编号下挑代表条目的顺序：先要「本身不是别的遗产地的组成部分」。"""
    return (
        1 if candidate["parent"] else 0,
        0 if candidate["lon"] is not None else 1,
        0 if candidate["since"] is not None else 1,
    )


class UnescoWhc(Source):
    info = SourceInfo(
        id="unesco_whc",
        title="中国境内的世界遗产（Wikidata / UNESCO 编号 P757）",
        publisher="Wikidata 贡献者（CC0），UNESCO 世界遗产名录为编号依据",
        homepage="https://www.wikidata.org/ / https://whc.unesco.org/",
        license="CC0 1.0（Wikidata 数据为自由许可）",
        description=(
            "带有 UNESCO 世界遗产编号（P757）、被列为世界遗产（P1435 = Q9259）、"
            "国家为中华人民共和国（P17 = Q148）的条目，含中文名、英文名、坐标与起始时间。"
            "同一个 UNESCO 编号在 Wikidata 上对应多个条目时，取「本身不是别的遗产地的组成部分」的那一条；"
            "编号不同的条目（例如 1004 / 1004bis / 1004ter）全部保留。"
        ),
        used_for=["世界遗产地标", "奇迹地图 monument 图层"],
    )

    def fetch(self, force: bool = False) -> None:
        url = f"{ENDPOINT}?format=json&query={quote(QUERY)}"
        self.download(url, RAW_FILE, force=force, headers=HEADERS)

    def process(self) -> dict:
        payload = json.loads((self.raw_dir / RAW_FILE).read_text(encoding="utf-8"))
        rows = (payload.get("results") or {}).get("bindings") or []

        # 一个 UNESCO 编号 = 一处遗产地。先按编号收集候选，再挑代表条目。
        groups: dict[str, list[dict]] = {}
        for b in rows:
            whid = (b.get("whid") or {}).get("value")
            item = (b.get("item") or {}).get("value")
            if not whid or not item:
                continue
            coord = parse_coord((b.get("coord") or {}).get("value"))
            groups.setdefault(whid, []).append({
                "item": item.rsplit("/", 1)[-1],
                "name": (b.get("itemLabel") or {}).get("value"),
                "name_en": (b.get("enLabel") or {}).get("value"),
                "lon": coord[0] if coord else None,
                "lat": coord[1] if coord else None,
                "since": _year((b.get("incep") or {}).get("value")),
                "parent": (b.get("parent") or {}).get("value"),
            })

        sites = []
        for whid, cand in groups.items():
            best = sorted(cand, key=_rank)[0]
            name = best["name"]
            name_en = best["name_en"]
            if not name_en:
                for c in cand:
                    if c["name_en"]:
                        name_en = c["name_en"]
                        break
            lang = "zh"
            if not name or QID_RE.match(name):
                # 没有中文标签的条目只剩 Q 编号（例如 Q17993813 新疆天山）。
                # 丢掉它就少了一处真实存在的遗产地，所以退回英文标签并注明。
                if not name_en:
                    continue
                name = name_en
                lang = "en"
            since = best["since"]
            if since is None:
                years = [c["since"] for c in cand if c["since"] is not None]
                since = min(years) if years else None
            sites.append({
                "whid": whid,
                "name": name,
                "name_en": name_en,
                "name_lang": lang,
                "lon": best["lon"],
                "lat": best["lat"],
                "since": since,
                "item": best["item"],
            })

        sites.sort(key=lambda s: (int(re.match(r"\d+", s["whid"]).group()), s["whid"]))
        return {
            "vintage": "Wikidata 世界遗产名录（UNESCO 编号 P757）查询快照",
            "sites": sites,
            "_files": [RAW_FILE],
        }
