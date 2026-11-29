"""中国民用运输机场：吞吐量（民航局）＋ 坐标与三字码（OurAirports）。

两个公开来源合并：

* 中国民用航空局《2025年全国民用运输机场吞吐量排名》
  （统计信息栏目，2026 年 2 月 26 日发布）里的官方 xlsx，
  http://www.caac.gov.cn/XXGK/XXGK/TJSJ/202602/t20260226_230119.html
* OurAirports 机场数据库（公有领域），https://davidmegginson.github.io/ourairports-data/airports.csv

民航局表里的机场名是「城市/机场」形式的中文（「上海/浦东」「北京/首都」），OurAirports
用的是拉丁转写（「Shanghai Pudong International Airport」），两者之间需要一次匹配：
把中文名逐字转写成拼音（mozillazg/pinyin-data 的读音表，去声调后逐字组合），再与
OurAirports 的英文名、所在城市做相似度比对；少数机场的英文名是意译而不是转写
（首都→Capital、凤凰→Phoenix、天山→Diwopu、伊金霍洛→Ejin Horo、和平→Peace、
格尔木→Golmud、和田→Hotan），另有一张小的别名表补充。匹配不上的机场保留民航局的
吞吐量，坐标、代码留 null，不做任何估计。

吞吐量单位：旅客为人次，货邮为吨，起降为架次（均为 2025 年 1 月 1 日至 12 月 31 日累计）。
"""

from __future__ import annotations

import csv
import difflib
import itertools
import re
import shutil
from pathlib import Path

from ..core.fetch import file_record, record_files
from ..core.paths import ROOT
from ..core.source import Source, SourceInfo
from ._resource_util import num, xlsx_rows

CAAC_PAGE = "http://www.caac.gov.cn/XXGK/XXGK/TJSJ/202602/t20260226_230119.html"
CAAC_XLSX = "http://www.caac.gov.cn/XXGK/XXGK/TJSJ/202602/P020260226360830390937.xlsx"
OURAIRPORTS_URL = "https://davidmegginson.github.io/ourairports-data/airports.csv"
PINYIN_URL = "https://raw.githubusercontent.com/mozillazg/pinyin-data/master/pinyin.txt"

CAAC_NAME = "caac_airports.xlsx"
OURAIRPORTS_NAME = "airports.csv"
PINYIN_NAME = "pinyin.txt"

# 本地快照（与官方文件同源）：官方下载失败时退回它，保证管线仍可离线复现。
SNAPSHOT_DIR = ROOT.parent

# OurAirports 的 iso_region 用的是 GB/T 2260 两位省码，这里给出对应的省级行政区名。
PROVINCES = {
    "CN-11": "北京市", "CN-12": "天津市", "CN-13": "河北省", "CN-14": "山西省",
    "CN-15": "内蒙古自治区", "CN-21": "辽宁省", "CN-22": "吉林省", "CN-23": "黑龙江省",
    "CN-31": "上海市", "CN-32": "江苏省", "CN-33": "浙江省", "CN-34": "安徽省",
    "CN-35": "福建省", "CN-36": "江西省", "CN-37": "山东省", "CN-41": "河南省",
    "CN-42": "湖北省", "CN-43": "湖南省", "CN-44": "广东省", "CN-45": "广西壮族自治区",
    "CN-46": "海南省", "CN-50": "重庆市", "CN-51": "四川省", "CN-52": "贵州省",
    "CN-53": "云南省", "CN-54": "西藏自治区", "CN-61": "陕西省", "CN-62": "甘肃省",
    "CN-63": "青海省", "CN-64": "宁夏回族自治区", "CN-65": "新疆维吾尔自治区",
    "CN-71": "台湾省", "CN-81": "香港特别行政区", "CN-82": "澳门特别行政区",
}

# 英文名是意译而不是汉语拼音的机场（OurAirports 用的写法）。
ALIASES = {
    "首都": ["capital"],
    "凤凰": ["phoenix"],
    "天山": ["diwopu"],
    "伊金霍洛": ["ejinhoro"],
    "和平": ["peace"],
    "格尔木": ["golmud"],
    "和田": ["hotan"],
    "昆冈": ["hotan"],
    "呼和浩特": ["hohhot"],
    "古海": ["karamay"],
}

