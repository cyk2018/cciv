// Prosperity advisor: income, urbanisation and the urban–rural gap. The provincial panel publishes income,
// county GDP per head and urbanisation rates, but no county home values, rents, poverty rates or unemployment.
import { esc, fin, colorScale, robustDomain, RAMPS } from "../core/util.js";
import { money, pct, int, count3, fmtShort, dollars } from "../core/fmt.js";
import { barList, histogram, rampLegend } from "../core/charts.js";
import { createTable } from "../core/table.js";
import { createScatter } from "../core/scatter.js";
import { section, tiles, segmented, lensButton, sourcesHtml, topBy, frameBtn } from "../core/view.js";
import { rowsHighlight } from "../core/data.js";

const COUNTY_MIN = 100000;

export function mount(ctx) {
  const { app, data, el, link } = ctx;
  const n = data.nat;
  const { states, metros, counties } = data.levels;
  const rural = data.nation?.rural_income_yuan ?? null;
  const gap = fin(rural) && fin(n.median_income) && rural > 0 ? n.median_income / rural : null;

  el.insertAdjacentHTML("beforeend", tiles([
    { label: "城镇居民人均可支配收入", value: money(n.median_income), sub: "省份口径 · 2023" },
    { label: "城镇化率", value: pct(n.urban_rate), sub: "城镇常住人口占比" },
    { label: "城乡收入比", value: fin(gap) ? `${gap.toFixed(2)} 倍` : "–", sub: fin(rural) ? `农村 ${money(rural)}` : "" },
  ]));

  // --- urbanisation vs output -----------------------------------------------------------------------------------
  const aBody = section(el, { title: "城镇化与产出", note: "每个点是一个县级单位：横轴为人均 GDP，纵轴为城镇化率，点的大小表示人口。一般来说，人均产出越高的地方城镇人口占比也越高，但三州的县级单位常常例外：行政中心的人口集中，腹地却是牧区。拖出矩形即可选中县级单位。" });
  const aCtl = document.createElement("div");
  aCtl.className = "adv-row";
  aBody.appendChild(aCtl);
  let level = counties ? "counties" : "metros";
  segmented(aCtl, { label: "地区", value: level, options: [...(counties ? [{ value: "counties", label: "县级单位" }] : []), { value: "metros", label: "地图单元" }], onChange: (v) => { level = v; drawScatter(); } });
  for (const [id, label] of [["urban_rate", "城镇化率图层"], ["gdp_per_capita", "人均 GDP 图层"]]) {
    const b = lensButton(app, id, label);
    if (b) aCtl.appendChild(b);
  }
  const lv = () => data.levels[level];
  const pc = (r) => (fin(r.v.gdp_per_capita) ? r.v.gdp_per_capita : null);
  const scDomain = robustDomain(lv().rows.map(pc), 0.02, true) || [20000, 200000];
  const scColor = colorScale({ type: "seq", domain: scDomain, log: true, ramp: RAMPS.gold });
  const scatter = createScatter(aBody, {
    height: 310, points: [],
    x: { label: "人均 GDP", fmt: money, log: true },
    y: { label: "城镇化率", fmt: (v) => pct(v) },
    size: { label: "人口", fmt: count3, max: 14, min: 1.4 },
    color: (c) => scColor(c), colorLabel: "人均 GDP", colorFmt: money,
    refY: fin(n.urban_rate) ? [{ v: n.urban_rate, label: `全国 ${pct(n.urban_rate)}` }] : [],
    onHover: (p) => { link.hover(p ? rowsHighlight(lv(), [p.row]) : null); scTable.setHot(p ? p.key : null, false); },
    onClick: (p) => lv().focus(p.row),
    onBrush: (set) => {
      const sel = set ? lv().rows.filter((r) => set.has(r.key)) : [];
      link.base(sel.length ? rowsHighlight(lv(), sel, { dim: true }) : null, { frame: sel.length > 1 });
      scTable.setSelected(set);
      selInfo.innerHTML = sel.length ? selSummary(sel) : "";
    },
  });
  aBody.insertAdjacentHTML("beforeend", rampLegend({ ramp: RAMPS.gold, domain: scDomain, log: true, fmt: money, label: "人均 GDP" }));
  const selInfo = document.createElement("div");
  selInfo.className = "adv-brushinfo";
  aBody.appendChild(selInfo);
  const clearSel = () => { scatter.setSelected(null); scTable.setSelected(null); link.base(null); selInfo.innerHTML = ""; };
  selInfo.addEventListener("click", (e) => { if (e.target.closest("[data-clear]")) clearSel(); });
  const scTable = createTable(aBody, {
    caption: "城镇化率与人均 GDP", rank: true, maxHeight: 250, rows: [], search: "搜索地区",
    columns: [
      { key: "name", label: "地区", align: "l", value: (r) => r.name, html: (r) => `${esc(r.name)} <span class="sub">${esc(r.sub)}</span>` },
      { key: "urban_rate", label: "城镇化率", value: (r) => r.v.urban_rate, text: (r) => pct(r.v.urban_rate), bar: { max: 1, color: "rgba(143,203,184,.4)" } },
      { key: "gdp_per_capita", label: "人均 GDP", value: pc, text: (r) => money(pc(r)) },
      { key: "population", label: "人口", value: (r) => r.v.population, text: (r) => count3(r.v.population), hideBelow: 360 },
    ],
    sort: { key: "urban_rate", dir: "desc" },
    onHover: (r) => { link.hover(r ? rowsHighlight(lv(), [r]) : null); scatter.setHot(r ? r.key : null); },
    onClick: (r) => lv().focus(r),
  });
  function selSummary(sel) {
    const pop = sel.reduce((a, r) => a + (r.v.population || 0), 0);
    const wUrban = sel.reduce((a, r) => a + (r.v.urban_rate || 0) * (r.v.population || 0), 0) / (pop || 1);
    return `已选中 <b>${int(sel.length)}</b> 个${lv().label} · ${count3(pop)} 人 · 城镇化率（人口加权）<b>${pct(wUrban)}</b> ${frameBtn()}<button type="button" class="adv-mini" data-clear>清除</button>`;
  }
  function drawScatter() {
    clearSel();
    const rows = lv().rows.filter((r) => fin(pc(r)) && fin(r.v.urban_rate));
    scatter.update({
      points: rows.map((r) => ({ key: r.key, x: pc(r), y: r.v.urban_rate, s: r.v.population, c: pc(r), label: r.name, sub: r.sub, row: r })),
      labels: topBy(rows, (r) => r.v.population, { n: 6 }).map((x) => x.r.key),
    });
    scTable.setRows(rows);
  }
  drawScatter();

  // --- income by prefecture -------------------------------------------------------------------------------------
  const iBody = section(el, { title: "各省份的居民收入", note: "城镇居民人均可支配收入（2023）。中国只在省份一级公布这一项，县级单位一级留空；农村居民收入另见文末说明。" });
  const iMax = Math.max(...states.rows.map((r) => r.v.median_income || 0));
  const incRows = states.rows.filter((r) => fin(r.v.median_income)).sort((a, b) => b.v.median_income - a.v.median_income);
  barList(iBody, {
    rank: true, max: iMax, ariaLabel: "各省份城镇居民人均可支配收入",
    rows: incRows.map((r) => ({
      key: r.key, label: r.name, value: r.v.median_income, text: money(r.v.median_income),
      sub: fin(r.v.urban_rate) ? `城镇化率 ${pct(r.v.urban_rate)}` : "", color: "#d9a457",
    })),
    onHover: (x) => link.hover(x ? rowsHighlight(states, [states.byKey.get(x.key)]) : null),
    onClick: (x) => { const r = states.byKey.get(x.key); if (r) states.focus(r); },
  });
  iBody.insertAdjacentHTML("beforeend", `<p class="adv-note">全国平均 ${money(n.median_income)}；最高 ${esc(incRows[0]?.name || "–")} ${money(incRows[0]?.v.median_income)}，最低 ${esc(incRows[incRows.length - 1]?.name || "–")} ${money(incRows[incRows.length - 1]?.v.median_income)}。</p>`);

  // --- income per head by county --------------------------------------------------------------------------------
  if (counties) {
    const pBody = section(el, { title: "县级单位的人均产出", note: `县级单位一级没有居民收入，这里用人均 GDP 代替：它衡量的是在当地创造的价值，不是居民拿到手的钱。仅列出 ${count3(COUNTY_MIN)} 人以上的县级单位。` });
    const big = counties.rows.filter((r) => (r.v.population || 0) >= COUNTY_MIN);
    const hi = topBy(big, (r) => r.v.gdp_per_capita, { n: 10 });
    const lo = topBy(big, (r) => r.v.gdp_per_capita, { n: 10, asc: true });
    const max = Math.max(...hi.map((x) => x.v));
    const mk = (list, tone) => list.map((x) => ({ key: x.r.key, label: x.r.name, sub: x.r.sub, value: x.v, text: money(x.v), color: tone }));
    const opts = { max, onHover: (r) => link.hover(r ? rowsHighlight(counties, [r.row]) : null), onClick: (r) => counties.focus(r.row) };
    pBody.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">人均 GDP 最高</h4>`);
    barList(pBody, { ...opts, rows: mk(hi, "#8fcbb8"), ariaLabel: "人均 GDP 最高的县级单位" });
    pBody.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">人均 GDP 最低</h4>`);
    barList(pBody, { ...opts, rows: mk(lo, "#c2463d"), ariaLabel: "人均 GDP 最低的县级单位" });
    pBody.insertAdjacentHTML("beforeend", `<p class="adv-note">人均 GDP 最高的是资源型或省会核心区，最低的多在西部与边疆的高原县；人口少、产出低的县对平均数非常敏感。</p>`);

    // --- distribution of urbanisation ---------------------------------------------------------------------------
    const uBody = section(el, { title: "城镇化率的分布", note: "县级单位城镇化率的直方图（按县数或按人口加权）。人口加权后，分布会明显偏向东部人口大省的城市辖区。" });
    const uCtl = document.createElement("div");
    uCtl.className = "adv-row";
    uBody.appendChild(uCtl);
    let weighted = false;
    segmented(uCtl, { label: "计数方式", value: "counties", options: [{ value: "counties", label: "县级单位数" }, { value: "people", label: "人数" }], onChange: (v) => { weighted = v === "people"; drawHist(); } });
    const uHost = document.createElement("div");
    uBody.appendChild(uHost);
    let uHist = null;
    const wUrban = counties.rows.reduce((a, r) => a + (r.v.urban_rate || 0) * (r.v.population || 0), 0) / counties.rows.reduce((a, r) => a + (r.v.population || 0), 0);
    function drawHist() {
      uHost.innerHTML = "";
      uHist = histogram(uHost, {
        values: counties.rows.map((r) => ({ key: r.key, v: r.v.urban_rate, w: r.v.population })), bins: 24, domain: [0, 1], weighted, height: 130,
        fmt: (v) => fmtShort("pct", v), unitLabel: "个县级单位", weightFmt: (w) => `${count3(w)} 人`, label: "县级单位城镇化率直方图",
        colorOf: (_, t) => colorScale({ type: "seq", domain: [0, 1], ramp: RAMPS.seq })(t),
        markers: [{ v: wUrban, label: `全国加权 ${pct(wUrban)}` }],
        onHover: (bin) => link.hover(bin ? rowsHighlight(counties, bin.keys.map((k) => counties.byKey.get(k)), { dim: true }) : null),
      });
    }
    drawHist();
    ctx.cleanup(() => uHist?.destroy?.());
  }

  el.insertAdjacentHTML("beforeend", sourcesHtml(data, ["county_gdp", "census_county_2020"], [
    `城镇居民人均可支配收入为 ${esc(data.vintage)} 的省份口径；农村居民人均可支配收入 ${money(rural)}，由此得到城乡收入比 ${fin(gap) ? gap.toFixed(2) : "–"} 倍。`,
    "中国公开数据中没有县级单位一级的房价、租金、贫困率与城镇登记失业率，因此本页不展示这些指标，也不做推测。",
    "人均 GDP 是地区生产总值 ÷ 常住人口，属于产出指标；它与居民可支配收入并不等价，两者之间还隔着税收、折旧与企业留存。",
    "城镇化率按常住人口计算；第七次全国人口普查之后部分县级单位调整了行政区划，历史序列不完全可比。",
  ]));

  return {
    onMapHover(h) {
      const r = h.cell >= 0 ? lv().rowAtCell(h.cell) : null;
      scatter.setHot(r ? r.key : null);
      scTable.setHot(r ? r.key : null, false);
    },
    onEscape() {
      if (scatter.selected) { clearSel(); return true; }
      return false;
    },
  };
}
