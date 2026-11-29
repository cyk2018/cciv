// The city screen: a docked dashboard (a bottom sheet on phones) with the header (and its city-type badge),
// Citizens (figure rows from citizens.json), Districts (districts.json + military.json), Economy, Workforce,
// Resources and Compare. Plain HTML strings + inline SVG charts; render(el, model, handlers) fills `el`. The
// citizens and districts files load on demand (h.loadData) and fill their sections when they arrive.
import { esc, int, pct } from "../../format.js";
import { compact, money, popShort, yieldValue } from "./fmt.js";
import { icon, glyph } from "../../ui/icon.js";
import { css } from "../../color.js";
import { isCapital } from "../../world.js";
import { sparkline, meter, bar } from "./charts.js";
import { popSeries, rankCount, resourceValue, LAND } from "./model.js";
import { citizensHtml, mountCitizens } from "./citizens.js";
import { badgeHtml, cityDistricts, districtsHtml } from "./districts.js";

const TABS = [
  ["citizens", "居民", "pop"],
  ["districts", "街区", "l-developed"],
  ["economy", "经济", "y-gold"],
  ["workforce", "劳动力", "y-production"],
  ["resources", "资源", "resources"],
  ["compare", "对比", "layers"],
];

const signed = (g, d = 1) => (g == null ? "–" : `${g >= 0 ? "+" : "−"}${Math.abs(g * 100).toFixed(d)}%`);
const rankCache = new WeakMap();
function countOf(cities, key) {
  let m = rankCache.get(cities);
  if (!m) rankCache.set(cities, (m = new Map()));
  if (!m.has(key)) m.set(key, rankCount(cities, key));
  return m.get(key);
}

function rankBadge(rank, of, label, tip) {
  if (rank == null) return "";
  const tier = rank <= 10 ? "gold" : rank <= 50 ? "silver" : "bronze";
  return `<div class="cv-rank ${tier}" title="${esc(tip || `${label}：在 ${of} 个县级单位中排第 ${rank}（1 = 最高）`)}">
    <span class="cv-medal">#${rank}</span><span class="cv-rank-l">${esc(label)}</span></div>`;
}

function lqBadge(lq) {
  if (lq == null) return "";
  const tip = `区位商：该占比为全国占比的 ${lq.toFixed(2)} 倍`;
  const cls = lq >= 1.25 ? "hi" : lq <= 0.75 ? "lo" : "mid";
  return `<span class="cv-lq ${cls}" title="${esc(tip)}">×${lq.toFixed(1)}</span>`;
}

function medallion(id, fallback, bg, size = 18) {
  return `<span class="cv-med" style="--bg:${esc(bg)}">${icon(id, fallback, { size })}</span>`;
}