# 带声调的拼音字母 → 无声调拉丁字母。
TONE_MAP = str.maketrans({
    "ā": "a", "á": "a", "ǎ": "a", "à": "a",
    "ē": "e", "é": "e", "ě": "e", "è": "e", "ê": "e",
    "ī": "i", "í": "i", "ǐ": "i", "ì": "i",
    "ō": "o", "ó": "o", "ǒ": "o", "ò": "o",
    "ū": "u", "ú": "u", "ǔ": "u", "ù": "u",
    "ǖ": "u", "ǘ": "u", "ǚ": "u", "ǜ": "u", "ü": "u",
    "ń": "n", "ň": "n", "ǹ": "n", "ḿ": "m",
})

TOKEN_RE = re.compile(r"[a-z0-9]+")


def _toneless(text):
    """去掉声调，只留小写拉丁字母。"""
    return re.sub(r"[^a-z]", "", text.lower().translate(TONE_MAP))


def _readings(path):
    """读音表 → {汉字: [不带声调的读音, …]}。"""
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        code, _, rest = line.partition(":")
        try:
            ch = chr(int(code.strip()[2:], 16))
        except (ValueError, IndexError):
            continue
        sounds = []
        for part in rest.split("#")[0].strip().split(","):
            sound = _toneless(part)
            if sound and sound not in sounds:
                sounds.append(sound)
        if sounds:
            out[ch] = sounds
    return out


def _combos(text, readings, limit=16):
    """把一段汉字展开成若干可能的拼音（多音字取前几个读音的组合）。"""
    per_char = []
    for ch in text:
        sounds = []
        for sound in readings.get(ch, []):
            if sound not in sounds:
                sounds.append(sound)
        per_char.append(sounds[:3] or [""])
    out = []
    for combo in itertools.product(*per_char):
        out.append("".join(combo))
        if len(out) >= limit:
            break
    return out


_SIM_CACHE = {}


def _similarity(cand, tokens):
    """拼音与 OurAirports 词元的相似度：完全相同 1.0，是词元的一部分 0.97，否则按编辑距离。"""
    best = 0.0
    for tok in tokens:
        key = (cand, tok)
        score = _SIM_CACHE.get(key)
        if score is None:
            if cand == tok:
                score = 1.0
            elif len(cand) >= 3 and cand in tok:
                score = 0.97
            else:
                score = difflib.SequenceMatcher(None, cand, tok).ratio()
            _SIM_CACHE[key] = score
        if score > best:
            best = score
            if best == 1.0:
                break
    return best


def _split_name(name):
    """「上海/浦东」→ ("上海", "浦东")；「义乌」→ ("", "义乌")。"""
    if "/" in name:
        city, airport = name.split("/", 1)
        return city.strip(), airport.strip()
    return "", name.strip()


def _quality(row):
    """民航局表里的都是定期运输机场，带 IATA 三字码的记录更可能对得上。"""
    score = 0.0
    if row["iata"]:
        score += 0.4
    if row["icao"]:
        score += 0.2
    if row["scheduled"] == "yes":
        score += 0.3
    if row["type"] == "large_airport":
        score += 0.2
    elif row["type"] == "medium_airport":
        score += 0.1
    return score


def _int(text):
    value = num(text)
    return int(round(value)) if value is not None else None


def _float(text):
    return num(text)


