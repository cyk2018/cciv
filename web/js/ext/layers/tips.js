// Hover tooltips for the map-art layers (HTML strings; every data value is escaped). Each says where the number comes
// from and the caveat that matters for it (trade flows are model estimates; military sites have no published
// headcount; the trade arc is a drawing aid; curated landmarks are an editorial pick).
import { esc, compact, int, pct } from "../../format.js";
import { FORT_KINDS, fortKind, WONDER_KINDS } from "../../render/art/sites.js";
import { MODE_STYLE } from "../../render/art/improvements.js";

const muted = (s) => `<span class="muted">${s}</span>`;
const num = (n, d = 1) => (n == null || !Number.isFinite(n) ? "–" : compact(n));
const sign = (x) => (x > 0 ? "+" : x < 0 ? "−" : "±");

function yuan(n) {
  if (n == null || !Number.isFinite(n)) return "–";
  const a = Math.abs(n);
  if (a >= 1e12) return `¥${(n / 1e12).toFixed(2)} 万亿`;
  if (a >= 1e8) return `¥${(n / 1e8).toFixed(a >= 1e10 ? 0 : 1)} 亿`;
  if (a >= 1e4) return `¥${(n / 1e4).toFixed(a >= 1e6 ? 0 : 1)} 万`;
  return `¥${int(n)}`;
}

const HUB_NAME = { L: "大型枢纽", M: "中型枢纽", S: "小型枢纽", N: "非枢纽主要机场" };
const PORT_TYPE = { coastal: "沿海港口", great_lakes: "内河港口", inland: "内河港口" };

