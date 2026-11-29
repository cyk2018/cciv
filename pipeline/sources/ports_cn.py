"""全国港口吞吐量：交通运输部《2025年全国港口货物、集装箱吞吐量》。

来源是交通运输部综合规划司统计公报栏目里的原始统计表（2026 年 1 月 30 日发布）：

    页面 https://xxgk.mot.gov.cn/2020/jigou/zhghs/202601/t20260130_4199411.html
    原件 https://xxgk.mot.gov.cn/2020/jigou/zhghs/202601/P020260130498887936897.pdf

原表分两段：「1.沿海合计」与「2.内河合计」，每段先按省给小计（「辽 宁」这样的行），
再列出该省的主要港口（「其中：营口」「黄 骅」这样的行）。三个指标都是累计值加同比增速：
货物吞吐量（万吨）、集装箱吞吐量（万TEU）、外贸货物吞吐量（万吨）。

表里没有「内贸货物吞吐量」这一列，输出里的 inner_cargo 由已公布的两个数相减得到
（货物吞吐量 − 外贸货物吞吐量），province 里的 cargo_10k_tons 是该省沿海与内河两段
小计之和（分段的数另存为 coastal_*/inland_* 字段）。

本地另存有一份该表的纯文本快照（与上面的 PDF 同一张表），官方 PDF 取不到时用它解析。
"""

from __future__ import annotations

import re
import shutil

from ..core.fetch import file_record, record_files
from ..core.paths import ROOT
from ..core.source import Source, SourceInfo

MOT_PAGE = "https://xxgk.mot.gov.cn/2020/jigou/zhghs/202601/t20260130_4199411.html"
MOT_PDF = "https://xxgk.mot.gov.cn/2020/jigou/zhghs/202601/P020260130498887936897.pdf"

PDF_NAME = "mot_ports_2025.pdf"
TXT_NAME = "mot_ports_2025.txt"
MEASUREMENT_YEAR = 2025

# 本地快照：与官方 PDF 同一张统计表的纯文本，官方取不到时用它。
SNAPSHOT_DIR = ROOT.parent

# 交通运输部表里的省名 → 省级行政区全名。
PROVINCES = {
    "辽宁": "辽宁省", "河北": "河北省", "天津": "天津市", "山东": "山东省",
    "上海": "上海市", "江苏": "江苏省", "浙江": "浙江省", "福建": "福建省",
    "广东": "广东省", "广西": "广西壮族自治区", "海南": "海南省",
    "黑龙江": "黑龙江省", "安徽": "安徽省", "江西": "江西省", "河南": "河南省",
    "湖北": "湖北省", "湖南": "湖南省", "重庆": "重庆市", "四川": "四川省",
    "贵州": "贵州省", "云南": "云南省",
}

HEADER_SKIP = {
    "港口货物、集装箱吞吐量", "港口", "货物吞吐量", "（万吨）", "集装箱吞吐量",
    "（万TEU）", "外贸货物吞吐量", "自年初", "同比增速", "(%)", "累计",
}

# 数字区的起点：两个以上空格之后才是数字（表里用空格对齐各列）。
NUM_START = re.compile(r"\s{2,}(?=[-\d…–])")


def _clean_name(text):
    """表里的名字用空格（全角或半角）补齐对齐，去掉即可；「其中：」是港口标记。"""
    name = text.strip().replace("　", "").replace(" ", "").replace("\t", "")
    if name.startswith("其中："):
        name = name[3:]
    return name


def _tokens(text):
    """把数字区切成记号：千分位空格（1 833 806）算一个数，其余按空格分开。"""
    raw = text.split()
    out = []
    i = 0
    while i < len(raw):
        tok = raw[i]
        if re.fullmatch(r"\d{1,3}", tok) and i + 1 < len(raw) and re.fullmatch(r"\d{3}", raw[i + 1]):
            merged = tok
            i += 1
            while i < len(raw) and re.fullmatch(r"\d{3}", raw[i]):
                merged += " " + raw[i]
                i += 1
            out.append(merged)
            continue
        out.append(tok)
        i += 1
    return out