class AirportsCn(Source):
    info = SourceInfo(
        id="airports_cn",
        title="中国民用运输机场（民航局吞吐量 × OurAirports 坐标）",
        publisher="中国民用航空局（CAAC）· OurAirports（公有领域）· mozillazg/pinyin-data（MIT，读音表）",
        homepage=CAAC_PAGE,
        license="政府公开信息（合理引用）；OurAirports 公有领域；pinyin-data MIT",
        description=(
            "2025 年（1 月 1 日至 12 月 31 日）全国民用运输机场的旅客吞吐量、货邮吞吐量"
            "与起降架次，及其在 OurAirports 中的坐标、IATA/ICAO 代码和英文名。"
            "旅客单位为人次，货邮单位为吨，起降单位为架次。"
            "中文机场名与 OurAirports 英文名的匹配依据是拼音转写与城市名的相似度，"
            "匹配不上的机场坐标留 null。"
        ),
        used_for=["机场点位", "客运与货运吞吐量", "枢纽机场", "城市等级"],
    )

    # ------------------------------------------------------------------ 下载

    def _cache(self, url, rel, snapshot, *, force=False, binary=True):
        """把文件放进 raw 目录：优先下载官方原件，失败时退回本地快照。"""
        dest = self.raw_dir / rel
        if dest.exists() and not force:
            return dest
        if not self.offline:
            try:
                return self.download(url, rel, force=force, expect_binary=binary)
            except Exception as exc:  # 网络不通、404、超时都退回本地快照
                print(f"      下载失败（{exc}），改用本地快照 {Path(snapshot).name}")
        src = Path(snapshot)
        if not src.exists():
            raise FileNotFoundError(f"{rel}：官方下载失败，本地快照也不存在：{src}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        record_files(self.id, {rel: {**file_record(dest, url), "note": "本地快照副本"}})
        return dest

    def fetch(self, force: bool = False) -> None:
        self._cache(CAAC_XLSX, CAAC_NAME, SNAPSHOT_DIR / CAAC_NAME, force=force)
        self._cache(OURAIRPORTS_URL, OURAIRPORTS_NAME, SNAPSHOT_DIR / OURAIRPORTS_NAME, force=force)
        try:
            self.download(PINYIN_URL, PINYIN_NAME, force=force)
        except Exception as exc:
            print(f"      读音表下载失败（{exc}）：机场匹配将退化（坐标多为 null）")

    # ------------------------------------------------------------------ 解析

    def _caac_rows(self):
        """读民航局 xlsx：表头在含「机场」的那一行，下一行是子表头，之后是数据。"""
        rows = list(xlsx_rows(self.raw_dir / CAAC_NAME))
        header_at = next((i for i, r in enumerate(rows) if "机场" in r.values()), None)
        if header_at is None:
            raise ValueError("民航局表里找不到表头行")
        out = []
        for row in rows[header_at + 2:]:
            name = (row.get("A") or "").strip()
            if not name or name == "合计" or name.startswith("注"):
                continue
            out.append({
                "name": name,
                "passenger_rank": _int(row.get("B")),
                "passengers": _int(row.get("C")),
                "passengers_prev": _int(row.get("D")),
                "passenger_growth_pct": num(row.get("E")),
                "cargo_rank": _int(row.get("F")),
                "cargo_tons": _float(row.get("G")),
                "cargo_tons_prev": _float(row.get("H")),
                "cargo_growth_pct": num(row.get("I")),
                "movement_rank": _int(row.get("J")),
                "movements": _int(row.get("K")),
                "movements_prev": _int(row.get("L")),
                "movement_growth_pct": num(row.get("M")),
            })
        return out

    def _ourairports_rows(self):
        """读 OurAirports 的中国机场：坐标、代码、英文名、所在城市。"""
        rows = []
        with (self.raw_dir / OURAIRPORTS_NAME).open(encoding="utf-8", errors="replace", newline="") as f:
            for row in csv.DictReader(f):
                if (row.get("iso_country") or "").strip() != "CN":
                    continue
                name = (row.get("name") or "").strip()
                municipality = (row.get("municipality") or "").strip()
                rows.append({
                    "name": name,
                    "municipality": municipality,
                    "iata": (row.get("iata_code") or "").strip(),
                    "icao": (row.get("icao_code") or "").strip(),
                    "lat": _float(row.get("latitude_deg")),
                    "lon": _float(row.get("longitude_deg")),
                    "region": (row.get("iso_region") or "").strip(),
                    "type": (row.get("type") or "").strip(),
                    "scheduled": (row.get("scheduled_service") or "").strip(),
                    "nt": TOKEN_RE.findall(name.lower().translate(TONE_MAP)),
                    "jn": re.sub(r"[^a-z0-9]", "", name.lower().translate(TONE_MAP)),
                    "mt": TOKEN_RE.findall(municipality.lower().translate(TONE_MAP)),
                    "jm": re.sub(r"[^a-z0-9]", "", municipality.lower().translate(TONE_MAP)),
                })
        return rows

    def _match(self, caac, oa, readings):
        """把民航局的机场名匹配到 OurAirports 的记录（先按机场名，再退回按城市）。"""
        pool = [r for r in oa if r["iata"] and r["type"] != "closed"]

        def candidates(city, airport):
            ap = _combos(airport, readings)
            cp = _combos(city, readings) if city else []
            for key, extra in ALIASES.items():
                if key in airport:
                    ap = ap + extra
                if city and key in city:
                    cp = cp + extra
            if not cp:
                cp = _combos(airport, readings)  # 单名机场（义乌、格尔木…）本身即城市
            return cp, ap

        pairs = []
        for row in caac:
            city, airport = _split_name(row["name"])
            cp, ap = candidates(city, airport)
            for idx, target in enumerate(pool):
                sa = max(_similarity(a, target["nt"] + [target["jn"]]) for a in ap)
                if sa < 0.75:
                    continue
                sc = max(_similarity(c, target["mt"] + [target["jm"]] + target["nt"]) for c in cp)
                pairs.append((2.2 * sa + 1.0 * sc + _quality(target), sa, row["name"], idx))
        pairs.sort(key=lambda p: (-p[0], -p[1], p[2], p[3]))

        matched = {}
        used = set()
        for score, sa, name, idx in pairs:
            if name in matched or idx in used:
                continue
            matched[name] = idx
            used.add(idx)

        for row in caac:
            name = row["name"]
            if name in matched:
                continue
            city, airport = _split_name(name)
            cp, _ap = candidates(city, airport)
            cands = []
            for idx, target in enumerate(pool):
                if idx in used:
                    continue
                sc = max(_similarity(c, target["mt"] + [target["jm"]] + target["nt"]) for c in cp)
                if sc >= 0.8:
                    cands.append((sc + _quality(target), sc, idx))
            cands.sort(key=lambda c: (-c[0], -c[1], c[2]))
            if not cands:
                continue
            if len(cands) > 1 and cands[0][0] - cands[1][0] <= 0.3:
                continue  # 城市里还有别的候选，不敢认领
            matched[name] = cands[0][2]
            used.add(cands[0][2])
        return matched, pool

    def process(self) -> dict:
        caac = self._caac_rows()
        oa = self._ourairports_rows()
        readings = {}
        pinyin_path = self.raw_dir / PINYIN_NAME
        if pinyin_path.exists():
            readings = _readings(pinyin_path)
        matched, pool = self._match(caac, oa, readings)

        airports = []
        for row in caac:
            city, _airport = _split_name(row["name"])
            target = pool[matched[row["name"]]] if row["name"] in matched else None
            airports.append({
                "name": row["name"],
                "name_en": target["name"] if target else None,
                "city": city or row["name"],
                "city_en": target["municipality"] if target else None,
                "province": PROVINCES.get(target["region"]) if target else None,
                "iata": target["iata"] if target else None,
                "icao": target["icao"] if target else None,
                "lat": target["lat"] if target else None,
                "lon": target["lon"] if target else None,
                "passengers": row["passengers"],
                "cargo_tons": row["cargo_tons"],
                "movements": row["movements"],
                "rank": row["passenger_rank"],
                "cargo_rank": row["cargo_rank"],
                "movements_rank": row["movement_rank"],
                "passengers_prev": row["passengers_prev"],
                "cargo_tons_prev": row["cargo_tons_prev"],
                "movements_prev": row["movements_prev"],
                "passenger_growth_pct": row["passenger_growth_pct"],
                "cargo_growth_pct": row["cargo_growth_pct"],
                "movement_growth_pct": row["movement_growth_pct"],
                "year": 2025,
            })
        airports.sort(key=lambda a: (a["rank"] is None, a["rank"] or 0))

        return {
            "vintage": "中国民用航空局《2025年全国民用运输机场吞吐量排名》（2026-02-26 发布，2025 年累计）",
            "units": {"passengers": "人次", "cargo_tons": "吨", "movements": "架次"},
            "airports": airports,
            "_files": [CAAC_NAME, OURAIRPORTS_NAME] + ([PINYIN_NAME] if readings else []),
        }
