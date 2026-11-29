"""sources.json – the Almanac's bibliography, generated from the registry + manifests.

Each source cites only the raw files its latest process() used (interim "files"),
or every manifest entry if it did not say.  Statistical publications that this
project transcribed by hand are appended as reference entries (no raw files).
"""

from ..core.fetch import read_manifest
from ..core.store import load_interim_payload, write_web
from ..sources import SOURCES

REQUIRES: list[str] = []
PRODUCES = ["sources.json"]
RUN_LAST = True

# Hand-transcribed statistical publications: cited by the web data but not downloaded by a Source.
REFERENCE = [
    {
        "id": "fifth_economic_census", "title": "第五次全国经济普查公报（第三号）——批发和零售业",
        "publisher": "国家统计局", "homepage": "https://www.stats.gov.cn/", "license": "政府公开信息（合理引用）",
        "description": "批发和零售业企业法人单位从业人员按行业中类分组：批发业 2 993.3 万人、零售业 2 332.4 万人，"
                       "合计 5 325.7 万人。本项目按此比例把七普的「批发和零售业」拆成批发业与零售业两个行业键。",
        "vintage": "2023 年普查", "files": [],
    },
    {
        "id": "cciv", "title": "cciv 派生数据", "publisher": "本项目（由上述来源计算）",
        "homepage": "", "license": "MIT（代码）",
        "description": "由行政边界、高程、土地覆盖与统计资料派生的六边形归属、代表格子、地图标注、"
                       "行业就业结构与街区区位商。", "vintage": "2026-11", "files": [],
    },
]


def build() -> None:
    out = []
    for s in SOURCES:
        try:
            payload = load_interim_payload(s.id)
        except FileNotFoundError:
            payload = {}
        manifest = read_manifest(s.id)
        # Raw files the latest process() said it used, else cite every manifest entry.
        # Paths are normalized because Windows globs return backslashes.
        used = payload.get("files")
        used = None if used is None else sorted({str(f).replace("\\", "/") for f in used})
        names = [f for f in sorted(manifest) if f != "manifest.json"] if used is None else [f for f in used if f in manifest]
        if used is not None:
            missing = [f for f in used if f not in manifest]
            if missing:
                print(f"    ! {s.id}: {len(missing)} used file(s) missing from manifest")
        files = [
            {"file": name, "url": m["url"], "retrieved": m["retrieved"], "sha256": m["sha256"], "bytes": m["bytes"]}
            for name in names
            for m in [manifest[name]]
        ]
        vintage = payload.get("vintage")
        info = s.info.to_dict()
        out.append({**info, "vintage": vintage, "files": files})
    known = {s["id"] for s in out}
    out.extend(r for r in REFERENCE if r["id"] not in known)
    write_web("sources.json", out)