def _cell(token):
    """一个记号 → 数值；「…」「–」是原文的占位符（数据不足或不宜比较），记为 None。"""
    if re.fullmatch(r"-?\d{1,3}( \d{3})+", token):
        return float(token.replace(" ", ""))
    if re.fullmatch(r"-?\d+(\.\d+)?", token):
        return float(token)
    return None


def _rows_from_flat(text):
    """从「一行一行」的纯文本快照里读出 (港口名, 六个单元格)。"""
    for line in text.splitlines():
        line = line.rstrip()
        if not line.strip() or line.strip().startswith("注"):
            continue
        match = NUM_START.search(line)
        if not match:
            continue
        name = _clean_name(line[:match.start()])
        tokens = _tokens(line[match.start():])
        if not name or not tokens:
            continue
        yield name, tokens


def _rows_from_pdf(text):
    """从 PDF 抽出的文本里读出 (港口名, 六个单元格)：PDF 里每个单元格单独一行。"""
    pending = None
    skipping = False
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("====="):
            skipping = False
            continue
        if line.startswith("注"):
            skipping = True
            continue
        if skipping:
            continue
        if re.sub(r"\s", "", line) in HEADER_SKIP:
            continue
        if re.search(r"[一-鿿]", line):
            if pending is not None:
                yield pending[0], pending[1]
            pending = (_clean_name(line), [])
            continue
        if pending is None or len(pending[1]) >= 6:
            continue  # 页码之类的多余行
        pending[1].extend(_tokens(line))
    if pending is not None:
        yield pending[0], pending[1]


def _pdf_text(path):
    """读 PDF 文本（需要 pymupdf）；没有这个库就返回 None，改用纯文本快照。"""
    try:
        import pymupdf
    except ImportError:
        try:
            import fitz as pymupdf
        except ImportError:
            return None
    doc = pymupdf.open(path)
    parts = []
    for index, page in enumerate(doc):
        parts.append(f"===== PAGE {index + 1} =====")
        parts.append(page.get_text())
    doc.close()
    return "\n".join(parts)


