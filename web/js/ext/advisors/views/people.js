// People advisor: population, growth, density and urbanisation across China's 34 provinces and 2 874 counties.
import { esc, fin, colorScale, RAMPS } from "../core/util.js";
import { pct, int, signedPct, count3, fmtShort, fmtValue } from "../core/fmt.js";
import { barList, histogram, rampLegend } from "../core/charts.js";
import { createScatter } from "../core/scatter.js";
import { section, tiles, segmented, mapPicker, frameBtn, sourcesHtml, topBy } from "../core/view.js";
import { rowsHighlight } from "../core/data.js";
import { growthLens } from "../core/lenses.js";

const METRO_MIN = 100000;

export function mount(ctx) {
  const { app, data, el, link } = ctx;
  const n = data.nat;
  const { states, metros, counties } = data.levels;
  const yrs = n.growth_years || [];

  el.insertAdjacentHTML("beforeend", tiles([
    { label: "常住人口", value: count3(n.population), sub: data.vintage },
    { label: `人口变化 ${yrs.join("–")}`, value: signedPct(n.growth, 2), sub: "六普 → 七普" },
    { label: "县级单位", value: int(metros.rows.length), sub: `${int(states.rows.length)} 个省份` },
  ]));

  // --- the map: growth by default ---------------------------------------------------------------------------------
  let gLevel = "metros";
  const mapRow = document.createElement("div");
  mapRow.className = "adv-sec adv-mapsec";
  el.appendChild(mapRow);
  const lensOpt = (value, label, id) => ({ value, label, lens: () => id });
  const picker = mapPicker(ctx, mapRow, {
    value: "growth",
    options: [
      { value: "growth", label: "增长", lens: () => growthLens(data, gLevel) },
      lensOpt("density", "密度", "density"),
      lensOpt("urban_rate", "城镇化率", "urban_rate"),
      lensOpt("population", "人口", "population"),
      { value: "terrain", label: "地形", lens: () => null },
    ],
  });

  // --- growth ------------------------------------------------------------------------------------------------------
  const gBody = section(el, { title: "谁在增长，谁在萎缩", note: `按六普（2010）与七普（2020）的同一行政边界，统计 ${yrs.join("–")} 期间的人口变化。仅纳入 ${count3(METRO_MIN)} 人以上的县级单位。` });
  const gHost = document.createElement("div");
  segmented(gBody, { label: "区域", value: gLevel, options: [{ value: "metros", label: "县级单位" }, { value: "states", label: "省份" }], onChange: (v) => { gLevel = v; drawGrowth(); if (picker.value === "growth") picker.refresh(); } });
  gBody.appendChild(gHost);
  function drawGrowth() {
    gHost.innerHTML = "";
    const lv = gLevel === "metros" ? metros : states;
    const min = gLevel === "metros" ? METRO_MIN : 0;
    const fast = topBy(lv.rows, (r) => r.v.growth, { n: 8, min });
    const slow = topBy(lv.rows, (r) => r.v.growth, { n: 8, min, asc: true });
    const max = Math.max(0.001, ...[...fast, ...slow].map((x) => Math.abs(x.v)));
    const mk = (list) => list.map((x) => ({ key: x.r.key, label: x.r.name, sub: gLevel === "metros" ? x.r.sub : "", value: x.v, text: signedPct(x.v), tone: x.v >= 0 ? "good" : "bad", row: x.r }));
    const opts = {
      diverging: true, max,
      onHover: (r) => link.hover(r ? rowsHighlight(lv, [r.row]) : null),
      onClick: (r) => lv.focus(r.row),
    };
    gHost.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">增长最快</h4>`);
    barList(gHost, { ...opts, rows: mk(fast), ariaLabel: "增长最快的地区" });
    gHost.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">${slow.every((x) => x.v < 0) ? "萎缩" : "增长最慢"}</h4>`);
    barList(gHost, { ...opts, rows: mk(slow), ariaLabel: "增长最慢的地区" });
  }
  drawGrowth();

  if (!counties) {
    el.insertAdjacentHTML("beforeend", `<p class="adv-empty pad">counties.json 尚未构建，因此县级图表无法显示。</p>`);
    el.insertAdjacentHTML("beforeend", sourcesHtml(data, ["census_county_2020", "county_gdp"], []));
    return {};
  }

  // --- density -----------------------------------------------------------------------------------------------------
  const dBody = section(el, { title: "人口有多密", note: "按每平方公里常住人口排列各县级单位（对数刻度）。切换到<i>人数</i>可按人口加权：中国的人口高度集中在东部沿海与各省份城区，西北、青藏高原与内蒙古地广人稀。" });
  const dCtl = document.createElement("div");
  dCtl.className = "adv-row";
  dBody.appendChild(dCtl);
  let weighted = false, pinnedBin = null;
  segmented(dCtl, { label: "计数方式", value: "counties", options: [{ value: "counties", label: "县级单位数" }, { value: "people", label: "人数" }], onChange: (v) => { weighted = v === "people"; drawHist(); } });
  const dLens = document.createElement("button");
  dLens.type = "button";
  dLens.className = "adv-mini";
  dLens.textContent = "按密度给地图着色";
  dLens.addEventListener("click", () => picker.set("density"));
  dCtl.appendChild(dLens);
  const histHost = document.createElement("div");
  dBody.appendChild(histHost);
  const binInfo = document.createElement("div");
  binInfo.className = "adv-brushinfo";
  dBody.appendChild(binInfo);
  let hist = null;
  const provDensity = counties.rows.reduce((a, r) => a + (r.v.population || 0), 0) / counties.rows.reduce((a, r) => a + (r.v.land_km2 || 0), 0);
  const cByKey = counties.byKey;
  const densRamp = RAMPS.heat;
  function drawHist() {
    histHost.innerHTML = "";
    const vals = counties.rows.map((r) => ({ key: r.key, v: r.v.density, w: r.v.population }));
    const dom = [0.5, 20000];
    hist = histogram(histHost, {
      values: vals, log: true, bins: 28, domain: dom, weighted, height: 130,
      fmt: (v) => fmtShort("float", v), unitLabel: "个县级单位", weightFmt: (w) => `${count3(w)} 人`,
      label: "县级单位人口密度直方图",
      colorOf: (_, t) => colorScale({ type: "seq", domain: [0, 1], ramp: densRamp })(t),
      markers: [{ v: provDensity, label: `全国平均 ${fmtShort("float", provDensity)} 人/km²` }],
      onHover: (bin) => link.hover(bin ? rowsHighlight(counties, bin.keys.map((k) => cByKey.get(k)), { dim: true }) : null),
      onClick: (bin) => {
        pinnedBin = pinnedBin === bin.i ? null : bin.i;
        const rows = pinnedBin != null ? bin.keys.map((k) => cByKey.get(k)) : [];
        link.base(rows.length ? rowsHighlight(counties, rows, { dim: true }) : null, { frame: rows.length > 1 });
        binInfo.innerHTML = rows.length ? `<b>${int(rows.length)}</b> 个县级单位，人口密度 ${fmtShort("float", bin.x0)}–${fmtShort("float", bin.x1)} 人/km² · ${count3(rows.reduce((a, r) => a + (r.v.population || 0), 0))} 人 ${frameBtn()}<button type="button" class="adv-mini" data-clear>清除</button>` : "";
      },
    });
  }
  binInfo.addEventListener("click", (e) => { if (e.target.closest("[data-clear]")) { pinnedBin = null; link.base(null); binInfo.innerHTML = ""; } });
  drawHist();

  // --- urbanisation vs density ---------------------------------------------------------------------------------------
  const aBody = section(el, { title: "城镇化与密度", note: "每个点是一个县级单位：横轴为人口密度，纵轴为城镇化率，点的大小表示人口。密度高的县级单位未必城镇化率高：三州的州府人口密集，但县域大部分仍是乡村。拖出矩形即可选中这些县级单位。" });
  const dDom = [0.5, 20000];
  const dColor = colorScale({ type: "seq", domain: dDom, log: true, ramp: RAMPS.heat });
  const big = topBy(counties.rows, (r) => r.v.population, { n: 6 }).map((x) => x.r.key);
  const scatter = createScatter(aBody, {
    height: 310,
    points: counties.rows.filter((r) => fin(r.v.density) && fin(r.v.urban_rate)).map((r) => ({ key: r.key, x: r.v.density, y: r.v.urban_rate, s: r.v.population, c: r.v.density, label: r.name, sub: r.sub, row: r })),
    x: { label: "人口密度（人/km²）", fmt: (v) => fmtShort("float", v), log: true },
    y: { label: "城镇化率", fmt: (v) => fmtShort("pct", v) },
    size: { label: "人口", fmt: count3, max: 14, min: 1.4 },
    color: (c) => dColor(c), colorLabel: "密度", colorFmt: (v) => `${fmtValue("float", v)} /km²`,
    labels: big,
    refY: fin(n.urban_rate) ? [{ v: n.urban_rate, label: `全国 ${pct(n.urban_rate)}` }] : [],
    onHover: (p) => link.hover(p ? rowsHighlight(counties, [p.row]) : null),
    onClick: (p) => counties.focus(p.row),
    onBrush: (set) => {
      const sel = set ? counties.rows.filter((r) => set.has(r.key)) : [];
      link.base(sel.length ? rowsHighlight(counties, sel, { dim: true }) : null, { frame: sel.length > 1 });
      selInfo.innerHTML = sel.length ? selSummary(sel) : "";
    },
  });
  aBody.insertAdjacentHTML("beforeend", rampLegend({ ramp: RAMPS.heat, domain: dDom, log: true, fmt: (v) => fmtShort("float", v), label: "每平方公里人数" }));
  const selInfo = document.createElement("div");
  selInfo.className = "adv-brushinfo";
  aBody.appendChild(selInfo);
  function selSummary(sel) {
    const pop = sel.reduce((a, r) => a + (r.v.population || 0), 0);
    const top = [...sel].sort((a, b) => (b.v.population || 0) - (a.v.population || 0)).slice(0, 5);
    return `<b>${int(sel.length)}</b> 个县级单位 · ${count3(pop)} 人（占全国 ${pct(pop / n.population)}）<br><span class="sub">人口最多：${top.map((r) => `${esc(r.name)}，${esc(r.sub)}`).join(" · ")}</span> ${frameBtn()}<button type="button" class="adv-mini" data-clear>清除</button>`;
  }
  selInfo.addEventListener("click", (e) => { if (e.target.closest("[data-clear]")) { scatter.setSelected(null); link.base(null); selInfo.innerHTML = ""; } });

  // --- most populous -------------------------------------------------------------------------------------------------
  const pBody = section(el, { title: "人口最多的县级单位", note: "常住人口最多的 15 个县级单位。东部大省的城市辖区占了其中大半，但河南、山东、河北的人口大县同样靠前。" });
  const top15 = topBy(counties.rows, (r) => r.v.population, { n: 15 });
  const pMax = Math.max(...top15.map((x) => x.v));
  barList(pBody, {
    rank: true, max: pMax, ariaLabel: "人口最多的县级单位",
    rows: top15.map((x) => ({ key: x.r.key, label: x.r.name, sub: x.r.sub, value: x.v, text: count3(x.v), color: "#d9a457" })),
    onHover: (r) => link.hover(r ? rowsHighlight(counties, [r.row]) : null),
    onClick: (r) => counties.focus(r.row),
  });

  el.insertAdjacentHTML("beforeend", sourcesHtml(data, ["census_county_2020", "county_gdp"], [
    `人口变化是六普（2010）与七普（2020）的比较，按同一行政边界；区划调整过的县级单位以配套表的同边界口径为准，个别仍不完全可比。`,
    "增长地图按县级单位着色；西北与青藏高原的县级单位面积大、人口少，色块看起来会比实际人口影响更显眼。",
    "县级单位的人口密度用行政区面积计算，包含了水域、林地和无人区，因此与「建成区密度」不是一回事。",
    "城镇化率按常住人口计算；它衡量的是住在城镇地域内的人口，不等于非农就业比重。",
  ]));

  return {
    onMapHover(h) {
      const r = h.cell >= 0 ? counties.rowAtCell(h.cell) : null;
      scatter.setHot(r ? r.key : null);
      hist?.setHot(r ? hist.binOf(r.v.density)?.i ?? null : null);
    },
    onEscape() {
      if (scatter.selected || pinnedBin != null) {
        scatter.setSelected(null); pinnedBin = null; link.base(null); selInfo.innerHTML = ""; binInfo.innerHTML = "";
        return true;
      }
      return false;
    },
  };
}
