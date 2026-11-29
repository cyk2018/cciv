// Culture advisor ("Keeper of Wonders"): China's scenic areas, heritage sites, universities and landmark works
// (wonders.json), plus the disaster record (disasters.json: the earthquake catalogue and major-flood years).
import { esc, fin, el as mk } from "../core/util.js";
import { int, pct, money, count3 } from "../core/fmt.js";
import { barList, shareBar } from "../core/charts.js";
import { createTable } from "../core/table.js";
import { section, tiles, segmented, mapPicker, sourcesHtml } from "../core/view.js";
import { rowsHighlight } from "../core/data.js";
import { frameBox, focusPoint } from "../core/frame.js";

const KIND = {
  natural: { label: "自然", color: "#6aa84f" },
  monument: { label: "遗产", color: "#c9a43a" },
  university: { label: "大学", color: "#4a86d6" },
  landmark: { label: "地标", color: "#e0b54c" },
};
const RULE_TITLE = { scenic: "A 级景区与世界遗产", heritage: "博物馆与遗产地", research_university: "研究型大学", landmark: "工程地标" };
const DIS_COLOR = { earthquake: "#b5563f", flood: "#2f7fa8", landslide: "#8a6a3a", drought: "#c9a45c", hail: "#7f8fa6", other: "#9a9aa8" };

