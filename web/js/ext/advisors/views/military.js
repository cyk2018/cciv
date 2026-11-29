// Military advisor ("General"): the PLA airfields and garrisons that public sources locate.
// China publishes no installation-level headcount, budget or boundary, so this page shows only what is
// actually published: the airfields, their tier (from published type, not from size) and their prefecture.
import { esc, fin, el as mk } from "../core/util.js";
import { int, count3 } from "../core/fmt.js";
import { sizeLegend, swatchLegend } from "../core/charts.js";
import { createTable } from "../core/table.js";
import { section, tiles, chips, segmented, mapPicker, sourcesHtml } from "../core/view.js";
import { rowsHighlight, extendData } from "../core/data.js";
import { frameBox, focusPoint } from "../core/frame.js";

const COMP_COLOR = { army: "#7d9a46", air_force: "#6fb3e0", navy: "#3f6fc2", other: "#9a9aa8" };
const COMP_SHORT = { army: "陆军", air_force: "空军", navy: "海军", other: "其他" };
const TIER_LABEL = { major: "大型", base: "基地", site: "场站" };
const TIER_RANK = { major: 0, base: 1, site: 2 };

export async function mount(ctx) {
  const { app, data, el, link } = ctx;
  await extendData(data, ["military"]);
  const mil = app.data.military;
  if (!mil) {
    el.innerHTML = `<p class="adv-empty pad">military.json 尚未构建，将军暂无内容可报告。</p>`;
    return {};
  }
  const { states: stLevel, metros } = data.levels;
  const comps = (mil.components || []).map((c) => ({ ...c, color: COMP_COLOR[c.id] || "#9a9aa8", short: COMP_SHORT[c.id] || c.name }));
  const compById = new Map(comps.map((c) => [c.id, c]));
  const insts = (mil.installations || []).map((it, i) => ({ ...it, key: it.id || String(i) }));
  const instByKey = new Map(insts.map((it) => [it.key, it]));
  const vint = mil.vintage || {};
  const st = { comps: new Set(insts.map((it) => it.component)), tier: "all", state: null };

  const byTier = (k) => insts.filter((it) => it.tier === k).length;
  const nPref = new Set(insts.map((it) => it.state)).size;

  el.insertAdjacentHTML("beforeend", tiles([
    { label: "公开定位的军用机场", value: `${int(insts.length)} 处`, sub: `${nPref} 个省份`, color: "#a9c3d6" },
    { label: "大型 / 基地 / 场站", value: `${byTier("major")} / ${byTier("base")} / ${byTier("site")}`, sub: "按公开的机场类型划分，不按人数" },
    { label: "兵力与经费", value: "未公布", sub: "中国不发布设施级数字" },
  ]) + `<p class="adv-callout">中国不公布单个军事设施的人数、面积与经费，本页也不推算：地图上的圆点表示机场跑道的位置，不是设施边界。</p>`);

  // --- map colour -----------------------------------------------------------------------------------------------
  const mapRow = mk("div", "adv-sec adv-mapsec");
  el.appendChild(mapRow);
  mapPicker(ctx, mapRow, {
    value: "terrain",
    options: [
      { value: "terrain", label: "地形", lens: () => null },
      { value: "elevation", label: "海拔", lens: () => "elevation" },
      { value: "density", label: "人口密度", lens: () => "density" },
    ],
  });

  // --- installations --------------------------------------------------------------------------------------------
  const iBody = section(el, {
    title: "军用机场与场站", kicker: esc(vint.installations || "OurAirports 2025"),
    note: `${esc(mil.rules?.installations || "")} ${esc(mil.rules?.tier || "")}`,
  });
  const counts = new Map();
  for (const it of insts) counts.set(it.component, (counts.get(it.component) || 0) + 1);
  const compChips = chips(iBody, {
    label: "军种",
    items: comps.filter((c) => counts.get(c.id)).map((c) => ({ key: c.id, label: c.short, color: c.color, count: counts.get(c.id) })),
    onChange: (on) => { st.comps = on; apply(); },
  });
  const tRow = mk("div", "adv-row");
  iBody.appendChild(tRow);
  segmented(tRow, {
    label: "级别", value: st.tier,
    options: [{ value: "all", label: "全部" }, { value: "major", label: "大型" }, { value: "base", label: "基地" }, { value: "site", label: "场站" }],
    onChange: (v) => { st.tier = v; apply(); },
  });
  const stateChip = mk("div", "adv-row adv-filterbar");
  iBody.appendChild(stateChip);
  stateChip.addEventListener("click", (e) => { if (e.target.closest("[data-clear-state]")) setState(null); });
  iBody.insertAdjacentHTML("beforeend", swatchLegend(comps.filter((c) => counts.get(c.id)).map((c) => ({ label: c.short, color: c.color })), "军种"));
  const instTable = createTable(iBody, {
    caption: "公开定位的军用机场", search: "搜索机场、省份", rank: true, maxHeight: 300,
    searchText: (r) => `${r.name} ${r.name_en || ""} ${r.state} ${compById.get(r.component)?.name || ""}`,
    columns: [
      { key: "name", label: "机场", align: "l", width: "minmax(0,2fr)", value: (r) => r.name, html: (r) => `<i class="dot" style="background:${esc(compById.get(r.component)?.color || "#999")}"></i>${esc(r.name)}`, tip: (r) => `${r.name}${r.note ? ` · ${r.note}` : ""}` },
      { key: "component", label: "军种", align: "l", width: "minmax(0,.8fr)", hideBelow: 400, value: (r) => compById.get(r.component)?.short, text: (r) => compById.get(r.component)?.short || r.component },
      { key: "tier", label: "级别", align: "l", width: "48px", value: (r) => TIER_RANK[r.tier], text: (r) => TIER_LABEL[r.tier] || r.tier },
      { key: "state", label: "省份", align: "l", width: "minmax(0,.9fr)", value: (r) => r.state, text: (r) => r.state || "–" },
      { key: "county", label: "所在县级单位", align: "l", width: "minmax(0,1fr)", hideBelow: 460, value: (r) => metros.byKey.get(r.cbsa)?.name || "", text: (r) => metros.byKey.get(r.cbsa)?.name || "–" },
    ],
    rows: [], sort: { key: "state", dir: "asc" },
    onHover: (r) => { link.hover(r ? { cells: new Set([r.cell]), label: r.name } : null); bubbles.setHot(r ? r.key : null); },
    onClick: (r) => flyTo(r),
  });
  function flyTo(r) {
    focusPoint(app, r.x, r.y, Math.min(app.cam.maxScale, Math.max(app.cam.scale, (app.cam.fitScale || 1) * 3)));
  }

  // --- by prefecture ---------------------------------------------------------------------------------------------
  const sBody = section(el, {
    title: "各省份的军用机场", note: "公开资料能定位的军用机场按所在省份计数。数量反映的是公开信息的可见度，不是军力强弱：没有列入的省份未必没有设施。",
  });
  const byState = new Map();
  for (const it of insts) {
    let a = byState.get(it.state);
    if (!a) byState.set(it.state, (a = { name: it.state, key: it.state, total: 0, major: 0, base: 0, site: 0, items: [] }));
    a.total++; a[it.tier]++; a.items.push(it);
  }
  const sRows = [...byState.values()].sort((a, b) => b.total - a.total || b.major - a.major);
  const sMax = Math.max(1, ...sRows.map((r) => r.total));
  const sHost = mk("div");
  sBody.appendChild(sHost);
  const sBars = barListLike(sHost, sRows, sMax, (r) => setState(st.state === r.key ? null : r.key, true));
  const detail = mk("div", "adv-detail");
  sBody.appendChild(detail);
  function drawDetail() {
    const r = st.state ? byState.get(st.state) : null;
    if (!r) { detail.innerHTML = ""; return; }
    detail.innerHTML = `<div class="adv-card-detail"><h4 class="adv-h4">${esc(r.name)}</h4>
      ${tiles([
        { label: "军用机场", value: `${int(r.total)} 处`, sub: `大型 ${r.major} · 基地 ${r.base} · 场站 ${r.site}` },
        { label: "所在县级单位", value: `${int(new Set(r.items.map((x) => x.cbsa)).size)} 个`, sub: "公开坐标落点" },
        { label: "兵力 / 经费", value: "未公布", sub: "不作推算" },
      ])}
      <p class="adv-note">${r.items.map((x) => `${esc(x.name)}（${esc(TIER_LABEL[x.tier])}）`).join(" · ")}</p>
      <button type="button" class="adv-mini" data-unpin>关闭</button></div>`;
    detail.querySelector("[data-unpin]").addEventListener("click", () => setState(null));
  }

  // --- garrisons ------------------------------------------------------------------------------------------------
  const gBody = section(el, {
    title: "驻军城市", note: `${esc(mil.rules?.encampment || mil.rule || "")}`,
  });
  const garrisons = Object.entries(mil.cities || {}).map(([id, c]) => ({ ...c, key: id, row: metros.byKey.get(id) })).filter((g) => g.row);
  const gTable = createTable(gBody, {
    caption: "驻军城市", rank: true, maxHeight: 250, search: "搜索县级单位",
    searchText: (g) => g.row.name,
    columns: [
      { key: "name", label: "县级单位", align: "l", width: "minmax(0,1.8fr)", value: (g) => g.row.name, html: (g) => `${esc(g.row.name)} <span class="sub">${esc(g.row.sub)}</span>`, tip: (g) => `${g.row.name}：${(g.installations || []).map((id) => instByKey.get(id)?.name || id).join("、")}` },
      { key: "tier", label: "级别", align: "l", width: "minmax(0,.8fr)", value: (g) => (g.tier === "fortress" ? 0 : 1), text: (g) => (g.tier === "fortress" ? "大型机场驻地" : "驻军地") },
      { key: "n", label: "机场数", value: (g) => g.installation_count, text: (g) => `${int(g.installation_count)} 处` },
      { key: "names", label: "机场", align: "l", width: "minmax(0,2fr)", value: (g) => (g.installations || []).length, text: (g) => (g.installations || []).map((id) => instByKey.get(id)?.name || id).join("、") },
    ],
    rows: garrisons, sort: { key: "n", dir: "desc" },
    onHover: (g) => link.hover(g ? rowsHighlight(metros, [g.row]) : null),
    onClick: (g) => metros.focus(g.row),
  });
  gBody.insertAdjacentHTML("beforeend", `<p class="adv-note">级别只按公开的机场类型划分：有公开的大型军用机场记为「大型机场驻地」，其余为「驻军地」。中国不公布驻军人数，因此没有兵力与占比列。</p>`);

  el.insertAdjacentHTML("beforeend", sourcesHtml(data, mil.sources || ["osm_features_cn", "datav_boundaries_cn"], [
    esc(mil.caveats || ""),
    "军用机场的坐标来自 OurAirports 的跑道坐标；名称与用途依据公开资料，个别场站可能已转为民用或用途不明。",
    "「级别」只反映公开的机场类型（大型军用机场、基地、小型场站），与驻军规模无关。",
    "中国没有公开的靶场边界数据，因此本页不列靶场；留白而不是编造。",
    "本页不含退伍军人或现役军人居民统计：中国没有对应的居民调查口径。",
  ].filter(Boolean)));

  // --- map ------------------------------------------------------------------------------------------------------
  const bubbles = ctx.bubbles("bases", {
    rMax: 13, minR: 3.4, alpha: 0.62,
    tip: (b) => {
      const it = b.it, c = compById.get(it.component);
      return `<b>${esc(it.name)}</b><br>${esc(c?.name || it.component)} · ${esc(TIER_LABEL[it.tier] || it.tier)}${it.state ? ` · ${esc(it.state)}` : ""}${it.note ? `<br><span class="sub">${esc(it.note)}</span>` : ""}`;
    },
    onHover: (b) => {
      instTable.setHot(b ? b.key : null);
      link.hover(b ? { cells: new Set([b.it.cell]), noBeacon: true, label: b.it.name } : null);
    },
    onClick: (b) => { instTable.setHot(b.key); flyTo(b.it); },
  });
  function visible() {
    return insts.filter((it) => st.comps.has(it.component) && (st.tier === "all" || it.tier === st.tier) && (!st.state || it.state === st.state));
  }
  function setState(name, fly = false) {
    st.state = name;
    sBars?.setSelected(name);
    apply();
    drawDetail();
    const i = name ? stLevel.byKey.get(name)?.ref : null;
    if (i != null && fly) {
      const b = app.highlightBounds({ states: new Set([i]) });
      if (b) frameBox(app, b, { pad: 30, maxScale: 2.6 });
    }
  }
  function apply() {
    const vis = visible();
    instTable.setRows(vis);
    bubbles.set(vis.map((it) => ({ key: it.key, x: it.x, y: it.y, value: TIER_RANK[it.tier] === 0 ? 3 : TIER_RANK[it.tier] === 1 ? 2 : 1, color: compById.get(it.component)?.color || "#999", it })), { vMax: 3 });
    const i = st.state ? stLevel.byKey.get(st.state)?.ref : null;
    link.base(i != null ? { states: new Set([i]), dimOthers: true } : null);
    stateChip.innerHTML = st.state
      ? `<span class="adv-fchip">省份：<b>${esc(st.state)}</b> · ${int(vis.length)} 处机场<button type="button" data-clear-state aria-label="清除省份筛选">✕</button></span>`
      : "";
  }
  apply();

  return {
    onMapHover(h) {
      const owner = h.cell >= 0 ? app.w.raw.owner[h.cell] : -1;
      const name = owner >= 0 ? stLevel.rows[owner]?.name : null;
      sBars?.setHot(name || null);
      const it = h.item?.kind === "fort" ? instByKey.get(h.item.data?.id) : insts.find((x) => x.cell === h.cell);
      if (it) instTable.setHot(it.key);
      const m = h.cell >= 0 ? metros.rowAtCell(h.cell) : null;
      gTable.setHot(m && mil.cities?.[m.key] ? m.key : null, false);
    },
    onMapClick(ev) {
      const fort = ev.item?.kind === "fort" ? instByKey.get(ev.item.data?.id) : null;
      if (fort) { instTable.setHot(fort.key); flyTo(fort); return true; }
      if (ev.city || ev.state == null) return false;
      const name = stLevel.rows[ev.state]?.name;
      if (!name) return false;
      setState(st.state === name ? null : name);
      return true;
    },
    onEscape() {
      if (st.state) { setState(null); return true; }
      return false;
    },
  };
}