// --- header --------------------------------------------------------------------------------------------------------
function header(m) {
  const c = m.city, n = m.nation.nation;
  const cities = m.cityList;
  const col = css(m.stateRGB);
  const chips = m.states.map((s) => (s.index >= 0
    ? `<button class="chip" data-state="${s.index}" title="打开 ${esc(s.name)}">${esc(s.abbr)}</button>`
    : `<span class="chip">${esc(s.abbr)}</span>`)).join("");
  const g = Number.isFinite(c.growth) ? c.growth : null;
  const yrs = Array.isArray(c.growth_years) ? c.growth_years : null;
  const growth = g == null ? "" : `<span class="cv-growth ${g >= 0 ? "good" : "bad"}" title="人口变化 ${yrs ? `${yrs[0]}–${yrs[1]}` : ""}${Number.isFinite(n.growth) ? `。全国：${signed(n.growth)}` : ""}">${g >= 0 ? "▲" : "▼"} ${Math.abs(g * 100).toFixed(1)}%${yrs ? ` <small>自 ${yrs[0]} 年起</small>` : ""}</span>`;
  const perCap = c.gdp != null && c.population ? c.gdp / c.population : null;
  const r = c.ranks || {};
  const N = (k) => countOf(cities, k);
  return `
  <div class="sheet-grip cv-grip" aria-hidden="true"></div>
  <header class="cv-head" style="--sc:${col}">
    <div class="cv-ribbon" aria-hidden="true"></div>
    <button class="icon-btn cv-close" data-close aria-label="关闭城市视图（Esc）" title="返回地图（Esc）">${icon("close", "✕", { size: 13 })}</button>
    <div class="cv-kind">城市视图 · 县级单位</div>
    <div class="cv-title">
      <div class="cv-crest" aria-hidden="true"><span>${esc(popShort(c.population))}</span></div>
      <div class="cv-tt">
        <h2 class="cv-name" tabindex="-1">${isCapital(c) ? `<span class="cv-cap" title="省会">★</span> ` : ""}${esc(c.name)}</h2>
        <div class="cv-full">${esc(c.full || "")}</div>
        <div class="cv-typeslot" data-ctype></div>
        ${chips ? `<div class="chips">${chips}</div>` : ""}
      </div>
    </div>
    <div class="cv-headline">
      <div class="cv-big"><span class="lbl">${icon("pop", "👥", { size: 13 })} 人口</span><b>${int(c.population)}</b>${growth}</div>
      <div class="cv-big"><span class="lbl">${icon("y-gold", "💰", { size: 13 })} GDP${c.gdp_year ? ` ${c.gdp_year}` : ""}</span><b>${money(c.gdp)}</b>${
        perCap != null ? `<span class="cv-sub">人均 ${money(perCap)}</span>` : ""}</div>
    </div>
    <div class="cv-ranks" aria-label="在 ${cities.length} 个县级单位中的排名">
      ${rankBadge(r.population, N("population"), "人口")}
      ${rankBadge(r.gdp, N("gdp"), "GDP")}
      ${rankBadge(r.gdp_per_capita, N("gdp_per_capita"), "人均 GDP")}
      ${rankBadge(r.growth, N("growth"), "增长", r.growth != null ? `增长：在 ${N("growth")} 个中排第 ${r.growth}（1 = 增长最快）` : "")}
    </div>
  </header>
  <nav class="cv-tabs" aria-label="城市视图各版块">
    ${TABS.map(([id, label, ic]) => `<button type="button" data-tab="${id}">${icon(ic, "•", { size: 14 })}<span>${label}</span></button>`).join("")}
  </nav>`;
}

