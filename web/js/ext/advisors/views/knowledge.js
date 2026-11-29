// Knowledge advisor: science and culture employment, universities and their research spending.
import { esc, fin, ratio, colorScale, robustDomain, RAMPS } from "../core/util.js";
import { money, pct, int, count3, fmtShort } from "../core/fmt.js";
import { barList, rampLegend } from "../core/charts.js";
import { createScatter } from "../core/scatter.js";
import { section, tiles, segmented, mapPicker, sourcesHtml, topBy } from "../core/view.js";
import { rowsHighlight } from "../core/data.js";
import { scienceLens } from "../core/lenses.js";

const MIN_POP = 100000;

export function mount(ctx) {
  const { app, data, el, link } = ctx;
  const n = data.nat;
  const nation = app.data.nation;
  const { states, metros, counties } = data.levels;
  const sci = nation.yields?.find((y) => y.key === "science");
  const cul = nation.yields?.find((y) => y.key === "culture");
  const sciTotal = n.yields?.science, culTotal = n.yields?.culture;
  const sciShare = ratio(sciTotal, n.employed);
  const culShare = ratio(culTotal, n.employed);
  const uniTotal = states.rows.reduce((a, r) => a + (r.v.universities || 0), 0);
  const uniRows = states.rows.filter((r) => fin(r.v.universities)).sort((a, b) => b.v.universities - a.v.universities);
  const rdTotal = states.rows.reduce((a, r) => a + (r.v.rd_expenditure || 0), 0);
  const rdRows = states.rows.filter((r) => fin(r.v.rd_expenditure)).sort((a, b) => b.v.rd_expenditure - a.v.rd_expenditure);
  const topRd = rdRows.slice(0, 4).map((r) => r.name).join("、");

  el.insertAdjacentHTML("beforeend", tiles([
    { label: "科技从业者", value: count3(sciTotal), sub: `占就业人口的 ${pct(sciShare)}`, color: sci?.color },
    { label: "文教从业者", value: count3(culTotal), sub: `占就业人口的 ${pct(culShare)}`, color: cul?.color },
    { label: "普通高等学校在校生", value: `${count3(uniTotal)} 万人`, sub: `${uniRows.length} 个省级行政区合计` },
  ]));

  // --- the map -----------------------------------------------------------------------------------------------------
  const mapRow = document.createElement("div");
  mapRow.className = "adv-sec adv-mapsec";
  el.appendChild(mapRow);
  const picker = mapPicker(ctx, mapRow, {
    value: "science",
    options: [
      { value: "science", label: "科研岗位", lens: () => scienceLens(data) },
      { value: "sci_lens", label: "科技人数", lens: () => "science_jobs" },
      { value: "cul_lens", label: "文教人数", lens: () => "culture_jobs" },
      { value: "uni_lens", label: "高等学校", lens: () => "universities" },
      { value: "terrain", label: "地形", lens: () => null },
    ],
  });

  // --- science share -----------------------------------------------------------------------------------------------
  const sBody = section(el, { title: "科研岗位集中在哪", note: `科研岗位指科学研究和技术服务业、信息传输软件和信息技术服务业的从业人员。按占本地就业人口的比重排名，仅纳入 ${count3(MIN_POP)} 人以上的地区；切换「人数」看绝对规模。` });
  let sLevel = "metros", sMode = "share";
  const sCtl = document.createElement("div");
  sCtl.className = "adv-row";
  sBody.appendChild(sCtl);
  segmented(sCtl, { label: "地区", value: sLevel, options: [{ value: "metros", label: "县级单位" }, { value: "states", label: "省份" }], onChange: (v) => { sLevel = v; drawSci(); } });
  segmented(sCtl, { label: "排序依据", value: sMode, options: [{ value: "share", label: "就业占比" }, { value: "abs", label: "从业人数" }], onChange: (v) => { sMode = v; drawSci(); } });
  const sHost = document.createElement("div");
  sBody.appendChild(sHost);
  const lvS = () => (sLevel === "metros" ? metros : states);
  const shareOf = (r) => ratio(r.v.y_science, r.v.employed);
  function drawSci() {
    sHost.innerHTML = "";
    const lv = lvS();
    const rows = lv.rows.filter((r) => fin(r.v.y_science) && (sLevel === "states" || (r.v.population || 0) >= MIN_POP));
    const list = sMode === "abs" ? topBy(rows, (r) => r.v.y_science, { n: 12 }) : topBy(rows, shareOf, { n: 12 });
    const max = Math.max(...list.map((x) => x.v));
    barList(sHost, {
      rank: true, max, ariaLabel: "科研岗位领先的地区",
      rows: list.map((x) => ({
        key: x.r.key, label: x.r.name, sub: sMode === "abs" ? pct(shareOf(x.r)) : `全国 ${pct(sciShare)}`,
        value: x.v, text: sMode === "abs" ? count3(x.v) : pct(x.v), color: sci?.color,
      })),
      onHover: (r) => link.hover(r ? rowsHighlight(lv, [r.row]) : null),
      onClick: (r) => lv.focus(r.row),
    });
  }
  drawSci();

  // --- universities --------------------------------------------------------------------------------------------------
  const uBody = section(el, { title: "高校与科研经费", note: "各省普通高等学校在校学生数与「高等学校」R&D 经费内部支出。经费是各省所有高校的合计，不是单所学校排名：少数省份的经费就占了全国的绝大部分。" });
  const uRows = uniRows;
  barList(uBody, {
    rank: true, max: Math.max(...uRows.map((r) => r.v.universities)), ariaLabel: "各省份普通高等学校在校学生数",
    rows: uRows.map((r) => {
      return { key: r.key, label: r.name, value: r.v.universities, text: `${count3(r.v.universities)} 万人`, sub: fin(r.v.rd_expenditure) ? `R&D ${r.v.rd_expenditure.toFixed(1)} 亿元` : "", color: "#5fa8e0" };
    }),
    onHover: (r) => link.hover(r ? rowsHighlight(states, [r.row]) : null),
    onClick: (r) => states.focus(r.row),
  });
  uBody.insertAdjacentHTML("beforeend", `<p class="adv-note">${rdRows.length ? `有数据的 ${rdRows.length} 个省级行政区合计 R&D 经费 ${rdTotal.toFixed(1)} 亿元` : "分省 R&D 经费暂缺"}；${topRd ? `经费最集中的是${topRd}。` : ""}经费是各省合计，不能反推单所学校。</p>`);

  // --- science vs output ---------------------------------------------------------------------------------------------
  if (counties) {
    const pBody = section(el, { title: "科研与产出", note: "每个点是一个县级单位：横轴为人均 GDP，纵轴为科研岗位占就业的比重，点的大小表示人口，颜色表示城镇化率。科研岗位多的通常是人均产出高的城区，但也有靠高校或军工院所撑起比例的小城市。" });
    const scDomain = robustDomain(metros.rows.map((r) => r.v.urban_rate), 0.02) || [0.3, 0.9];
    const scColor = colorScale({ type: "seq", domain: scDomain, ramp: RAMPS.seq });
    const scatter = createScatter(pBody, {
      height: 310,
      points: metros.rows.filter((r) => fin(r.v.gdp_pc) && fin(shareOf(r))).map((r) => ({ key: r.key, x: r.v.gdp_pc, y: shareOf(r), s: r.v.population, c: r.v.urban_rate, label: r.name, sub: r.sub, row: r })),
      x: { label: "人均 GDP", fmt: money, log: true },
      y: { label: "科研岗位占比", fmt: (v) => fmtShort("pct", v) },
      size: { label: "人口", fmt: count3, max: 14, min: 1.4 },
      color: (c) => scColor(c), colorLabel: "城镇化率", colorFmt: (v) => pct(v),
      labels: topBy(metros.rows, (r) => r.v.population, { n: 6 }).map((x) => x.r.key),
      refY: fin(sciShare) ? [{ v: sciShare, label: `全国 ${pct(sciShare)}` }] : [],
      onHover: (p) => link.hover(p ? rowsHighlight(metros, [p.row]) : null),
      onClick: (p) => metros.focus(p.row),
      onBrush: (set) => {
        const sel = set ? metros.rows.filter((r) => set.has(r.key)) : [];
        link.base(sel.length ? rowsHighlight(metros, sel, { dim: true }) : null, { frame: sel.length > 1 });
        selInfo.innerHTML = sel.length ? `已选中 <b>${int(sel.length)}</b> 个县级单位 · ${count3(sel.reduce((a, r) => a + (r.v.population || 0), 0))} 人` : "";
      },
    });
    pBody.insertAdjacentHTML("beforeend", rampLegend({ ramp: RAMPS.seq, domain: scDomain, fmt: (v) => fmtShort("pct", v), label: "城镇化率" }));
    const selInfo = document.createElement("div");
    selInfo.className = "adv-brushinfo";
    pBody.appendChild(selInfo);
  }

  el.insertAdjacentHTML("beforeend", sourcesHtml(data, ["county_gdp", "census_county_2020"], [
    "科研与文教从业者是按行业划分的就业人数（科学研究和技术服务业 + 信息传输软件和信息技术服务业；教育 + 文化体育娱乐业），直接来自第七次全国人口普查分县表的「按行业分组的人口」，不是逐人职业统计。",
    "在校生数与 R&D 经费都是省级口径（国家统计局分省年度数据）。一所大学的经费不能由省份合计反推，因此这里不做学校排名。",
    "科研岗位地图只覆盖有就业数据的县级单位格子；没有分县就业数据的行政区不画点。",
    "「科研岗位」不等于研究人员：它包含软件与信息技术服务、工程技术服务、法律与会计等专业服务，也包含这些行业的前台与行政人员。",
  ]));

  return {
    onMapHover(h) {
      const r = h.cell >= 0 ? lvS().rowAtCell(h.cell) : null;
      // The scatter is county-level; a prefecture row has no point, so only light it up at county level.
      if (sLevel === "metros") app.requestDraw();
      if (r) link.hover(rowsHighlight(lvS(), [r]));
    },
    onEscape() {
      return false;
    },
  };
}