/** A compact single-metric bar list with rank numbers (kept local so the page needs no stacked bars). */
function barListLike(host, rows, max, onClick) {
  const root = document.createElement("div");
  root.className = "adv-bars";
  root.setAttribute("role", "list");
  root.setAttribute("aria-label", "各省份军用机场数量");
  root.innerHTML = rows.map((r, i) => `<button type="button" role="listitem" class="adv-bar" data-key="${esc(r.key)}">
      <span class="rk">${i + 1}</span><span class="lb">${esc(r.name)} <span class="sub">大型 ${r.major} · 基地 ${r.base} · 场站 ${r.site}</span></span>
      <span class="vl">${r.total} 处</span><span class="tr"><i style="width:${((r.total / max) * 100).toFixed(1)}%;background:#6f91ad"></i></span></button>`).join("");
  host.appendChild(root);
  const setHot = (key) => {
    root.querySelectorAll(".hot").forEach((n) => n.classList.remove("hot"));
    if (key != null) root.querySelectorAll(`[data-key="${CSS.escape(String(key))}"]`).forEach((n) => n.classList.add("hot"));
  };
  root.addEventListener("click", (e) => {
    const b = e.target.closest("[data-key]");
    if (!b) return;
    const r = rows.find((x) => String(x.key) === b.dataset.key);
    if (r) onClick(r);
  });
  root.addEventListener("pointerover", (e) => {
    const b = e.target.closest("[data-key]");
    setHot(b ? b.dataset.key : null);
  });
  root.addEventListener("pointerleave", () => setHot(null));
  return {
    setSelected(key) { root.querySelectorAll(".sel").forEach((n) => n.classList.remove("sel")); if (key != null) root.querySelectorAll(`[data-key="${CSS.escape(String(key))}"]`).forEach((n) => n.classList.add("sel")); },
    setHot,
  };
}