// --- citizens ------------------------------------------------------------------------------------------------------
function citizens(m) {
  const c = m.city, n = m.nation.nation;
  const series = popSeries(c);
  const ch = series.length >= 2 ? series.at(-1).value / series[0].value - 1 : null;
  // sub: the small line beside the value; by default the provincial value, left out when there is none.
  const row = (ic, fb, label, v, prov, fmt, better, max, sub = prov != null ? `全国 ${fmt(prov)}` : "", tick = prov) => `
    <div class="cv-stat">
      <div class="cv-stat-top"><span class="sl">${icon(ic, fb, { size: 14 })}${esc(label)}</span>
        <span class="sv"><b>${v == null ? "–" : fmt(v)}</b>${sub ? `<small>${sub}</small>` : ""}</span></div>
      ${meter(v, tick, max ?? Math.max(v || 0, prov || 0) * 1.35, better)}
    </div>`;
  // Employed residents: no provincial figure to set beside a count, so the share of residents (and the provincial share).
  const empShare = c.employed != null && c.population > 0 ? c.employed / c.population : null;
  const provEmpShare = n.employed != null && n.population > 0 ? n.employed / n.population : null;
  const empSub = empShare == null ? ""
    : `占居民的 ${pct(empShare)}${provEmpShare != null ? ` · 全国 ${pct(provEmpShare)}` : ""}`;
  const provUrban = m.provinceUrban;
  const perCap = c.gdp != null && c.population ? c.gdp / c.population : null;
  // Same construction as the county: national GDP of the county's own year ÷ the 2020 census population.
  const gdpBase0 = c.gdp_year != null && m.nation.gdp_by_year ? m.nation.gdp_by_year[String(c.gdp_year)] : null;
  const provPerCap = gdpBase0 && n.population ? gdpBase0 / n.population : null;
  const multi = m.tiles.length > 1;
  const tilesNote = multi
    ? `在地图上，每个县级单位的六边形都会显示 <b>≈ 居民数</b>（县级单位人口密度 × 六边形面积，为估算值）及其
       <b>主要土地利用类型</b>（占该六边形土地的比例）${m.residentsSum > 0
        ? `。按此估算，这 ${m.tiles.length} 个六边形合计约有 ${compact(m.residentsSum)} 人` : ""}。`
    : `该县级单位完全位于一个地图六边形内（约 ${compact(m.hexArea)} 平方公里），随其城市一同显示。`;
  return `
  <section class="cv-sec" id="cv-citizens" data-sec="citizens" aria-labelledby="cv-h-citizens">
    <h3 id="cv-h-citizens">${icon("pop", "👥", { size: 15 })}居民</h3>
    <div class="cv-citizens" data-citizens>${citizensHtml(m, undefined)}</div>
    <h4 class="cv-h4">人口</h4>
    <div class="cv-card">
      <div class="cv-card-h"><span>人口 ${series.length ? `${series[0].year}–${series.at(-1).year}` : ""}</span>${
        ch != null ? `<span class="${ch >= 0 ? "good" : "bad"}">${signed(ch)}</span>` : ""}</div>
      ${sparkline(series, { fmt: (v) => popShort(v), title: `${c.name} 历年人口` })}
      <p class="cv-note">六普（2010）与七普（2020）同一行政边界下的常住人口；上方居民图示用的是七普当年的普查计数，两者在做过区划调整的县市会不同。</p>
    </div>
    <div class="cv-stats">
      ${row("pop", "👥", "就业居民", c.employed, null, int, null, c.population, empSub, provEmpShare != null ? provEmpShare * c.population : null)}
      ${row("l-developed", "🏙", "城镇化率", c.urban_rate, provUrban, (x) => pct(x), "high")}
      ${row("y-gold", "💰", "人均 GDP", perCap, provPerCap, money, "high")}
    </div>
    <p class="cv-note">县级单位一级不公布家庭收入中位数、租金与失业率，因此这几栏留空，不以推算值代替。</p>
    <div class="cv-legend-tiles">${tileLegend(m)}<p>${tilesNote}</p></div>
    <h4 class="cv-h4">县级数据 <span class="muted">(${(c.counties || []).length})</span></h4>
    <div class="cv-counties" data-counties><p class="muted cv-note">正在加载县级单位数据…</p></div>
  </section>`;
}

function tileLegend(m) {
  const counts = new Map();
  for (const t of m.tiles) if (t.land) counts.set(t.land.key, (counts.get(t.land.key) || 0) + 1);
  return `<div class="cv-tl">${LAND.filter((g) => counts.has(g.key)).map((g) =>
    `<span class="cv-tl-i"><i style="background:${esc(m.landColor(g.key))}"></i>${esc(g.label)} <small>${counts.get(g.key)}</small></span>`).join("")}</div>`;
}

export function countiesTable(m, data) {
  const c = m.city;
  if (!data || !Array.isArray(data.rows)) return `<p class="muted cv-note">县级数据表不可用。</p>`;
  const col = Object.fromEntries(data.columns.map((k, j) => [k, j]));
  const want = new Set(c.counties || []);
  const rows = data.rows.filter((r) => want.has(r[col.geoid])).sort((a, b) => (b[col.population] || 0) - (a[col.population] || 0));
  if (!rows.length) return `<p class="muted cv-note">该县级单位没有对应的数据行。</p>`;
  const maxPop = rows[0][col.population] || 1;
  const show = rows.slice(0, 8);
  const vint = data.vintage ? ` (${esc(data.vintage)})` : "";
  return `<div class="cv-ctable" role="table" aria-label="县级数据">
    <div class="cv-cr cv-cr-h" role="row"><span role="columnheader">县级单位</span><span role="columnheader">人口</span><span role="columnheader">城镇化率</span><span role="columnheader">人均 GDP</span></div>
    ${show.map((r) => `<div class="cv-cr" role="row">
      <span role="cell" class="cv-cn">${esc(r[col.name])} <small>${esc(r[col.state])}</small>${bar(r[col.population] / maxPop, "var(--sc, #c9a45c)")}</span>
      <span role="cell">${compact(r[col.population])}</span><span role="cell">${r[col.urban_rate] != null ? pct(r[col.urban_rate], 1) : "–"}</span>
      <span role="cell">${money(r[col.gdp_per_capita])}</span></div>`).join("")}
    ${rows.length > show.length ? `<p class="muted cv-note">另有 ${rows.length - show.length} 个。</p>` : ""}
    <p class="cv-note">县级数据${vint}。</p>
  </div>`;
}

