// Energy & Resources advisor: the mapped power stations, mines and industrial sites of China.
import { esc, fin } from "../core/util.js";
import { fmtValue, mw, int, count3 } from "../core/fmt.js";
import { barList, shareBar, stackedBars, sizeLegend } from "../core/charts.js";
import { createTable } from "../core/table.js";
import { section, tiles, chips, sourcesHtml } from "../core/view.js";
import { frameBox, focusPoint } from "../core/frame.js";
import { glyph } from "../../../ui/icon.js";

const GROUPS = [
  { id: "hydro", label: "水电", types: ["hydro"] },
  { id: "thermal", label: "火电", types: ["coal_plant", "gas_plant"] },
  { id: "renew", label: "风电与光伏", types: ["wind", "solar"] },
  { id: "mines", label: "矿山与油气田", types: ["coal_mine", "gas_field", "iron_mine", "lithium_mine", "phosphate_mine", "salt_mine", "gold_mine"] },
];

const STATUS_LABEL = {
  operating: "在运",
  construction: "在建",
  planned: "规划",
  target: "规划目标",
  unknown: "口径未注明",
};

export function mount(ctx) {
  const { app, data, el, link } = ctx;
  const res = app.data.resources;
  if (!res) {
    el.innerHTML = `<p class="adv-empty pad">resources.json 尚未构建，这里没有可显示的内容。</p>`;
    return {};
  }
  const types = res.types;
  const typeById = new Map(types.map((t) => [t.id, t]));
  const items = res.items.map((it, i) => ({ ...it, idx: i, key: String(i) }));
  const nat = res.summary?.national || {};
  const isMW = (t) => typeById.get(t)?.unit === "MW";
  const mwTypes = types.filter((t) => t.unit === "MW");
  const states = app.data.states || [];
  const stateIdx = new Map(states.map((s, i) => [s.abbr, i]));
  // Only the resource families this advisor covers: ports, airports, schools and scenic areas belong elsewhere.
  const covered = new Set(GROUPS.flatMap((g) => g.types));
  const groups = GROUPS.map((g) => ({ ...g, types: g.types.filter((t) => typeById.has(t)) })).filter((g) => g.types.length);
  const shown = items.filter((it) => covered.has(it.type));

  const st = { on: new Set(types.map((t) => t.id)), min: 0, state: null };
  ctx.setShowResources(true);

  // --- headline -------------------------------------------------------------------------------------------------
  const powerItems = items.filter((it) => isMW(it.type) && fin(it.value));
  const operating = powerItems.filter((it) => it.status === "operating");
  const unspecified = powerItems.filter((it) => it.status === "unknown");
  const pending = powerItems.filter((it) => it.status === "construction" || it.status === "planned");
  const mappedMW = powerItems.reduce((a, it) => a + it.value, 0);
  const opMW = operating.reduce((a, it) => a + it.value, 0);
  const unspecifiedMW = unspecified.reduce((a, it) => a + it.value, 0);
  const pendingMW = pending.reduce((a, it) => a + it.value, 0);
  const mappedHydro = powerItems.filter((it) => it.type === "hydro").reduce((a, it) => a + it.value, 0);
  const mineTypes = groups.find((g) => g.id === "mines")?.types || [];
  const provRows = res.summary?.unplaced || [];
  const provMine = provRows.filter((r) => mineTypes.includes(r.type)).length;
  const top = el.appendChild(document.createElement("div"));
  top.innerHTML = tiles([
    { label: "已标注电站", value: mw(mappedMW), sub: `${int(powerItems.length)} 座 · 含不同状态` },
    { label: "明确在运", value: opMW ? mw(opMW) : "–", sub: `${int(operating.length)} 座 · 来源确认投产或并网` },
    { label: "状态未注明", value: unspecifiedMW ? mw(unspecifiedMW) : "–", sub: unspecified.length ? `${int(unspecified.length)} 座 · 来源未说明投运状态` : "无" },
    { label: "在建与规划", value: pendingMW ? mw(pendingMW) : "–", sub: pending.length ? `${int(pending.length)} 座 · 不计入明确在运` : "没有点位被来源标为在建或规划" },
    {
      label: "矿山与油气田",
      value: int(mineTypes.reduce((a, t) => a + (nat[t]?.count || 0), 0)),
      sub: provMine ? `已落点设施 · 另有 ${int(provMine)} 项省级合计` : "超过规模门槛的",
    },
    { label: "水电占比", value: mappedMW ? `${Math.round((mappedHydro / mappedMW) * 100)}%` : "–", sub: "占已标注电站装机" },
  ]) + `<p class="adv-callout">${esc(res.summary?.note || "仅为已标注设施的合计。")}</p>`;

  // --- provincial mix -------------------------------------------------------------------------------------------
  const mixBody = section(el, { title: "全国已标注电力结构", kicker: "超过门槛、有坐标的电站", note: "按类型汇总地图上已标注的电站装机容量，含明确在运、在建/规划与状态未注明的点位；各状态在下方分别列出。小型电站未标注，因此这<b>不是</b>全国总装机。" });
  const byType = (list) => list.reduce((acc, it) => { acc[it.type] = (acc[it.type] || 0) + it.value; return acc; }, {});
  const mappedByType = byType(powerItems);
  const unspecifiedByType = byType(unspecified);
  const pendingByType = byType(pending);
  const mixParts = mwTypes.map((t) => ({ key: t.id, label: t.name, value: mappedByType[t.id] || 0, color: t.color, text: mw(mappedByType[t.id]), icon: glyph(t, 14) })).filter((p) => p.value > 0).sort((a, b) => b.value - a.value);
  const mixHover = (p) => {
    if (!p) { link.hover(null); bubbles.setSelected(null); return; }
    const set = new Set(visible().filter((it) => it.type === p.key).map((it) => it.idx));
    link.hover({ resources: set, dimOthers: true });
    bubbles.setSelected(new Set(visible().filter((it) => it.type === p.key).map((it) => it.key)));
  };
  const solo = (typeId) => {
    const only = st.on.size === 1 && st.on.has(typeId);
    st.on = only ? new Set(types.map((t) => t.id)) : new Set([typeId]);
    typeChips.set(st.on);
    apply();
  };
  shareBar(mixBody, { parts: mixParts, legend: false, onHover: mixHover, onClick: (p) => solo(p.key) });
  const mixBars = barList(mixBody, {
    rows: mixParts.map((p) => ({
      ...p,
      sub: `${int(powerItems.filter((it) => it.type === p.key).length)} 座已标注 · ${int(operating.filter((it) => it.type === p.key).length)} 座明确在运${unspecifiedByType[p.key] ? ` · ${int(unspecified.filter((it) => it.type === p.key).length)} 座状态未注明` : ""}${pendingByType[p.key] ? ` · ${mw(pendingByType[p.key])} 在建或规划` : ""}`,
    })),
    onHover: mixHover, onClick: (p) => solo(p.key), ariaLabel: "按类型划分的已标注装机容量",
  });

  // --- filters --------------------------------------------------------------------------------------------------
  const fBody = section(el, { title: "筛选地图", note: "切换类型（按住 Alt 点击可只看一种）。地图会压暗地形，并把每座电站画成按装机容量定大小的圆圈。" });
  const typeChips = chips(fBody, {
    label: "资源类型",
    items: groups.flatMap((g) => g.types.map((t) => {
      const ty = typeById.get(t);
      return { key: t, label: ty.name, color: ty.color, icon: glyph(ty, 13), count: items.filter((it) => it.type === t).length };
    })),
    onChange: (on) => { st.on = on; apply(); },
  });
  const quick = document.createElement("div");
  quick.className = "adv-row";
  quick.innerHTML = groups.map((g) => `<button type="button" class="adv-mini" data-g="${g.id}">${esc(g.label)}</button>`).join("") +
    `<button type="button" class="adv-mini" data-g="all">全部</button><button type="button" class="adv-mini" data-g="none">无</button>`;
  fBody.appendChild(quick);
  quick.addEventListener("click", (e) => {
    const g = e.target.closest("[data-g]")?.dataset.g;
    if (!g) return;
    st.on = g === "all" ? new Set(types.map((t) => t.id)) : g === "none" ? new Set() : new Set(groups.find((x) => x.id === g).types);
    typeChips.set(st.on);
    apply();
  });
  const slider = document.createElement("div");
  slider.className = "adv-slider";
  slider.innerHTML = `<label><span>最小规模</span><input type="range" min="0" max="16000" step="500" value="0" aria-label="电站最小装机容量（MW）"><b>不限规模</b></label>
    <p class="adv-note adv-min-note" hidden>设定最小规模后，矿山与油气田会被隐藏：它们不以 MW 计量。</p>`;
  fBody.appendChild(slider);
  const range = slider.querySelector("input");
  range.addEventListener("input", () => {
    st.min = +range.value;
    slider.querySelector("b").textContent = st.min ? `≥ ${int(st.min)} MW` : "不限规模";
    slider.querySelector(".adv-min-note").hidden = !st.min;
    apply();
  });
  const stateChip = document.createElement("div");
  stateChip.className = "adv-row adv-filterbar";
  fBody.appendChild(stateChip);
  stateChip.addEventListener("click", (e) => { if (e.target.closest("[data-clear-state]")) setState(null); });
  const legendBox = document.createElement("div");
  fBody.appendChild(legendBox);

  // --- sites ----------------------------------------------------------------------------------------------------
  const tBody = section(el, { title: "设施", note: "所有通过筛选的已标注设施。悬停可在地图上找到它；点击即可飞过去。" });
  const sizeSort = (r) => (isMW(r.type) && fin(r.value) ? r.value : null);
  const table = createTable(tBody, {
    caption: "已标注的资源设施",
    search: "搜索设施、省份、类型",
    searchText: (r) => `${r.name} ${r.state || ""} ${r.detail || ""} ${typeById.get(r.type)?.name || ""}`,
    rank: true,
    columns: [
      { key: "name", label: "设施", align: "l", width: "minmax(0,1.7fr)", value: (r) => r.name, html: (r) => `<span class="ic">${glyph(typeById.get(r.type), 13)}</span>${esc(r.name)}` },
      { key: "type", label: "类型", align: "l", width: "minmax(0,1fr)", value: (r) => typeById.get(r.type)?.name, text: (r) => typeById.get(r.type)?.name || r.type },
      { key: "status", label: "状态", align: "l", width: "64px", value: (r) => r.status, text: (r) => STATUS_LABEL[r.status] || "–" },
      { key: "state", label: "省份", align: "l", width: "46px", value: (r) => r.state, text: (r) => r.state || "–" },
      { key: "value", label: "规模", width: "minmax(0,.95fr)", value: sizeSort, text: (r) => sizeText(r), title: "按装机容量排序（MW；其他单位排在最后）" },
    ],
    rows: [],
    sort: { key: "value", dir: "desc" },
    maxHeight: 300,
    onHover: (r) => {
      link.hover(r ? { resources: new Set([r.idx]), dimOthers: true, label: r.name } : null);
      bubbles.setHot(r ? r.key : null);
    },
    onClick: (r) => flyTo(r),
  });
  function sizeText(r) {
    const t = typeById.get(r.type);
    if (!fin(r.value)) return "–";
    if (t?.unit === "MW") return mw(r.value);
    return formatAmount(r.value, t?.unit);
  }
  // Keep the magnitude in one place: 1,437,599 万吨 reads as 143.8 亿吨, never "144万 万吨".
  function formatAmount(v, unit) {
    const u = String(unit || "").trim();
    if (u.startsWith("万吨") && Math.abs(v) >= 1e4) {
      const x = v / 1e4;
      return `${x.toFixed(x >= 100 ? 0 : 1)} 亿吨${u.slice(2)}`;
    }
    if (u.startsWith("万") && Math.abs(v) >= 1e4) {
      return `${(v / 1e4).toFixed(1)} 亿${u.slice(1)}`;
    }
    if (u.startsWith("MW") && Math.abs(v) >= 1e3) {
      const x = v / 1e3;
      return `${x.toFixed(x >= 100 ? 0 : 1)} GW${u.slice(2)}`;
    }
    return `${count3(v)} ${u}`.trim();
  }
  function flyTo(r) {
    focusPoint(app, r.x, r.y, Math.min(app.cam.maxScale, Math.max(app.cam.scale, (app.cam.fitScale || 1) * 3.2)));
  }

  // --- provincial-only rows -------------------------------------------------------------------------------------
  if (provRows.length) {
    const pBody = section(el, {
      title: "省级口径（不落点）",
      kicker: "来源只公布到省，或未给出站址",
      note: "这些条目是有出处的真实数字，但来源没有给出可定位的站址，或本身就是全国合计（保有资源量、全国产量、规划目标）。它们<b>不</b>画在地图上，也不摊到任何省份或县级单位；在这里单列，避免把省级数字伪装成一个点。",
    });
    const provType = (t) => typeById.get(t)?.name || t;
    createTable(pBody, {
      caption: "只公布省级口径的资源条目",
      search: "搜索条目或类型",
      searchText: (r) => `${r.name} ${provType(r.type)} ${r.note || ""}`,
      rank: true,
      columns: [
        { key: "name", label: "条目", align: "l", width: "minmax(0,1.8fr)", value: (r) => r.name, html: (r) => `<span class="ic">${glyph(typeById.get(r.type), 13)}</span>${esc(r.name)}` },
        { key: "type", label: "类型", align: "l", width: "minmax(0,1fr)", value: (r) => provType(r.type), text: (r) => provType(r.type) },
        { key: "value", label: "数值", align: "r", width: "minmax(0,1.1fr)", value: (r) => (fin(r.value) ? r.value : null), text: (r) => (fin(r.value) ? formatAmount(r.value, r.unit) : "–") },
        { key: "year", label: "年份", align: "r", width: "54px", value: (r) => r.year, text: (r) => (r.year ? String(r.year) : "–") },
      ],
      rows: provRows,
      sort: { key: "value", dir: "desc" },
      maxHeight: 280,
    });
  }

  // --- per prefecture -------------------------------------------------------------------------------------------
  const sBody = section(el, {
    title: "各省份已标注装机",
    note: "各省份已标注电站的装机容量，按类型分；含明确在运、在建/规划与状态未注明点位。点击某个省份即可把所有内容筛选到该省份；再点一次取消。",
  });
  const stateRows = states
    .map((s, i) => ({ key: s.abbr, label: s.name, idx: i, parts: s.energy?.by_type || {}, total: s.energy?.total || 0, text: mw(s.energy?.total) }))
    .filter((r) => r.total > 0)
    .sort((a, b) => b.total - a.total);
  const stacks = stackedBars(sBody, {
    rows: stateRows, keys: mwTypes.filter((t) => nat[t.id]?.value > 0).map((t) => ({ key: t.id, label: t.name, color: t.color })), fmt: (v) => mw(v),
    ariaLabel: "各省份已标注的电力装机容量",
    onHover: (x) => {
      if (!x) return link.hover(null);
      const sIdx = x.row.idx;
      const set = x.part ? new Set(items.filter((it) => it.state === x.row.key && it.type === x.part).map((it) => it.idx)) : undefined;
      link.hover({ states: new Set([sIdx]), resources: set, dimOthers: true, label: x.part ? `${x.row.label}: ${typeById.get(x.part)?.name || x.part}` : x.row.label });
    },
    onClick: (x) => setState(st.state === x.row.key ? null : x.row.key, true),
  });
  const noPower = states.filter((s) => !(s.energy?.total > 0)).map((s) => s.abbr);
  if (noPower.length) sBody.insertAdjacentHTML("beforeend", `<p class="adv-note">没有可落点、且达到标注门槛的电站记录：${esc(noPower.join("、"))}。这不表示这些省份没有发电装机。</p>`);

  // --- explainer ------------------------------------------------------------------------------------------------
  const eBody = section(el, { title: "图例说明", note: "每种资源类型、设施被标注所需的规模门槛，以及数据来源。" });
  eBody.innerHTML = groups.map((g) => `<h4 class="adv-h4">${esc(g.label)}</h4>${g.types.map((t) => {
    const ty = typeById.get(t);
    const s = nat[t] || {};
    const src = data.source(ty.source);
    const mappedItems = items.filter((it) => it.type === t && fin(it.value));
    const mappedTotal = mappedItems.reduce((a, it) => a + it.value, 0);
    const opItems = mappedItems.filter((it) => it.status === "operating");
    const unknownItems = mappedItems.filter((it) => it.status === "unknown");
    const pendItems = items.filter((it) => it.type === t && (it.status === "construction" || it.status === "planned"));
    const total = mappedItems.length ? (ty.unit === "MW" ? mw(mappedTotal) : formatAmount(mappedTotal, ty.unit)) : "";
    const pendNote = pendItems.length
      ? ` · 其中 ${int(pendItems.length)} 处在建或规划（${ty.unit === "MW" ? mw(pendItems.reduce((a, it) => a + (it.value || 0), 0)) : ""}）`
      : "";
    const statusNote = ty.unit === "MW"
      ? ` · ${int(opItems.length)} 处明确在运${unknownItems.length ? ` · ${int(unknownItems.length)} 处状态未注明` : ""}`
      : "";
    return `<div class="adv-explain" style="--cc:${esc(ty.color)}"><span class="ic">${glyph(ty, 22)}</span><div>
      <b>${esc(ty.name)}</b> <span class="sub">${int(mappedItems.length)} 处已标注${total ? ` · ${esc(total)}` : ""}${esc(statusNote)} · 以 ${esc(ty.unit)} 计量${esc(pendNote)}</span>
      <p>${esc(ty.description)}</p><span class="src">数据来源：${esc(src ? `${src.title}（${src.vintage || src.publisher}）` : ty.source)}</span></div></div>`;
  }).join("")}`).join("");

  el.insertAdjacentHTML("beforeend", sourcesHtml(data, ["power_plants_cn", "power_plants_cn"], [
    "每类只标注超过相应门槛的设施，因此合计<b>不是</b>省份或全国的装机容量。",
    "这里的容量是铭牌装机（MW），而不是实际发电量：同为 1,000 MW，光伏电站一年的发电量远低于水电站。",
    "WRI 点位若未提供投产年份或状态，界面明确标为「状态未注明」；它既不被推定为在运，也不被推定为在建或规划。",
    "矿山与油气田按年产量计量，单位各不相同，不能与 MW 相加。",
    "设施计入其坐标所在六边形的省份；跨省界的电站（如溪洛渡、乌东德）只把中国一侧计入。",
    "只公布省级合计、或来源未给出站址的条目单列在「省级口径」表中，不落到地图上。",
  ]));

  // --- map ------------------------------------------------------------------------------------------------------
  const bubbles = ctx.bubbles("sites", {
    rMax: 24,
    tip: (b) => {
      const it = b.it, t = typeById.get(it.type);
      const st = STATUS_LABEL[it.status];
      return `<b>${esc(it.name)}</b><br>${esc(t.name)}${st ? ` · ${esc(st)}` : ""} · <b>${esc(mw(it.value))}</b>${it.state ? ` · ${esc(it.state)}` : ""}${it.detail ? `<br><span class="sub">${esc(it.detail)}</span>` : ""}`;
    },
    onHover: (b) => table.setHot(b ? b.key : null),
    onClick: (b) => { table.setHot(b.key); flyTo(b.it); },
  });

  function visible() {
    return items.filter((it) => covered.has(it.type) && st.on.has(it.type) && (!st.min || (isMW(it.type) && fin(it.value) && it.value >= st.min)) && (!st.state || it.state === st.state));
  }

  function setState(abbr, fly = false) {
    st.state = abbr;
    stacks.setSelected(abbr);
    apply();
    if (abbr && fly) {
      const b = app.highlightBounds({ states: new Set([stateIdx.get(abbr)]) });
      if (b) frameBox(app, b, { pad: 30, maxScale: 2.6 });
    }
  }

  function apply() {
    const typesOn = st.min ? new Set([...st.on].filter(isMW)) : st.on;
    const all = typesOn.size === types.length && !st.min;
    ctx.setResourceFilter(all ? null : { types: new Set(typesOn), minValue: st.min || undefined });
    const vis = visible();
    table.setRows(vis);
    const mwVis = vis.filter((it) => isMW(it.type) && fin(it.value));
    const vMax = Math.max(1, ...shown.filter((it) => isMW(it.type) && fin(it.value)).map((it) => it.value));
    // Hollow style marks points whose source does not explicitly confirm operation.
    bubbles.set(mwVis.map((it) => ({
      key: it.key, x: it.x, y: it.y, value: it.value, color: typeById.get(it.type).color, it,
      dashed: it.status !== "operating",
    })), { vMax });
    const sIdx = st.state ? stateIdx.get(st.state) : null;
    link.base({ dimOthers: true, states: sIdx != null ? new Set([sIdx]) : undefined });
    stateChip.innerHTML = st.state
      ? `<span class="adv-fchip">省份：<b>${esc(states[sIdx]?.name || st.state)}</b> · ${int(vis.length)} 处设施<button type="button" data-clear-state aria-label="清除省份筛选">✕</button></span>`
      : "";
    const r = (v) => 24 * Math.sqrt(v / vMax);
    legendBox.innerHTML = sizeLegend([1000, 4000, 16000].filter((v) => v <= vMax * 1.2), r, (v) => `${int(v)} MW`, "圆圈面积 = 装机容量");
    mixBars.setSelected(st.on.size === 1 ? [...st.on][0] : null);
  }
  apply();

  return {
    onMapHover(h) {
      if (h.resource) {
        const it = items[res.items.indexOf(h.resource)];
        if (it) table.setHot(it.key);
      }
    },
    onEscape() {
      if (st.state) { setState(null); return true; }
      return false;
    },
    destroy() {},
  };
}
