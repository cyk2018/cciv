// Commerce advisor ("Master of Trade"): constructed inter-prefecture freight routes (trade.json), the busiest ports
// and airports and the road and rail network (infrastructure.json).
import { esc, fin, el as mk, withAlpha } from "../core/util.js";
import { int, pct, money, count3, signedPct } from "../core/fmt.js";
import { barList, shareBar, stackedBars, swatchLegend, sizeLegend } from "../core/charts.js";
import { createTable } from "../core/table.js";
import { section, tiles, segmented, sourcesHtml } from "../core/view.js";
import { frameBox, focusPoint } from "../core/frame.js";

// Route colours by transport mode (ochre road, iron rail, blue water, lilac air, sea-green mixed,
// dark copper pipeline drawn dashed).
const MODE_COLOR = { truck: "#d9a457", rail: "#a3acb8", water: "#4f9ad6", air: "#c9a0e0", multiple: "#8fcbb8", pipeline: "#b0703e", other: "#9a9aa8" };
const PORT_COLOR = "#4f9ad6", AIR_COLOR = "#e6cf86";
const MUSD = 1e6; // trade.json values are 百万元人民币

export async function mount(ctx) {
  const { app, el, link, data } = ctx;
  const [trade, infra] = await Promise.all([app.loadData("trade"), app.loadData("infrastructure")]);
  if (!trade && !infra) {
    el.innerHTML = `<p class="adv-empty pad">trade.json 与 infrastructure.json 尚未构建，贸易总督暂无内容可报告。</p>`;
    return {};
  }
  const grid = app.w.grid;
  const metros = data.levels.metros;
  const api = { hotRoute: null };
  let zoneOfCity = null;

  // --- headline -------------------------------------------------------------------------------------------------
  const nm = trade?.national_musd || {};
  const topPort = infra?.ports?.[0], topAir = infra?.airports?.[0];
  const portYear = fin(topPort?.year) ? `${topPort.year} 年` : "–";
  const tt = trade?.trade_total_musd;
  const tradeYear = trade?.trade_year;
  const tradeTiles = fin(tt)
    ? [{ label: `进出口总额（${tradeYear}）`, value: money(tt * MUSD), sub: `国家统计局分省年度数据 · ${int(trade?.trade_published_provinces || 0)} 个省份公布` }]
    : [];
  el.insertAdjacentHTML("beforeend", tiles([
    { label: "省份间货运（构造）", value: fin(nm.domestic) ? money(nm.domestic * MUSD) : "–", sub: "按货值 · 引力模型示意" },
    ...tradeTiles,
    { label: "最繁忙港口", value: topPort ? `${count3(topPort.tons)} 吨` : "–", sub: topPort ? `${topPort.name} · ${portYear}` : "" },
    { label: "最繁忙机场", value: topAir ? count3(topAir.enplanements) : "–", sub: topAir ? `${topAir.id} · ${topAir.year} 年旅客吞吐量` : "" },
  ]) + (trade ? `<p class="adv-callout">中国没有公开的起讫点货运调查。这里的流量以各省份 GDP、第二产业、进出口、社零和公路里程构造「经济规模 × 距离衰减」引力模型，再按各省货运量合计的 8% 校准为吨位、按 8 000 元/吨的假设换成货值，只表达相对强弱，不是统计数字。进出口总额则是 ${tradeYear} 年国家统计局分省年度数据的公布值${(trade?.trade_unpublished_provinces || []).length ? `，${esc((trade?.trade_unpublished_provinces || []).join("、"))}未公布` : ""}。</p>` : ""));

  // --- trade routes ---------------------------------------------------------------------------------------------
  let routes = [], zoneById = new Map(), routeCells = new Map(), overlayOff = null;
  const st = { mode: null, zone: null, route: null };
  let routeBars = null, zTable = null;
  const rDetail = mk("div", "adv-detail");
  if (trade) {
    zoneById = new Map((trade.zones || []).map((z) => [z.id, z]));
    const modeName = new Map((trade.modes || []).map((m) => [m.id, m.name]));
    const comm = trade.commodities || {};
    const zName = (id) => zoneById.get(id)?.short || zoneById.get(id)?.name || id;
    routes = (trade.routes || []).map((r) => {
      const pts = (r.path || []).filter((c) => c >= 0 && c < grid.size).map((c) => [grid.cx(c), grid.cy(c)]);
      return { ...r, key: `${r.a}-${r.b}`, label: `${zName(r.a)} ⇄ ${zName(r.b)}`, pts, path2d: smoothPath(pts) };
    });
    routes.forEach((r) => { for (const c of r.path || []) { if (!routeCells.has(c)) routeCells.set(c, []); routeCells.get(c).push(r); } });
    for (const list of routeCells.values()) list.sort((a, b) => b.value_musd - a.value_musd);
    const vMax = Math.max(1, ...routes.map((r) => r.value_musd));

    const rBody = section(el, { title: "货运通道", kicker: esc(trade.vintage || ""), note: `${esc(trade.rule || "")}` });
    // Mode mix of the routes, value-weighted.
    const modeTot = {};
    for (const r of routes) for (const [m, s] of Object.entries(r.modes || {})) modeTot[m] = (modeTot[m] || 0) + (s || 0) * r.value_musd;
    const modeParts = (trade.modes || []).map((m) => ({ key: m.id, label: m.name, value: modeTot[m.id] || 0, color: MODE_COLOR[m.id] || "#999", text: money((modeTot[m.id] || 0) * MUSD) })).filter((p) => p.value > 0);
    rBody.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">${routes.length} 条通道的货运方式（按货值）</h4>`);
    const modeBar = shareBar(rBody, {
      parts: modeParts,
      onHover: (p) => { api.modeHot = p ? p.key : null; redraw(); },
      onClick: (p) => setMode(st.mode === p.key ? null : p.key),
    });
    const fRow = mk("div", "adv-row adv-filterbar");
    rBody.appendChild(fRow);
    fRow.addEventListener("click", (e) => {
      if (e.target.closest("[data-clear-mode]")) setMode(null);
      if (e.target.closest("[data-clear-zone]")) setZone(null);
    });
    const rHost = mk("div");
    rBody.appendChild(rHost);
    rBody.appendChild(rDetail);
    rBody.insertAdjacentHTML("beforeend", `<p class="adv-note">${esc(trade.path_note || "")} 线宽表示货值；颜色表示主要运输方式（管道为虚线）。</p>${swatchLegend((trade.modes || []).filter((m) => modeTot[m.id] > 0).map((m) => ({ label: m.name, color: MODE_COLOR[m.id] })))}`);

    const routeHighlight = (r) => {
      const za = zoneById.get(r.a), zb = zoneById.get(r.b);
      const cells = new Set();
      const cities = new Set();
      for (const z of [za, zb]) {
        if (z?.anchor?.city) cities.add(z.anchor.city);
        for (const id of z?.cities || []) for (const c of metros.byKey.get(id)?.ref.footprint || []) cells.add(c);
      }
      return { cells, cities, label: r.label };
    };
    const visibleRoutes = () => routes.filter((r) => (!st.mode || r.top_mode === st.mode) && (!st.zone || r.a === st.zone || r.b === st.zone));
    const drawRoutes = () => {
      const vis = visibleRoutes();
      rHost.innerHTML = "";
      routeBars = barList(rHost, {
        rank: !st.mode && !st.zone, ariaLabel: "最大的货运通道", max: vMax,
        rows: vis.map((r) => ({
          key: r.key, label: r.label, value: r.value_musd, text: money(r.value_musd * MUSD), color: MODE_COLOR[r.top_mode],
          sub: `${modeName.get(r.top_mode) || r.top_mode} · ${comm[r.top_commodity] || "–"}`, full: `#${r.rank} ${zoneById.get(r.a)?.name || r.a} ⇄ ${zoneById.get(r.b)?.name || r.b}`,
        })),
        selected: st.route?.key,
        onHover: (row) => {
          const r = row ? routes.find((x) => x.key === row.key) : null;
          setHotRoute(r);
          link.hover(r ? routeHighlight(r) : null);
        },
        onClick: (row) => selectRoute(routes.find((x) => x.key === row.key)),
      });
      fRow.innerHTML = (st.mode ? `<span class="adv-fchip">方式：<b>${esc(modeName.get(st.mode) || st.mode)}</b><button type="button" data-clear-mode aria-label="清除运输方式筛选">✕</button></span>` : "")
        + (st.zone ? `<span class="adv-fchip">区域：<b>${esc(zName(st.zone))}</b> · ${vis.length} 条通道<button type="button" data-clear-zone aria-label="清除区域筛选">✕</button></span>` : "");
      if (!vis.length) rHost.innerHTML = `<p class="adv-empty">${routes.length} 条最大通道中${st.zone ? "没有一条连接此区域" : "没有符合条件者"}${st.mode ? "，也没有一条以这种方式为主" : ""}。</p>`;
      modeBar.setSelected(st.mode);
      redraw();
    };
    function setMode(m) { st.mode = m; drawRoutes(); }
    function setZone(id) {
      st.zone = id;
      drawRoutes();
      zTable?.setSelected(id ? new Set([id]) : null);
      const z = id ? zoneById.get(id) : null;
      if (z) {
        const h = zoneHighlight(z);
        link.base({ ...h, dimOthers: true }, { frame: true });
      } else link.base(null);
      drawZoneDetail();
    }
    function selectRoute(r) {
      st.route = st.route === r ? null : r;
      routeBars?.setSelected(st.route?.key ?? null);
      drawRouteDetail();
      redraw();
      if (st.route) frameRoute(st.route);
    }
    function frameRoute(r) {
      if (!r.pts.length) return;
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (const [x, y] of r.pts) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
      const R = grid.R * 3;
      frameBox(app, { x0: x0 - R, y0: y0 - R, x1: x1 + R, y1: y1 + R }, { pad: 40, maxScale: 2.6 });
    }
    function drawRouteDetail() {
      const r = st.route;
      if (!r) { rDetail.innerHTML = ""; return; }
      const parts = Object.entries(r.modes || {}).filter(([, s]) => s > 0).sort((a, b) => b[1] - a[1]);
      rDetail.innerHTML = `<div class="adv-card-detail">
        <h4 class="adv-h4">#${r.rank} ${esc(zoneById.get(r.a)?.name || r.a)} ⇄ ${esc(zoneById.get(r.b)?.name || r.b)}</h4>
        ${tiles([
          { label: "货值", value: money(r.value_musd * MUSD), sub: "双向合计" },
          { label: "重量", value: `${count3(r.tons_k * 1000)} 吨`, sub: "构造值" },
          { label: "距离", value: `${int(r.dist_km)} km`, sub: `${count3(r.tmiles_m)} 百万吨公里` },
        ])}
        <p class="adv-note"><b>按方式：</b>${parts.map(([m, s]) => `${esc(modeName.get(m) || m)} ${pct(s)}`).join(" · ")}。<b>最大宗商品：</b>${esc(comm[r.top_commodity] || "–")}（在各区域对的前五大宗之内）。</p>
        <button type="button" class="adv-mini" data-unpin>关闭</button></div>`;
      rDetail.querySelector("[data-unpin]").addEventListener("click", () => selectRoute(st.route));
    }

    // Zones table.
    const zBody = section(el, {
      title: "货运区域",
      note: "每个省份是一个货运区域。表中给出与其他省份之间的往来（构造值），以及国家统计局公布的进出口总额（真实数据）。省内货运没有公开的省级口径，因此不列出该列。悬停可为该区域的城市描边；点击可查看它的通道与伙伴。",
    });
    const zoneHighlight = (z) => {
      const cells = new Set();
      for (const id of z.cities || []) for (const c of metros.byKey.get(id)?.ref.footprint || []) cells.add(c);
      if (!cells.size && z.anchor?.cell != null) cells.add(z.anchor.cell);
      return { cells, cities: z.anchor?.city ? new Set([z.anchor.city]) : undefined, label: z.name };
    };
    const zones = (trade.zones || []).map((z) => ({ ...z, key: z.id }));
    // 进出口总额按亿元公布，本文件的金额口径是百万元：1 亿元 = 100 百万元。
    const tradeMusd = (z) => (fin(z.import_export_yi) ? z.import_export_yi * 100 : null);
    // 全国没有公开的省级「起讫都在省内」货运量；若这一列整列为空，就不显示它。
    const hasWithin = zones.some((z) => fin(z.totals_musd?.within));
    zTable = createTable(zBody, {
      caption: "省份货运区域", rank: true, maxHeight: 260, search: "搜索区域",
      searchText: (z) => `${z.name} ${(z.states || []).join(" ")}`,
      columns: [
        { key: "name", label: "区域", align: "l", width: "minmax(0,1.9fr)", value: (z) => z.short || z.name, html: (z) => `${esc(z.short || z.name)} <span class="sub">${esc((z.states || []).join("–"))}</span>`, tip: (z) => z.name },
        ...(hasWithin ? [{ key: "within", label: "区域内", value: (z) => z.totals_musd?.within, text: (z) => (fin(z.totals_musd?.within) ? money(z.totals_musd.within * MUSD) : "–"), title: "起讫都在区域内的货运" }] : []),
        { key: "other", label: "区域间", short: "与其他区域往来", value: (z) => z.totals_musd?.other_zones, text: (z) => money((z.totals_musd?.other_zones ?? NaN) * MUSD), bar: { max: Math.max(...zones.map((z) => z.totals_musd?.other_zones || 0), 1), color: "rgba(47,164,184,.3)" } },
        { key: "trade", label: `进出口总额（${esc(String(tradeYear ?? ""))}）`, short: "进出口", value: tradeMusd, text: (z) => (tradeMusd(z) == null ? "–" : money(tradeMusd(z) * MUSD)), bar: { max: Math.max(...zones.map((z) => tradeMusd(z) || 0), 1), color: "rgba(201,164,92,.28)" }, title: "国家统计局分省年度数据公布的进出口总额（亿元）；未公布的省份显示 –" },
      ],
      rows: zones, sort: { key: "other", dir: "desc" },
      onHover: (z) => link.hover(z ? zoneHighlight(z) : null),
      onClick: (z) => setZone(st.zone === z.id ? null : z.id),
    });
    const zDetail = mk("div", "adv-detail");
    zBody.appendChild(zDetail);
    function drawZoneDetail() {
      const z = st.zone ? zoneById.get(st.zone) : null;
      if (!z) { zDetail.innerHTML = ""; return; }
      zDetail.innerHTML = `<div class="adv-card-detail"><h4 class="adv-h4">${esc(z.name)}</h4>
        <p class="adv-note">地图上 ${int(z.counties)} 个县级单位 · 主要城市：${(z.cities || []).slice(0, 6).map((id) => esc(metros.byKey.get(id)?.name || id)).join("、") || "地图上没有"}${(z.cities || []).length > 6 ? "…" : ""}</p>
        <h4 class="adv-h4">主要伙伴（省份）</h4><div class="adv-zp"></div></div>`;
      barList(zDetail.querySelector(".adv-zp"), {
        compact: true, ariaLabel: "主要伙伴区域",
        rows: (z.partners || []).map(([id, v, m]) => ({ key: id, label: zoneById.get(id)?.name || `区域 ${id}（地图外）`, value: v, text: money(v * MUSD), sub: modeName.get(m) || m, color: MODE_COLOR[m] })),
        onHover: (row) => { const pz = row ? zoneById.get(row.key) : null; link.hover(pz ? zoneHighlight(pz) : null); },
        onClick: (row) => { if (zoneById.has(row.key)) setZone(row.key); },
      });
    }

    // The routes overlay: all visible routes (unless the map-art layer already draws them), the hovered one on top.
    const tradeLayerOn = () => {
      try { return (app.staticLayers?.() || []).some((l) => /trade/i.test(l.id) && (typeof l.visible !== "function" || l.visible())); } catch { return false; }
    };
    const overlay = {
      id: "adv-commerce-routes", z: 18, space: "world",
      draw(ctx2, cam) {
        const s = cam.scale;
        ctx2.save();
        ctx2.lineCap = "round";
        ctx2.lineJoin = "round";
        const vis = visibleRoutes();
        const hot = api.hotRoute || st.route;
        if (!tradeLayerOn()) {
          for (const r of vis) {
            if (r === hot) continue;
            const wpx = 1.2 + 4.5 * Math.sqrt(r.value_musd / vMax);
            const faded = api.modeHot && r.top_mode !== api.modeHot;
            ctx2.setLineDash(r.top_mode === "pipeline" ? [6 / s, 4 / s] : []);
            ctx2.strokeStyle = "rgba(10,8,4,.55)";
            ctx2.lineWidth = (wpx + 2) / s;
            if (!faded) ctx2.stroke(r.path2d);
            ctx2.strokeStyle = withAlpha(MODE_COLOR[r.top_mode] || "#999", faded ? 0.18 : 0.85);
            ctx2.lineWidth = wpx / s;
            ctx2.stroke(r.path2d);
          }
        }
        if (hot) {
          ctx2.setLineDash([]);
          const wpx = 2.5 + 5 * Math.sqrt(hot.value_musd / vMax);
          ctx2.strokeStyle = "rgba(10,8,4,.9)";
          ctx2.lineWidth = (wpx + 4) / s;
          ctx2.stroke(hot.path2d);
          ctx2.strokeStyle = "#ffd36a";
          ctx2.lineWidth = wpx / s;
          ctx2.stroke(hot.path2d);
          for (const p of [hot.pts[0], hot.pts[hot.pts.length - 1]]) {
            if (!p) continue;
            ctx2.beginPath();
            ctx2.arc(p[0], p[1], 5 / s, 0, Math.PI * 2);
            ctx2.fillStyle = "#fff3c4";
            ctx2.fill();
            ctx2.strokeStyle = "rgba(10,8,4,.9)";
            ctx2.lineWidth = 1.5 / s;
            ctx2.stroke();
          }
        }
        ctx2.restore();
      },
    };
    overlayOff = app.registerOverlay(overlay);
    ctx.cleanup(() => overlayOff?.());
    function setHotRoute(r) {
      if (api.hotRoute === r) return;
      api.hotRoute = r || null;
      redraw();
    }
    api.setHotRoute = setHotRoute;
    api.selectRoute = selectRoute;
    api.drawRoutes = drawRoutes;
    drawRoutes();
  }
  function redraw() { app.requestDraw(); }

  // --- ports and airports -----------------------------------------------------------------------------------------
  let portBars = null, airBars = null, portBubbles = null, airBubbles = null;
  if (infra) {
    const v = infra.vintage || {};
    const pBody = section(el, { title: "港口", kicker: esc(v.ports || ""), note: `${esc(infra.rules?.ports || "")} 柱条为港口货物吞吐量，另附集装箱吞吐量。` });
    const ports = (infra.ports || []).map((p) => ({ ...p, key: `p${p.id}` }));
    const PK = [{ key: "tons", label: "货物吞吐量", color: "#4f9ad6" }];
    const portHover = (p) => {
      link.hover(p ? { cells: new Set(p.cell != null ? [p.cell] : []), label: p.name } : null);
      portBubbles?.setHot(p ? p.key : null);
    };
    portBars = stackedBars(pBody, {
      rows: ports.slice(0, 15).map((p) => ({ key: p.key, label: p.name, sub: p.state, parts: { tons: p.tons }, total: p.tons, text: `${count3(p.tons)} 吨` })),
      keys: PK, fmt: (x) => `${count3(x)} 吨`, ariaLabel: "按吞吐量排名的繁忙港口",
      onHover: (x) => portHover(x ? ports.find((p) => p.key === x.row.key) : null),
      onClick: (x) => flyTo(ports.find((p) => p.key === x.row.key)),
    });
    pBody.insertAdjacentHTML("beforeend", swatchLegend(PK) + `<p class="adv-note">交通运输部《港口货物、集装箱吞吐量》中收录的 ${int(ports.length)} 个港口（海港与内河港）的货物吞吐量，2025 年。集装箱吞吐量：${ports.map((p) => `${esc(p.name)} ${count3(p.containers_teu)} 标准箱`).join("、")}。</p>`);

    const aBody = section(el, { title: "机场", kicker: esc(v.airports || ""), note: esc(infra.rules?.airports || "") });
    const airports = (infra.airports || []).map((a) => ({ ...a, key: `a${a.id}` }));
    let aMode = "pax";
    const aHost = mk("div");
    segmented(aBody, { label: "排序依据", value: aMode, options: [{ value: "pax", label: "客运" }, { value: "cargo", label: "货运" }], onChange: (x) => { aMode = x; drawAir(); } });
    aBody.appendChild(aHost);
    const airHover = (a) => {
      link.hover(a ? { cells: new Set(a.cell != null ? [a.cell] : []), label: `${a.id} · ${a.name}` } : null);
      airBubbles?.setHot(a ? a.key : null);
    };
    function drawAir() {
      aHost.innerHTML = "";
      const k = aMode === "pax" ? "enplanements" : "cargo_kg";
      const list = airports.filter((a) => fin(a[k])).sort((a, b) => b[k] - a[k]).slice(0, 15);
      airBars = barList(aHost, {
        rank: true, ariaLabel: aMode === "pax" ? "按旅客吞吐量排名的繁忙机场" : "最繁忙的货运机场",
        rows: list.map((a) => {
          const ch = aMode === "pax" && fin(a.enplanements_prev) && a.enplanements_prev > 0 ? a.enplanements / a.enplanements_prev - 1 : null;
          return {
            key: a.key, label: `${a.id} ${a.city || a.name}`, full: a.name, value: a[k],
            text: aMode === "pax" ? count3(a[k]) : `${count3(a[k] / 1000)} 吨`,
            sub: aMode === "pax" ? (fin(ch) ? `${signedPct(ch)}（较 ${a.year - 1} 年）` : "") : `${a.state}`,
            tone: fin(ch) ? (ch >= 0 ? "good" : "bad") : undefined, color: AIR_COLOR,
          };
        }),
        onHover: (r) => airHover(r ? airports.find((a) => a.key === r.key) : null),
        onClick: (r) => flyTo(airports.find((a) => a.key === r.key)),
      });
      aHost.insertAdjacentHTML("beforeend", `<p class="adv-note">${aMode === "pax" ? "当年的旅客吞吐量；变化率与上一年相比。" : "当年货邮吞吐量，按民航局公布口径（吨）。"}</p>`);
    }
    drawAir();

    // On the map: circles for ports (tons) and airports (boardings or cargo).
    const mBody = section(el, { title: "地图上" });
    let show = "both";
    segmented(mBody, {
      label: "显示", value: show,
      options: [{ value: "both", label: "港口与机场" }, { value: "ports", label: "港口" }, { value: "air", label: "机场" }, { value: "none", label: "仅通道" }],
      onChange: (x) => { show = x; drawSites(); },
    });
    const sizeBox = mk("div");
    mBody.appendChild(sizeBox);
    portBubbles = ctx.bubbles("ports", {
      rMax: 20, alpha: 0.5,
      tip: (b) => `<b>${esc(b.it.name)}</b><br>港口 · <b>${count3(b.it.tons)} 吨</b>（${b.it.year}）· 第 ${b.it.rank} 名<br><span class="sub">集装箱 ${count3(b.it.containers_teu)} 标准箱</span>`,
      onHover: (b) => portBars?.setHot(b ? b.key : null),
      onClick: (b) => { portBars?.setHot(b.key); flyTo(b.it); },
    });
    airBubbles = ctx.bubbles("airports", {
      rMax: 16, alpha: 0.5,
      tip: (b) => `<b>${esc(b.it.id)} · ${esc(b.it.name)}</b><br>${esc(infra.hubs?.[b.it.hub] || "民用机场")} · <b>${count3(b.it.enplanements)}</b> 人次${fin(b.it.cargo_kg) ? `<br><span class="sub">货邮 ${count3(b.it.cargo_kg / 1000)} 吨</span>` : ""}`,
      onHover: (b) => airBars?.setHot(b ? b.key : null),
      onClick: (b) => { airBars?.setHot(b.key); flyTo(b.it); },
    });
    function drawSites() {
      const pMax = Math.max(1, ...ports.map((p) => p.tons || 0)), aMax = Math.max(1, ...airports.map((a) => a.enplanements || 0));
      portBubbles.set(show === "both" || show === "ports" ? ports.filter((p) => fin(p.tons)).map((p) => ({ key: p.key, x: p.x, y: p.y, value: p.tons, color: PORT_COLOR, it: p })) : [], { vMax: pMax });
      airBubbles.set(show === "both" || show === "air" ? airports.filter((a) => fin(a.enplanements) && a.hub && a.hub !== "N").map((a) => ({ key: a.key, x: a.x, y: a.y, value: a.enplanements, color: AIR_COLOR, it: a })) : [], { vMax: aMax });
      sizeBox.innerHTML = (show === "both" || show === "ports" ? sizeLegend([5e6, 10e6], (x) => 20 * Math.sqrt(x / pMax), (x) => `${count3(x)} 吨`, "港口（蓝色）：吞吐量") : "")
        + (show === "both" || show === "air" ? sizeLegend([1e6, 20e6], (x) => 16 * Math.sqrt(x / aMax), (x) => count3(x), "机场（金色）：旅客吞吐量，仅枢纽") : "");
    }
    drawSites();

    // Roads and rail: the counts and rules (the map-art layers draw them; switches live in the Map menu).
    const nBody = section(el, { title: "公路与铁路", open: false });
    const nRoad = [0, 0], nRail = [0, 0];
    for (const r of infra.roads || []) nRoad[r[2]] = (nRoad[r[2]] || 0) + 1;
    for (const r of infra.rail || []) nRail[r[2]] = (nRail[r[2]] || 0) + 1;
    const toggles = (() => { try { return app.ui.mapToggles?.() || []; } catch { return []; } })();
    nBody.innerHTML = `<p class="adv-note">${(infra.road_classes || []).map((c, i) => `<b>${esc(c.name)}</b>：${int(nRoad[i] || 0)} 条六边形连线`).join(" · ")}<br>${(infra.rail_tiers || []).map((c, i) => `<b>${esc(c.name)}</b>：${int(nRail[i] || 0)} 条六边形连线`).join(" · ")}</p>
      <p class="adv-note">${esc(infra.rules?.roads || "")}</p><p class="adv-note">${esc(infra.rules?.rail || "")}</p>
      ${toggles.length ? `<p class="adv-note">可在“资源”旁的<b>地图</b>菜单中开关公路、铁路与设施图层。</p>` : ""}`;
  }
  function flyTo(p) {
    if (!p) return;
    focusPoint(app, p.x, p.y, Math.min(app.cam.maxScale, Math.max(app.cam.scale, (app.cam.fitScale || 1) * 3)));
  }

  el.insertAdjacentHTML("beforeend", sourcesHtml(data, [...(trade?.sources || []), ...(infra?.sources || [])], [
    "货运通道是构造的示意流量：以各省公布的货运量（没有的退回 GDP、再退回人口）做引力模型（流量 ∝ 规模积 ÷ 距离^1.1），再校准到各省货运量合计的 8%，货值按 8 000 元/吨的假设换算。数值只表示相对强弱，不能当作统计数字引用。",
    "进出口总额来自国家统计局分省年度数据（2023 年，亿元），是公布值而不是构造值；该指标只给总额，没有公布进口与出口的分列，港澳台未公布该指标。",
    "区域为 34 个省级行政区。画出的线路沿已标注的高速公路与国道最短路，仅为绘图辅助，并不代表货物实际走线。",
    "港口吞吐量为 2025 年交通运输部《港口货物、集装箱吞吐量》中收录的港口；没有分国内、进口、出口的拆分，因此只显示总量。",
    "机场为 2025 年中国民航局旅客吞吐量排名中的中国机场；旅客吞吐量是进港与出港人次合计，货邮吞吐量以公斤计并折算为吨。",
    "OpenStreetMap 的公路与铁路是地图美术素材，不是运量统计：线位经过简化，铁路也只覆盖部分线路。",
  ]));

  return {
    onMapHover(h) {
      if (!routes.length) return;
      const list = h.cell >= 0 ? (routeCells.get(h.cell) || []).filter((r) => (!st.mode || r.top_mode === st.mode) && (!st.zone || r.a === st.zone || r.b === st.zone)) : [];
      const fromLayer = h.item?.kind === "route" ? routes.find((x) => x.a === h.item.data?.route?.a && x.b === h.item.data?.route?.b) : null;
      const r = fromLayer || list[0] || null;
      if (h.item?.kind === "port") portBars?.setHot(`p${h.item.data?.id}`);
      if (h.item?.kind === "airport") airBars?.setHot(`a${h.item.data?.id}`);
      routeBars?.setHot(r ? r.key : null);
      // Only light the route up from the map when no circle is under the pointer (those have their own hover).
      api.setHotRoute?.(r);
      const z = h.cell >= 0 ? zoneOfCell(h.cell) : null;
      zTable?.setHot(z, false);
    },
    onMapClick(ev) {
      if (ev.item?.kind === "port" || ev.item?.kind === "airport") { flyTo(ev.item.data); return true; }
      const list = ev.item?.kind === "route" ? routes.filter((x) => x.a === ev.item.data?.route?.a && x.b === ev.item.data?.route?.b) : ev.cell >= 0 ? routeCells.get(ev.cell) || [] : [];
      const r = list.find((x) => (!st.mode || x.top_mode === st.mode) && (!st.zone || x.a === st.zone || x.b === st.zone));
      if (r && !ev.city) { api.selectRoute(r); return true; }
      return false;
    },
    onEscape() {
      if (st.route) { api.selectRoute(st.route); return true; }
      if (st.zone || st.mode) { st.zone = null; st.mode = null; link.base(null); api.drawRoutes?.(); zTable?.setSelected(null); return true; }
      return false;
    },
  };

  function zoneOfCell(cell) {
    if (!zoneOfCity) { zoneOfCity = new Map(); for (const z of zoneById.values()) for (const id of z.cities || []) zoneOfCity.set(id, z.id); }
    const m = metros.rowAtCell(cell);
    return m ? zoneOfCity.get(m.key) ?? null : null;
  }
}

/** A smooth Path2D through hex-centre points (quadratic curves through the midpoints), in km. */
function smoothPath(pts) {
  const p = new Path2D();
  if (!pts.length) return p;
  p.moveTo(pts[0][0], pts[0][1]);
  if (pts.length === 2) { p.lineTo(pts[1][0], pts[1][1]); return p; }
  for (let i = 1; i < pts.length - 1; i++) {
    const mx = (pts[i][0] + pts[i + 1][0]) / 2, my = (pts[i][1] + pts[i + 1][1]) / 2;
    p.quadraticCurveTo(pts[i][0], pts[i][1], mx, my);
  }
  const l = pts[pts.length - 1];
  p.lineTo(l[0], l[1]);
  return p;
}