// --- districts -----------------------------------------------------------------------------------------------------
function districts(m) {
  return `
  <section class="cv-sec" id="cv-districts" data-sec="districts" aria-labelledby="cv-h-districts">
    <h3 id="cv-h-districts">${icon("l-developed", "🏙", { size: 15 })}街区</h3>
    <div data-districts>${districtsHtml(m, undefined, null)}</div>
  </section>`;
}

// --- economy -------------------------------------------------------------------------------------------------------
function economy(m) {
  const c = m.city, nat = m.nation, n = nat.nation;
  const r = c.ranks || {};
  const cities = m.cityList;
  const perCap = c.gdp != null && c.population ? c.gdp / c.population : null;
  const gdpBase = c.gdp_year != null && nat.gdp_by_year ? nat.gdp_by_year[String(c.gdp_year)] : null;
  const provPerCap = gdpBase && n.population ? gdpBase / n.population : null;
  const yields = nat.yields.map((y) => {
    const v = c.yields?.[y.key];
    const rk = r[y.key];
    return `<div class="cv-yield" style="--yc:${esc(y.color)}" title="${esc(y.label)}: ${esc(y.description || "")}">
      <div class="ico">${glyph(y, 20)}</div><div class="val">${yieldValue(y, v)}</div>
      <div class="lbl">${esc(y.key === "gold" ? "GDP" : y.label)}</div>
      ${rk != null ? `<div class="rk">#${rk} <small>/ ${countOf(cities, y.key)}</small></div>` : ""}</div>`;
  }).join("");
  const gi = m.gdpInds;
  const maxShare = gi.length ? Math.max(...gi.map((d) => Math.max(d.share, d.natShare))) : 1;
  const gdpRow = (d) => d.undisclosed
    ? `<div class="cv-ind und" title="未拆分的余额：${esc(d.missing.map((k) => nat.industries?.[k] || k).join("、") || "若干行业")}。这是该县级单位 GDP 减去所有已拆分行业后的余额。">
      <span class="cv-ind-ic" style="--bg:${esc(d.color)}">${icon(d.icon, "?", { size: 13 })}</span>
      <span class="cv-ind-n">${esc(d.short)}</span>
      <span class="cv-ind-v">${money(d.value)} <small>${pct(d.share, 0)}</small></span>
      ${bar(d.share / maxShare, "#7c8494", 0)}
    </div>`
    : `<div class="cv-ind" title="${esc(d.label)}：${money(d.value)}（占该县级单位 GDP 的 ${pct(d.share)}；全国 ${pct(d.natShare)}）${d.estimated ? "。按公布的三次产业增加值与全国行业结构拆分。" : ""}">
      <span class="cv-ind-ic" style="--bg:${esc(d.color)}">${icon(d.icon, "•", { size: 13 })}</span>
      <span class="cv-ind-n">${esc(d.short)}${lqBadge(d.lq)}</span>
      <span class="cv-ind-v">${d.estimated ? "≈" : ""}${money(d.value)} <small>${pct(d.share, 0)}</small></span>
      ${bar(d.share / maxShare, d.lq != null && d.lq >= 1.25 ? "#9fd76a" : "#c9a45c", d.natShare / maxShare)}
    </div>`;
  return `
  <section class="cv-sec" id="cv-economy" data-sec="economy" aria-labelledby="cv-h-economy">
    <h3 id="cv-h-economy">${icon("y-gold", "💰", { size: 15 })}经济</h3>
    <div class="cv-gdp">
      <div><span class="lbl">GDP${c.gdp_year ? ` (${c.gdp_year})` : ""}</span><b>${money(c.gdp)}</b>${r.gdp != null ? `<small>#${r.gdp} / ${countOf(cities, "gdp")}</small>` : ""}</div>
      <div><span class="lbl">人均 GDP</span><b>${money(perCap)}</b>${
        provPerCap ? `<small class="${perCap >= provPerCap ? "good" : "bad"}">全国 ${money(provPerCap)}${c.gdp_year ? ` (${c.gdp_year})` : ""}</small>` : ""}</div>
      <div><span class="lbl">占全国 GDP 比重</span><b>${c.gdp != null && gdpBase ? pct(c.gdp / gdpBase, 2) : "–"}</b><small>人口占 ${pct(c.population / n.population, 2)}${gdpBase ? ` · ${c.gdp_year} 年全国合计` : ""}</small></div>
    </div>
    <h4 class="cv-h4">产出 <span class="muted">在县级单位中的排名</span></h4>
    <div class="cv-yields">${yields}</div>
    <h4 class="cv-h4">各行业 GDP <span class="muted">刻度 = 全国占比</span></h4>
    ${gi.length ? `<div class="cv-inds">${gi.slice(0, 8).map(gdpRow).join("")}</div>
      ${gi.length > 8 ? `<details class="cv-more"><summary>全部 ${gi.length} 个行业</summary><div class="cv-inds">${gi.slice(8).map(gdpRow).join("")}</div></details>` : ""}`
      : `<p class="muted cv-note">该县级单位没有行业细分数据。</p>`}
    <p class="cv-note">本县级单位 GDP 为 ${c.gdp_year ? `${c.gdp_year} 年` : "未公布"}的当年价格数值（分县地区生产总值汇编）；行业占比以该县级单位自己的 GDP 为分母。×N = 该行业的 GDP 占比与它在全国 GDP 中的占比之比。${
      gi.some((d) => d.estimated) ? " ≈ 表示按公布的三次产业增加值与全国行业结构拆分：县级单位一级只公布三次产业，不公布 19 个行业。" : ""}${
      gi.some((d) => d.undisclosed) ? " 未拆分 = 无法对应到任何行业的余额。" : ""}</p>
  </section>`;
}

// --- workforce -----------------------------------------------------------------------------------------------------
function workforce(m) {
  const cards = m.inds.map((d) => {
    const spec = d.lq != null && d.lq >= 1.25;
    return `<div class="cv-bld${spec ? " spec" : ""}" title="${esc(d.label)}：${int(d.jobs)} 名居民在此行业工作（${pct(d.share)}；全国 ${pct(d.natShare)}）">
      ${medallion(d.icon, "•", d.color, 17)}
      <div class="cv-bld-t"><span class="cv-bld-n">${esc(d.short)}</span>
        <span class="cv-bld-v">${compact(d.jobs)} <small>${pct(d.share, 1)}</small></span></div>
      ${lqBadge(d.lq)}
    </div>`;
  }).join("");
  return `
  <section class="cv-sec" id="cv-workforce" data-sec="workforce" aria-labelledby="cv-h-workforce">
    <h3 id="cv-h-workforce">${icon("y-production", "⚙️", { size: 15 })}劳动力</h3>
    <p class="cv-lead">该县级单位 ${int(m.city.employed)} 名就业居民按行业的工作分布。<span class="cv-lq hi">×N</span> 比较某行业的就业占比与其在全国的占比。</p>
    <div class="cv-blds">${cards || `<p class="muted cv-note">没有行业数据。</p>`}</div>
    <p class="cv-note">${esc(m.nation.vintage)}。20 个行业的就业人数直接来自第七次全国人口普查分县表的「按行业分组的人口」（10% 住户抽样长表，已按本县实际抽样率放大回全人口口径），不是分行业建制单位统计。地图上的街区由同一份数据得到：参见“街区”。</p>
  </section>`;
}

// --- resources -----------------------------------------------------------------------------------------------------
function resources(m) {
  const list = m.sites.map((s, k) => {
    const t = s.type;
    const val = resourceValue(s.item, t, compact);
    return `<button type="button" class="cv-site" data-site="${k}" title="飞往 ${esc(s.item.name)}">
      <span class="cv-med" style="--bg:${esc(t?.color || "#3a4a5e")}">${glyph(t, 16)}</span>
      <span class="cv-site-t"><b>${esc(s.item.name)}</b><small>${esc(t?.name || s.item.type)}${s.item.state ? ` · ${esc(s.item.state)}` : ""}</small>
        ${s.item.detail ? `<small class="cv-site-d">${esc(s.item.detail)}</small>` : ""}</span>
      <span class="cv-site-v">${esc(val)}<i aria-hidden="true">›</i></span>
    </button>`;
  }).join("");
  const mw = m.sites.filter((s) => s.type?.unit === "MW").reduce((a, s) => a + (s.item.value || 0), 0);
  const summary = m.sites.length
    ? `<p class="cv-lead">${m.sites.length} 个已标注地点${
      mw ? ` · 已标注发电装机容量 ${mw >= 1000 ? `${(mw / 1000).toFixed(1)} GW` : `${Math.round(mw)} MW`}` : ""}。点击任意一个即可飞往该地。</p>`
    : `<p class="muted cv-note">该县级单位没有已标注的资源地点。仅标注大型地点（每种类型都有规模门槛）。</p>`;
  return `
  <section class="cv-sec" id="cv-resources" data-sec="resources" aria-labelledby="cv-h-resources">
    <h3 id="cv-h-resources">${icon("resources", "⛏️", { size: 15 })}资源</h3>
    ${summary}
    <div class="cv-sites">${list}</div>
    ${m.sites.length ? `<p class="cv-note">列出六边形中心位于该县级单位内的地点。仅为已标注地点，并非该县级单位的全部产能。</p>` : ""}
  </section>`;
}

// --- compare -------------------------------------------------------------------------------------------------------
/** Share of the employed in one of the three sectors (from the derived 19-industry jobs table). */
function sectorShare(c, sector) {
  const j = c.jobs || {};
  const total = c.employed || Object.values(j).reduce((a, v) => a + (v || 0), 0);
  if (!(total > 0)) return null;
  const first = j.agriculture || 0;
  const second = (j.mining || 0) + (j.construction || 0) + (j.manufacturing || 0);
  const third = total - first - second;
  return (sector === "primary" ? first : sector === "secondary" ? second : third) / total;
}

const COMPARE = {
  size: [
    ["人口", (c) => c.population, (v) => popShort(v)],
    ["人均 GDP", (c) => (c.gdp != null && c.population ? c.gdp / c.population : null), money],
    ["GDP", (c) => c.gdp, money],
    ["城镇化率", (c) => c.urban_rate, (v) => pct(v)],
  ],
  structure: [
    ["就业率", (c) => (c.employed != null && c.population ? c.employed / c.population : null), (v) => pct(v)],
    ["第一产业就业", (c) => sectorShare(c, "primary"), (v) => pct(v)],
    ["第二产业就业", (c) => sectorShare(c, "secondary"), (v) => pct(v)],
    ["第三产业就业", (c) => sectorShare(c, "tertiary"), (v) => pct(v)],
  ],
};

export function compareTable(m, set = "size") {
  const rows = [m.city, ...m.peers];
  const cols = COMPARE[set] || COMPARE.size;
  const max = cols.map(([, f]) => Math.max(...rows.map((c) => Math.abs(f(c) ?? 0))) || 1);
  const colLabel = (l) => l === "GDP" && m.city?.gdp_year ? `GDP ${m.city.gdp_year}` : l;
  return `<div class="cv-cmp" role="table" aria-label="${esc(m.city.name)} 及其同类县级单位">
    <div class="cv-cmp-r cv-cmp-h" role="row"><span role="columnheader">县级单位</span>${cols.map(([l]) => `<span role="columnheader">${esc(colLabel(l))}</span>`).join("")}</div>
    ${rows.map((c, k) => `<div class="cv-cmp-r${k === 0 ? " me" : ""}" role="row">
      <span role="cell">${k === 0 ? `<b class="cv-cmp-n">${esc(c.name)}</b>` : `<button type="button" class="cv-cmp-n" data-peer="${esc(c.id)}" title="在城市视图中打开 ${esc(c.full || c.name)}">${esc(c.name)}</button>`}<small>${esc((c.states || []).join("–"))}</small></span>
      ${cols.map(([, f, fmt], j) => {
        const v = f(c);
        const col = v != null && v < 0 ? "#f08a6a" : k === 0 ? "#ecd08e" : "#8fa6bd";
        return `<span role="cell"><em>${v == null ? "–" : esc(fmt(v))}</em>${bar(v == null ? 0 : Math.abs(v) / max[j], col)}</span>`;
      }).join("")}
    </div>`).join("")}
  </div>`;
}

function compare(m) {
  return `
  <section class="cv-sec" id="cv-compare" data-sec="compare" aria-labelledby="cv-h-compare">
    <h3 id="cv-h-compare">${icon("layers", "⚖️", { size: 15 })}对比</h3>
    <p class="cv-lead">人口最接近的 ${m.peers.length} 个县级单位。点击任意一个即可打开它。</p>
    <div class="cv-seg" role="group" aria-label="指标">
      <button type="button" data-set="size" aria-pressed="true">规模与财富</button>
      <button type="button" data-set="structure" aria-pressed="false">就业结构</button>
    </div>
    <div data-compare>${compareTable(m, "size")}</div>
  </section>`;
}

function footer(m) {
  const nat = m.nation;
  return `<div class="cv-foot">数据来源：${esc(nat.vintage)}；GDP：本县级单位 ${m.city?.gdp_year || "未公布"} 年、全国 ${nat.nation?.gdp_year || "—"} 年，均为当年价格；七普与各县级单位统计公报；
    DataV 行政边界；MODIS 土地覆盖；USGS 地震目录。排名涵盖地图上全部 ${m.cityList.length} 个县级单位。
    <a href="#" data-pedia>年鉴 ›</a></div>`;
}

/**
 * Fill the dock. handlers: {onClose, onState(idx), onPeer(id), onSite(site), onSiteHover(site|null), onPedia,
 * loadCounties() → Promise<counties.json|null>, loadData(name) → Promise<data|null>, onDistricts(list)} (the
 * county's districts once districts.json is in, for the map plaques).
 */
/**
 * Scrolls the dock to a section (its tab id, e.g. "districts"). Citizens and districts arrive later and change the
 * heights above, so the section is re-aligned as they do, for up to 4 s or until the user scrolls themselves.
 */
export function goToSection(el, id) {
  const sec = el?.querySelector(`[data-sec="${id}"]`);
  if (!sec) return false;
  const align = () => {
    const nav = el.querySelector(".cv-tabs");
    el.scrollTop = Math.max(0, sec.offsetTop - (nav?.offsetHeight || 0) - 4);
    el.onscroll?.(); // the tab spy (a scroll event is not always sent for a programmatic jump)
  };
  align();
  let ro = null;
  const stop = () => {
    ro?.disconnect();
    ro = null;
    for (const t of ["wheel", "touchstart", "keydown", "pointerdown"]) el.removeEventListener(t, stop);
  };
  for (const t of ["wheel", "touchstart", "keydown", "pointerdown"]) el.addEventListener(t, stop, { passive: true });
  if (typeof ResizeObserver === "function") {
    ro = new ResizeObserver(() => { if (sec.isConnected) align(); else stop(); });
    for (const c of el.children) ro.observe(c);
  }
  setTimeout(stop, 4000);
  return true;
}

export function render(el, m, h) {
  el.classList.add("cv-dock");
  el.style.setProperty("--sc", css(m.stateRGB));
  el.innerHTML = header(m) + citizens(m) + districts(m) + economy(m) + workforce(m) + resources(m) + compare(m) + footer(m);
  el.scrollTop = 0;

  el.querySelector("[data-close]").onclick = () => h.onClose();
  el.querySelectorAll("[data-state]").forEach((b) => (b.onclick = () => h.onState(+b.dataset.state)));
  el.querySelector("[data-pedia]").onclick = (e) => { e.preventDefault(); h.onPedia(); };

  // Sites: hover lights the hex on the map, click flies there.
  el.querySelectorAll("[data-site]").forEach((b) => {
    const s = m.sites[+b.dataset.site];
    b.onclick = () => h.onSite(s);
    b.onmouseenter = b.onfocus = () => h.onSiteHover(s);
    b.onmouseleave = b.onblur = () => h.onSiteHover(null);
  });

  // Compare: metric sets and peer links (delegated, the table is re-rendered).
  const cmp = el.querySelector("[data-compare]");
  el.querySelectorAll("[data-set]").forEach((b) => (b.onclick = () => {
    el.querySelectorAll("[data-set]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    cmp.innerHTML = compareTable(m, b.dataset.set);
  }));
  cmp.addEventListener("click", (e) => {
    const b = e.target.closest("[data-peer]");
    if (b) h.onPeer(b.dataset.peer);
  });

  // Tabs scroll to their section; the active tab follows the scroll position.
  const nav = el.querySelector(".cv-tabs");
  const tabs = [...el.querySelectorAll("[data-tab]")];
  const secs = tabs.map((t) => el.querySelector(`[data-sec="${t.dataset.tab}"]`));
  tabs.forEach((t, k) => (t.onclick = () => {
    const top = secs[k].offsetTop - nav.offsetHeight - 4;
    el.scrollTo({ top, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }));
  const spy = () => {
    const y = el.scrollTop + nav.offsetHeight + 24;
    let k = 0;
    secs.forEach((s, j) => { if (s.offsetTop <= y) k = j; });
    if (el.scrollTop + el.clientHeight >= el.scrollHeight - 4) k = secs.length - 1;
    tabs.forEach((t, j) => t.classList.toggle("on", j === k));
  };
  el.onscroll = spy;
  spy();

  // Citizens and districts arrive with their files (each loaded once, on demand).
  const czHost = el.querySelector("[data-citizens]");
  Promise.resolve(h.loadData?.("citizens")).then((data) => {
    if (!czHost.isConnected) return;
    czHost.innerHTML = citizensHtml(m, data ?? null);
    mountCitizens(czHost, m, data);
  }, () => { if (czHost.isConnected) czHost.innerHTML = citizensHtml(m, null); });
  const dHost = el.querySelector("[data-districts]");
  const typeSlot = el.querySelector("[data-ctype]");
  Promise.all([h.loadData?.("districts"), Promise.resolve(h.loadData?.("military")).catch(() => null)]).then(([dd, mil]) => {
    if (!dHost.isConnected) return;
    dHost.innerHTML = districtsHtml(m, dd ?? null, mil ?? null);
    typeSlot.innerHTML = badgeHtml(m, dd ?? null);
    h.onDistricts?.(dd ? cityDistricts(dd, mil, m.city.id) : []);
  }, () => { if (dHost.isConnected) dHost.innerHTML = districtsHtml(m, null, null); });

  // Member counties arrive with counties.json (loaded once, on demand).
  const host = el.querySelector("[data-counties]");
  Promise.resolve(h.loadCounties()).then((data) => {
    if (host.isConnected) host.innerHTML = countiesTable(m, data);
  }, () => { if (host.isConnected) host.innerHTML = `<p class="muted cv-note">县级数据表不可用。</p>`; });
}