export async function mount(ctx) {
  const { app, data, el, link } = ctx;
  const disastersP = app.loadData("disasters").catch(() => null); // lazy: only this advisor needs it
  const won = await app.loadData("wonders");
  const { states: stLevel, counties } = data.levels;

  // --- headline -------------------------------------------------------------------------------------------------
  const wonders = (won?.wonders || []).map((w) => ({ ...w, key: w.id }));
  const byKind = (k) => wonders.filter((w) => w.kind === k).length;
  const tileEl = mk("div");
  el.appendChild(tileEl);
  const drawTiles = (dis) => {
    const nat = won?.national || {};
    tileEl.innerHTML = tiles([
      { label: "奇迹", value: int(wonders.length), sub: `${byKind("natural")} 处景区 · ${byKind("monument")} 处遗产 · ${byKind("university")} 所大学 · ${byKind("landmark")} 项地标` },
      { label: "景区游客", value: nat.park_visits ? `${count3(nat.park_visits)} 万人次` : "–", sub: `所列景区合计，${nat.park_visits_year || ""}` },
      dis?.noaa?.national
        ? { label: "重大灾害", value: int(dis.noaa.national.events), sub: `${dis.noaa.years?.join("–") || ""} · 直接损失 ${money(dis.noaa.national.cost_usd)}` }
        : { label: "世界遗产", value: int(nat.protected_sites?.["中国世界遗产合计"]?.value), sub: "全国合计（省级口径）" },
    ]);
  };
  drawTiles(null);

  // --- map colour -----------------------------------------------------------------------------------------------
  const mapRow = mk("div", "adv-sec adv-mapsec");
  el.appendChild(mapRow);
  mapPicker(ctx, mapRow, {
    value: "terrain",
    options: [
      { value: "terrain", label: "地形", lens: () => null },
      ...(app.lensById?.get("tourism") ? [{ value: "tourism", label: "旅游收入", lens: () => "tourism" }] : []),
      ...(app.lensById?.get("quakes") ? [{ value: "quakes", label: "地震频次", lens: () => "quakes" }] : []),
    ],
  });

  // --- wonders --------------------------------------------------------------------------------------------------
  let wonderBars = [];
  const bubbles = ctx.bubbles("wonders", {
    rMax: 9, minR: 9, alpha: 0.28,
    tip: (b) => `<b>${esc(b.it.name)}</b><br>${esc(RULE_TITLE[b.it.rule] || b.it.kind)} #${b.it.rank} · ${esc(metricText(b.it))}${b.it.curated ? `<br><span class="sub">人工挑选，非按数据排名</span>` : ""}`,
    onHover: (b) => { for (const w of wonderBars) w.setHot(b ? b.key : null); },
    onClick: (b) => flyTo(b.it),
  });
  if (won && wonders.length) {
    const wBody = section(el, { title: "奇迹", kicker: "每处都依据公布的规则选出", note: "悬停某处奇迹可在地图上找到它；点击即可飞过去。景区按年接待游客量排名，大学按公开科研经费排名；工程地标则是人工挑选的清单。" });
    let kind = "all";
    segmented(wBody, {
      label: "类别", value: kind,
      options: [{ value: "all", label: "全部" }, ...Object.entries(KIND).filter(([k]) => byKind(k)).map(([k, v]) => ({ value: k, label: v.label }))],
      onChange: (v) => { kind = v; drawWonders(); },
    });
    const wHost = mk("div");
    wBody.appendChild(wHost);
    function drawWonders() {
      wHost.innerHTML = "";
      wonderBars = [];
      const vis = wonders.filter((w) => kind === "all" || w.kind === kind);
      for (const rule of won.rules || []) {
        const list = vis.filter((w) => w.rule === rule.id);
        if (!list.length) continue;
        wHost.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">${esc(RULE_TITLE[rule.id] || rule.id)}</h4><p class="adv-note adv-rule">${esc(rule.text)}</p>`);
        const host = mk("div");
        wHost.appendChild(host);
        const val = (w) => (w.kind === "university" ? w.metrics?.rd_usd : w.metrics?.visits ?? w.metrics?.capacity_mw ?? w.metrics?.passengers_10k ?? null);
        wonderBars.push(barList(host, {
          rank: !rule.curated, compact: true, ariaLabel: RULE_TITLE[rule.id] || rule.id,
          rows: list.map((w) => ({ key: w.key, label: w.short || w.name, full: w.name, sub: w.state, value: val(w), text: metricText(w), color: KIND[w.kind]?.color })),
          onHover: (r) => {
            const w = r ? wonders.find((x) => x.key === r.key) : null;
            link.hover(w ? { cells: new Set(w.cells && w.cells.length ? w.cells : w.cell != null ? [w.cell] : []), label: w.short || w.name } : null);
            bubbles.setHot(w ? w.key : null);
          },
          onClick: (r) => flyTo(wonders.find((x) => x.key === r.key)),
        }));
      }
      bubbles.set(vis.filter((w) => fin(w.x) && fin(w.y)).map((w) => ({ key: w.key, x: w.x, y: w.y, value: 1, color: KIND[w.kind]?.color || "#ccc", it: w })), { vMax: 1 });
    }
    drawWonders();
    wBody.insertAdjacentHTML("beforeend", `<p class="adv-note">地图标记：<i class="dot" style="background:${KIND.natural.color}"></i>自然 · <i class="dot" style="background:${KIND.monument.color}"></i>遗产 · <i class="dot" style="background:${KIND.university.color}"></i>大学 · <i class="dot" style="background:${KIND.landmark.color}"></i>地标。</p>`);
    const ps = won.national?.protected_sites || {};
    if (Object.keys(ps).length) {
      wBody.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">全国遗产与文保总量</h4><div class="adv-chiplist">${Object.entries(ps).map(([k, v]) => `<span class="adv-fchip">${esc(k.replace(/^中国/, ""))}：<b>${esc(String(v.value))}${esc(v.unit || "")}</b></span>`).join("")}</div>
        <p class="adv-note">这些是全国公布的省级合计，不摊到任何省份或县级单位，因此不与上面的景区条目相加。</p>`);
    }
  } else el.insertAdjacentHTML("beforeend", `<p class="adv-empty pad">wonders.json 尚未构建。</p>`);
  function flyTo(w) {
    if (!w) return;
    if (w.cells && w.cells.length > 2) {
      const b = app.highlightBounds({ cells: new Set(w.cells) });
      if (b) return frameBox(app, b, { pad: 60, maxScale: 3 });
    }
    focusPoint(app, w.x, w.y, Math.min(app.cam.maxScale, Math.max(app.cam.scale, (app.cam.fitScale || 1) * 3.2)));
  }

  // --- disasters (lazy) -----------------------------------------------------------------------------------------
  const dSec = section(el, { title: "灾害记录", kicker: "中国地震台网目录 · 应急管理部与统计公报" });
  dSec.innerHTML = `<p class="adv-loading">正在读取灾害记录……</p>`;
  const srcEl = mk("div");
  el.appendChild(srcEl);
  const drawSources = (dis) => {
    srcEl.innerHTML = sourcesHtml(data, [...(won?.sources || []), ...(dis?.sources || [])], [
      "灾害记录统计的是公开目录中被记录下来的事件，不是损失程度，也不等于灾害发生次数：未命中具体县级单位的事件只计入省份与全国合计。",
      "全国层面的年度损失（应急管理厅决算）与这里的事件目录口径不同，不能与省份数字相加。",
      "景区游客量只把来源公布过客流量的单一景区相加，是下限，不是全国旅游人次。地标属于编辑性选择。",
      "大学科研经费：中国大学为学校公布的到校科研总经费；电子科技大学只公开学生规模，不参与经费排序。",
    ]);
  };
  drawSources(null);
  let dState = null, dCounty = null;
  // The disaster records arrive after the rest of the dashboard is up (the view may be gone by then).
  disastersP.then((dis) => {
    if (!active()) return;
    if (!dis) dSec.innerHTML = `<p class="adv-empty">disasters.json 尚未构建。</p>`;
    else drawDisasters(dis);
    drawTiles(dis);
    drawSources(dis);
  });

  function drawDisasters(D) {
    dSec.innerHTML = "";
    const fema = D.fema || {}, noaa = D.noaa || {};
    dSec.insertAdjacentHTML("beforeend", `<p class="adv-callout adv-caveat">这是「被记录的事件数」，不是损失程度，也不等于灾害发生次数。</p><p class="adv-note">${esc(fema.rule || "")}</p>`);
    // County rows by geoid.
    const cols = fema.counties?.columns || [];
    const ci = Object.fromEntries(cols.map((k, j) => [k, j]));
    const cRows = new Map((fema.counties?.rows || []).map((r) => [r[ci.geoid], r]));
    const types = fema.types || [];
    const nat = {};
    for (const s of Object.values(fema.states || {})) for (const [k, v] of Object.entries(s.by_type || {})) nat[k] = (nat[k] || 0) + (v || 0);
    const natTotal = Object.values(fema.states || {}).reduce((a, s) => a + (s.total || 0), 0);
    dSec.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">${int(natTotal)} 起重大灾害记录（${esc(String(fema.window?.[0] ?? "1902").slice(0, 4))} 年以来，按类型分）</h4>`);
    const typeCounties = (id) => counties ? counties.rows.filter((r) => { const x = cRows.get(r.key); return x && x[ci[id]] > 0; }) : [];
    shareBar(dSec, {
      parts: types.map((t) => ({ key: t.id, label: t.name, value: nat[t.id] || 0, color: DIS_COLOR[t.id] || "#999", text: int(nat[t.id] || 0) })).filter((p) => p.value > 0),
      onHover: (p) => link.hover(p ? rowsHighlight(counties, typeCounties(p.key), { dim: true, label: `有${p.label}记录的县级单位` }) : null),
    });

    // Prefectures.
    const abbrs = [...new Set(Object.keys(fema.states || {}))];
    const sum = (o) => Object.values(o || {}).reduce((a, v) => a + (fin(v) ? v : 0), 0);
    const sRows = abbrs.map((a) => {
      const f = fema.states?.[a], n = noaa.states?.[a], row = stLevel.byKey.get(a);
      return { key: a, name: row?.name || a, row, fema: f?.total ?? null, nEvents: n ? sum(n.count) : null, nCost: n ? sum(n.cost_usd) : null, n };
    }).filter((r) => (r.fema || 0) > 0 || (r.nEvents || 0) > 0);
    dSec.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">按省份</h4>`);
    dState = createTable(dSec, {
      caption: "各省份灾害", rank: true, maxHeight: 240, search: "搜索省份",
      rows: sRows,
      columns: [
        { key: "name", label: "省份", align: "l", width: "minmax(0,1.4fr)", value: (r) => r.name, html: (r) => `${esc(r.name)}${r.row ? "" : ` <span class="sub">地图外</span>`}` },
        { key: "fema", label: "灾害记录", short: "灾害记录", value: (r) => r.fema, text: (r) => (fin(r.fema) ? int(r.fema) : "–") },
        { key: "nEvents", label: "重大事件", short: "重大事件", value: (r) => r.nEvents, text: (r) => (fin(r.nEvents) ? int(r.nEvents) : "–"), title: `波及该省份的重大事件，${(noaa.years || []).join("–")}` },
        { key: "nCost", label: "直接损失", short: "直接损失", value: (r) => r.nCost, text: (r) => money(r.nCost), bar: { max: Math.max(...sRows.map((r) => r.nCost || 0), 1), color: "rgba(181,86,63,.3)" }, title: `该省份在这些事件中公布过的直接经济损失（${noaa.unit || "元"}）` },
      ],
      sort: { key: "nCost", dir: "desc" },
      onHover: (r) => link.hover(r?.row ? rowsHighlight(stLevel, [r.row], { dim: true }) : null),
      onClick: (r) => { if (r.row) stLevel.focus(r.row); },
    });
    dSec.insertAdjacentHTML("beforeend", `<p class="adv-note">${esc(noaa.rule || "")}</p>`);

    // Counties with the most records.
    if (counties) {
      dSec.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">记录次数最多的县级单位</h4>`);
      const rows = counties.rows.filter((r) => cRows.has(r.key)).map((r) => ({ ...r, dx: cRows.get(r.key) }));
      dCounty = createTable(dSec, {
        caption: "按灾害记录次数排列的县级单位", rank: true, maxHeight: 240, search: "搜索县级单位", rows,
        columns: [
          { key: "name", label: "县级单位", align: "l", width: "minmax(0,1.6fr)", value: (r) => r.name, html: (r) => `${esc(r.name)} <span class="sub">${esc(r.sub)}</span>` },
          { key: "total", label: "记录次数", value: (r) => r.dx[ci.total], text: (r) => int(r.dx[ci.total]), bar: { max: Math.max(...rows.map((r) => r.dx[ci.total] || 0), 1), color: "rgba(207,106,74,.3)" } },
          { key: "top", label: "主要类型", align: "l", width: "minmax(0,1fr)", hideBelow: 380, value: (r) => topType(r.dx), text: (r) => types.find((t) => t.id === topType(r.dx))?.name || "–" },
          { key: "last", label: "最近", align: "l", width: "78px", value: (r) => r.dx[ci.last_date], text: (r) => r.dx[ci.last_date] || "–" },
        ],
        sort: { key: "total", dir: "desc" },
        onHover: (r) => link.hover(r ? rowsHighlight(counties, [counties.byKey.get(r.key)]) : null),
        onClick: (r) => counties.focus(counties.byKey.get(r.key)),
      });
      function topType(x) {
        let best = null, bv = 0;
        for (const t of types) if ((x[ci[t.id]] || 0) > bv) { bv = x[ci[t.id]]; best = t.id; }
        return best;
      }
    }

    // The event catalogue.
    const events = (fema.events || []).slice().sort((a, b) => String(b.date || "").localeCompare(String(a.date || "")));
    if (events.length) {
      dSec.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">事件目录（${int(events.length)} 起）</h4>`);
      createTable(dSec, {
        caption: "重大灾害事件", maxHeight: 260, rowKey: (r) => r.id,
        rows: events,
        columns: [
          { key: "date", label: "日期", align: "l", width: "86px", value: (r) => r.date, text: (r) => r.date },
          { key: "title", label: "事件", align: "l", width: "minmax(0,2fr)", value: (r) => r.title, html: (r) => `<i class="dot" style="background:${DIS_COLOR[r.type] || "#999"}"></i>${esc(r.title)}`, tip: (r) => r.place || r.title },
          { key: "state", label: "省份", align: "l", width: "54px", value: (r) => r.state, text: (r) => r.state || "–" },
          { key: "deaths", label: "遇难", value: (r) => r.deaths, text: (r) => (fin(r.deaths) ? int(r.deaths) : "–"), title: "来源公布的遇难人数" },
          { key: "loss", label: "直接损失", value: (r) => r.loss_yuan, text: (r) => (fin(r.loss_yuan) ? money(r.loss_yuan) : "未公布"), hideBelow: 420 },
        ],
        sort: { key: "date", dir: "desc" },
        onHover: (r) => {
          if (!r) return link.hover(null);
          const row = r.county ? counties?.byKey.get(r.county) : null;
          const i = stLevel.byKey.get(r.state)?.ref;
          link.hover(row ? rowsHighlight(counties, [row], { dim: true, label: r.title }) : i != null ? { states: new Set([i]), dimOthers: true, label: r.state } : null);
        },
        onClick: (r) => {
          const row = r.county ? counties?.byKey.get(r.county) : null;
          if (row) return counties.focus(row);
          const b = r.cell != null ? app.highlightBounds({ cells: new Set([r.cell]) }) : null;
          if (b) frameBox(app, b, { pad: 50, maxScale: 2.6 });
        },
      });
    }

    // Losses by year and the costliest events.
    const years = noaa.national?.by_year || [];
    if (years.length) {
      dSec.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">每年事件数，${(noaa.years || []).join("–")}（${esc(noaa.unit || "直接经济损失")}）</h4>`);
      dSec.appendChild(columnChart(years, (y) => y.events, (y) => `${y.year} 年：${y.events} 起事件${fin(y.cost_usd) ? `，${money(y.cost_usd)}` : "，金额未公布"}`));
      const worst = (noaa.national?.costliest || []).filter((e) => fin(e.cost_usd));
      if (worst.length) {
        dSec.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">损失最大</h4><ol class="adv-olist">${worst.map((e) => `<li><b>${esc(e.name)}</b> <span class="sub">${money(e.cost_usd)}${fin(e.deaths) ? ` · ${int(e.deaths)} 人遇难` : ""}</span></li>`).join("")}</ol>`);
      }
    }
    const prov = Object.entries(fema.province_losses || {});
    if (prov.length) {
      dSec.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">全国年度自然灾害损失</h4><div class="adv-chiplist">${prov.map(([y, v]) => `<span class="adv-fchip">${esc(y)} 年：<b>${esc((v.loss_wan / 10000).toFixed(2))} 亿元</b>${v.affected_person_times_wan ? ` · ${esc(v.affected_person_times_wan)} 万人次受灾` : ""}</span>`).join("")}</div>
        <p class="adv-note">来自应急管理部部门决算与统计公报，口径与上面的事件目录不同，不可相加。</p>`);
    }
  }

  const api = {
    onMapHover(h) {
      const owner = h.cell >= 0 ? app.w.raw.owner[h.cell] : -1;
      const sr = owner >= 0 ? stLevel.rows[owner] : null;
      dState?.setHot(sr ? sr.key : null, false);
      const c = h.cell >= 0 && counties ? counties.rowAtCell(h.cell) : null;
      dCounty?.setHot(c ? c.key : null, false);
      if (h.item?.kind === "wonder") for (const w of wonderBars) w.setHot(h.item.data?.id ?? null);
    },
    onMapClick(ev) {
      if (ev.item?.kind !== "wonder") return false;
      flyTo(wonders.find((w) => w.id === ev.item.data?.id));
      return true;
    },
  };
  return api;

  function active() { return el.isConnected; }
}

function metricText(w) {
  const m = w.metrics || {};
  if (w.kind === "university") return fin(m.rd_usd) ? `${money(m.rd_usd)} 科研经费` : fin(m.enrollment) ? `${count3(m.enrollment)} 名学生` : "–";
  if (fin(m.visits)) return `${count3(m.visits)} 万人次`;
  if (fin(m.capacity_mw)) return `${int(m.capacity_mw)} MW`;
  if (fin(m.passengers_10k)) return `${count3(m.passengers_10k)} 万人次`;
  return "–";
}

/** A small SVG column chart (one column per item). */
function columnChart(items, val, label) {
  const W = 400, H = 110, m = { l: 4, r: 4, t: 6, b: 18 };
  const max = Math.max(1, ...items.map(val));
  const bw = (W - m.l - m.r) / items.length;
  const div = document.createElement("div");
  div.className = "adv-hist adv-cols-chart";
  const first = items[0]?.year, last = items[items.length - 1]?.year;
  div.innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="100%" preserveAspectRatio="none" role="img" aria-label="每年事件数">
    ${items.map((it, i) => { const h = (val(it) / max) * (H - m.t - m.b); return `<g class="bin"><rect class="hit" x="${(m.l + i * bw).toFixed(2)}" y="${m.t}" width="${bw.toFixed(2)}" height="${H - m.t - m.b}"/><rect class="bar" x="${(m.l + i * bw + 0.4).toFixed(2)}" y="${(H - m.b - h).toFixed(2)}" width="${Math.max(0.5, bw - 0.8).toFixed(2)}" height="${h.toFixed(2)}" fill="#b5563f"/><title>${esc(label(it))}</title></g>`; }).join("")}
    <line x1="${m.l}" x2="${W - m.r}" y1="${H - m.b + 0.5}" y2="${H - m.b + 0.5}" class="axis"/>
    <text x="${m.l}" y="${H - 5}" class="tick">${first ?? ""}</text><text x="${W - m.r}" y="${H - 5}" text-anchor="end" class="tick">${last ?? ""}</text>
    <text x="${m.l + 2}" y="${m.t + 9}" class="tick">最多 ${max}</text>
  </svg>`;
  return div;
}