export const tips = {
  port(p, m) {
    const yr = p.year ?? "";
    const lines = [
      `<b>${esc(p.name)}</b> ${muted(`${esc(PORT_TYPE[p.type] || "港口")}，${esc(p.state || "")}`)}`,
      `按吞吐量排名第 ${esc(p.rank)} · <b>${num(p.tons)}</b> 吨（${esc(yr)}）`,
    ];
    if (p.foreign != null || p.domestic != null) lines.push(`外贸 ${num(p.foreign)} · 内贸 ${num(p.domestic)}`);
    if (p.imports != null || p.exports != null) lines.push(`进口 ${num(p.imports)} · 出口 ${num(p.exports)}`);
    lines.push(muted("交通运输部公布的规模以上港口吞吐量；绘制在港口区域的中心（沿江的长形港口位置为近似值）。"));
    return lines.join("<br>");
  },
  airport(a) {
    const lines = [`<b>${esc(a.id)} · ${esc(a.name)}</b> ${muted(esc([a.city, a.state].filter(Boolean).join(", ")))}`];
    lines.push(a.hub ? esc(HUB_NAME[a.hub] || a.hub) : "全货运机场（不是主要客运机场）");
    if (a.enplanements != null) {
      let ch = "";
      if (a.enplanements_prev > 0) {
        const r = a.enplanements / a.enplanements_prev - 1;
        ch = `（相比 ${a.year - 1} 年 ${sign(r)}${Math.abs(r * 100).toFixed(1)}%）`;
      }
      lines.push(`<b>${num(a.enplanements)}</b> 次登机（${esc(a.year)} 年）${ch}`);
    }
    if (a.cargo_kg != null) lines.push(`货邮吞吐量 ${num(a.cargo_kg / 1000)} 吨`);
    lines.push(muted("民航西南地区管理局公布的历年旅客吞吐量。"));
    return lines.join("<br>");
  },
  fort(f, m) {
    const comp = m.data.military?.components?.find((c) => c.id === f.component);
    const name = comp?.name || FORT_KINDS[fortKind(f.component)]?.name || "国防设施";
    const tier = { major: "大型军用机场", base: "军用机场", site: "军用场站" }[f.tier] || "";
    const status = { act: "", semi: " · 半活跃", care: " · 看管状态" }[f.status] ?? "";
    const lines = [
      `<b>${esc(f.name)}</b> ${muted(esc(f.state || ""))}`,
      `${esc(name)}${f.joint ? " · 联合基地" : ""} · ${esc(tier)}${esc(status)}`,
    ];
    if (f.area_km2 != null) lines.push(`边界面积 ${int(f.area_km2)} 平方公里`);
    lines.push(muted("OurAirports 与公开资料。中国不公布设施级兵力与边界，圆点表示跑道位置。"));
    return lines.join("<br>");
  },
  range(r, m) {
    const comp = m.data.military?.components?.find((c) => c.id === r.component);
    return [
      `<b>${esc(r.name)}</b> ${muted(esc(r.state || ""))}`,
      `限制区 · ${esc(comp?.name || "")}${r.area_km2 != null ? ` · ${int(r.area_km2)} 平方公里` : ""}`,
      muted("中国没有公开的靶场边界数据，因此本栏为空。"),
    ].join("<br>");
  },
  wonder(x, m) {
    const k = WONDER_KINDS[x.kind]?.name || "奇观";
    const rule = m.data.wonders?.rules?.find((r) => r.id === x.rule);
    const mt = x.metrics || {};
    const lines = [`<b>${esc(x.name)}</b> ${muted(esc([x.state, x.city].filter(Boolean).join(" · ")))}`];
    if (x.kind === "university") {
      lines.push(`${esc(mt.category || k)}`);
      if (mt.rd_usd != null) lines.push(`到校科研总经费 ${yuan(mt.rd_usd)}（${esc(mt.year)} 年）`);
      if (mt.enrollment != null) lines.push(`${int(mt.enrollment)} 名学生（${esc(mt.year)} 年）`);
    } else if (mt.visits != null) {
      lines.push(`${esc(mt.category || k)}`);
      lines.push(`<b>${num(mt.visits)}</b> 万人次游客（${esc(mt.year)} 年）`);
      if (mt.ticket_revenue_yi != null) lines.push(`门票收入 ${mt.ticket_revenue_yi} 亿元`);
    } else if (mt.capacity_mw != null) {
      lines.push(`${esc(mt.category || k)}`);
      lines.push(`装机 <b>${int(mt.capacity_mw)}</b> MW（${esc(mt.year)} 年）`);
    } else if (mt.passengers_10k != null) {
      lines.push(`${esc(mt.category || k)}`);
      lines.push(`旅客吞吐量 <b>${num(mt.passengers_10k)}</b> 万人次（${esc(mt.year)} 年）`);
    } else if (mt.cargo_10k_t != null) {
      lines.push(`${esc(mt.category || k)}`);
      lines.push(`货物吞吐量 <b>${num(mt.cargo_10k_t)}</b> 万吨（${esc(mt.year)} 年）`);
    } else {
      lines.push(`${esc(mt.category || k)}`);
    }
    if (mt.note) lines.push(muted(esc(mt.note)));
    if (rule?.text) lines.push(muted(esc(rule.text)));
    return lines.join("<br>");
  },
  route(rt, m) {
    const r = rt.route;
    const t = m.data.trade || {};
    const a = rt.a?.short || rt.a?.name || r.a, b = rt.b?.short || rt.b?.name || r.b;
    const modes = Object.entries(r.modes || {}).filter(([, v]) => v >= 0.05).sort((p, q) => q[1] - p[1])
      .map(([k, v]) => `${esc(MODE_STYLE[k]?.label || k)} ${Math.round(v * 100)}%`).join(" · ");
    const com = t.commodities?.[r.top_commodity];
    const lines = [
      `<b>${esc(a)} ⇄ ${esc(b)}</b> ${muted(`贸易路线 #${esc(r.rank)}`)}`,
      `<b>${yuan(r.value_musd * 1e6)}</b> 的年货运额，${num(r.tons_k * 1e3)} 吨（${esc(t.year ?? "")} 年构造值）`,
    ];
    if (modes) lines.push(modes);
    if (com) lines.push(`主要商品：${esc(com)}`);
    lines.push(muted("两个方向之和。绘制为两省份锚点城市之间的弧线：本文件是引力模型构造的示意流量，不是实测 OD。"));
    return lines.join("<br>");
  },
};