class PortsCn(Source):
    info = SourceInfo(
        id="ports_cn",
        title="全国港口货物与集装箱吞吐量（交通运输部）",
        publisher="中华人民共和国交通运输部（综合规划司）",
        homepage=MOT_PAGE,
        license="政府公开信息（合理引用）",
        description=(
            "2025 年 1—12 月全国港口货物吞吐量、集装箱吞吐量与外贸货物吞吐量，"
            "按沿海（1.沿海合计）与内河（2.内河合计）两段给出分省小计和主要港口明细。"
            "货物与外贸货物单位为万吨，集装箱单位为万TEU，累计值并附同比增速（%）。"
            "表中的「–」表示不宜比较、「…」表示不足最小单位数，均记为空；"
            "inner_cargo（内贸货物吞吐量）由货物吞吐量减外贸货物吞吐量得到。"
        ),
        used_for=["港口吞吐量", "分省外贸依存", "沿海与内河", "港口城市"],
    )

    def fetch(self, force: bool = False) -> None:
        """下载交通运输部的原始统计表；官方 PDF 取不到时用本地纯文本快照。"""
        pdf_path = self.raw_dir / PDF_NAME
        if not (pdf_path.exists() and not force):
            if not self.offline:
                try:
                    self.download(MOT_PDF, PDF_NAME, force=force, expect_binary=True)
                except Exception as exc:
                    print(f"      官方统计表下载失败（{exc}），改用本地快照 {TXT_NAME}")
            if not pdf_path.exists():
                snapshot = SNAPSHOT_DIR / TXT_NAME
                if not snapshot.exists():
                    raise FileNotFoundError(f"{TXT_NAME}：官方下载失败，本地快照也不存在：{snapshot}")
                txt_path = self.raw_dir / TXT_NAME
                txt_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(snapshot, txt_path)
                record_files(self.id, {
                    TXT_NAME: {**file_record(txt_path, MOT_PAGE), "note": "本地快照副本（官方 PDF 的纯文本）"}
                })

    def _rows(self):
        """读出 (港口名, 六个单元格)；优先用官方 PDF，没有 PDF 或没有解析库就用纯文本快照。"""
        pdf_path = self.raw_dir / PDF_NAME
        if pdf_path.exists():
            text = _pdf_text(pdf_path)
            if text:
                rows = list(_rows_from_pdf(text))
                if rows:
                    return rows, PDF_NAME
        txt_path = self.raw_dir / TXT_NAME
        if not txt_path.exists():
            raise FileNotFoundError(f"{self.raw_dir} 里既没有 {PDF_NAME} 也没有 {TXT_NAME}")
        return list(_rows_from_flat(txt_path.read_text(encoding="utf-8"))), TXT_NAME

    def process(self) -> dict:
        rows, used_file = self._rows()

        section = None
        province = None
        national = None
        sections = {}
        province_rows = {}
        ports = []

        for name, tokens in rows:
            cells = [_cell(t) for t in tokens][:6]
            cells += [None] * (6 - len(cells))
            if len(cells) > 6:
                continue
            if name == "全国总计":
                national = cells
                continue
            if name.endswith("沿海合计"):
                section = "沿海"
                sections[section] = cells
                continue
            if name.endswith("内河合计"):
                section = "内河"
                sections[section] = cells
                continue
            if name in PROVINCES:
                province = name
                province_rows.setdefault(name, {})[section] = cells
                continue
            if province is None:
                continue
            cargo, container, outer = cells[0], cells[2], cells[4]
            ports.append({
                "name": name,
                "province": PROVINCES[province],
                "section": section,
                "year": MEASUREMENT_YEAR,
                "cargo_10k_tons": cargo,
                "cargo_growth_pct": cells[1],
                "container_10k_teu": container,
                "container_growth_pct": cells[3],
                "outer_cargo": outer,
                "outer_cargo_growth_pct": cells[5],
                "inner_cargo": (cargo - outer) if (cargo is not None and outer is not None) else None,
            })

        provinces = []
        for name, parts in province_rows.items():
            coastal = parts.get("沿海") or [None] * 6
            inland = parts.get("内河") or [None] * 6
            cargo = sum(v for v in (coastal[0], inland[0]) if v is not None) or None
            container = sum(v for v in (coastal[2], inland[2]) if v is not None) or None
            outer = sum(v for v in (coastal[4], inland[4]) if v is not None) or None
            provinces.append({
                "name": PROVINCES[name],
                "cargo_10k_tons": cargo,
                "container_10k_teu": container,
                "outer_cargo": outer,
                "inner_cargo": (cargo - outer) if (cargo is not None and outer is not None) else None,
                "coastal_cargo_10k_tons": coastal[0],
                "coastal_container_10k_teu": coastal[2],
                "inland_cargo_10k_tons": inland[0],
                "inland_container_10k_teu": inland[2],
            })
        provinces.sort(key=lambda p: -(p["cargo_10k_tons"] or 0))

        nat = {
            "cargo_10k_tons": national[0] if national else None,
            "cargo_growth_pct": national[1] if national else None,
            "container_10k_teu": national[2] if national else None,
            "container_growth_pct": national[3] if national else None,
            "outer_cargo": national[4] if national else None,
            "outer_cargo_growth_pct": national[5] if national else None,
        }
        if national and national[0] is not None and national[4] is not None:
            nat["inner_cargo"] = national[0] - national[4]

        files = [used_file]
        if used_file != PDF_NAME and (self.raw_dir / PDF_NAME).exists():
            files.append(PDF_NAME)

        return {
            "vintage": "交通运输部《2025年全国港口货物、集装箱吞吐量》（2026-01-30 发布，2025 年 1—12 月累计）",
            "units": {
                "cargo_10k_tons": "万吨",
                "container_10k_teu": "万TEU",
                "outer_cargo": "万吨（外贸货物吞吐量）",
                "inner_cargo": "万吨（内贸货物吞吐量＝货物吞吐量−外贸货物吞吐量）",
            },
            "national": nat,
            "sections": {
                "沿海": {
                    "cargo_10k_tons": sections.get("沿海", [None] * 6)[0],
                    "container_10k_teu": sections.get("沿海", [None] * 6)[2],
                },
                "内河": {
                    "cargo_10k_tons": sections.get("内河", [None] * 6)[0],
                    "container_10k_teu": sections.get("内河", [None] * 6)[2],
                },
            },
            "ports": ports,
            "provinces": provinces,
            "_files": files,
        }
