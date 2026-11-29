// City View "Citizens" rows: the county-level city's people as rows of small figures (citizens.json,
// 第七次全国人口普查分县表). Three rows: age, education, employment by sector.
//
//   citizensHtml(m, data) → HTML      the rows (placeholders for the figure canvases)
//   mountCitizens(host, m, data)       paints the figures and wires the hover / focus read-out
//
// Each row: N figures (10 / 10 / 12 from the file), a caption ("each figure ≈ 72K people"), a read-out line
// that a hovered or focused figure fills ("in Chengdu's residents, 6 in 10 are of working age (province: 6 in 10)"),
// and a thin province bar for comparison. A row the source does not publish is said so, never drawn as zeros.
import { esc, int, pct } from "../../format.js";
import { compact } from "./fmt.js";
import { CATEGORY_COLOR, figureCanvas, loadPainter } from "./figures.js";

const ROWS = [
  { id: "age", title: "年龄结构", sub: "常住人口（七普）", noun: ["居民", "居民"], n: 10 },
  { id: "education", title: "受教育程度", sub: "6 岁及以上人口（七普）", noun: ["6 岁及以上人口", "6 岁及以上人口"], n: 10 },
  { id: "workforce", title: "就业结构", sub: "就业人员按三次产业", noun: ["就业人员", "就业人员"], n: 12 },
];

// [singular verb phrase, plural verb phrase] per category.
const PHRASE = {
  age: {
    child: ["是少年儿童（0—14 岁）", "是少年儿童（0—14 岁）"],
    young: ["是劳动年龄人口（15—59 岁）", "是劳动年龄人口（15—59 岁）"],
    elder60: ["是低龄老年人（60—64 岁）", "是低龄老年人（60—64 岁）"],
    elder: ["是老年人（65 岁及以上）", "是老年人（65 岁及以上）"],
  },
  education: {
    primary: ["只有小学及以下学历", "只有小学及以下学历"],
    junior: ["是初中学历", "是初中学历"],
    highschool: ["是高中或中专学历", "是高中或中专学历"],
    university: ["拥有大学专科及以上学历", "拥有大学专科及以上学历"],
  },
  workforce: {
    primary: ["从事第一产业（农林牧渔）", "从事第一产业（农林牧渔）"],
    secondary: ["从事第二产业（工业与建筑）", "从事第二产业（工业与建筑）"],
    tertiary: ["从事第三产业（服务业）", "从事第三产业（服务业）"],
  },
};

// Short legend labels.
const SHORT = {
  age: { child: "0—14 岁", young: "15—59 岁", elder60: "60—64 岁", elder: "65 岁以上" },
  education: { primary: "小学及以下", junior: "初中", highschool: "高中与中专", university: "大专及以上" },
  workforce: { primary: "第一产业", secondary: "第二产业", tertiary: "第三产业" },
};

// Full labels for tooltips and the callout.
const FULL = {
  age: {
    child: "少年儿童（0—14 岁）", young: "劳动年龄人口（15—59 岁）",
    elder60: "低龄老年人（60—64 岁）", elder: "老年人（65 岁及以上）",
  },
  education: {
    primary: "小学及以下", junior: "初中", highschool: "高中与中专", university: "大学专科及以上",
  },
  workforce: {
    primary: "第一产业从业人员（农林牧渔）", secondary: "第二产业从业人员（工业与建筑）",
    tertiary: "第三产业从业人员（服务业）",
  },
};

const fullLabel = (rowId, key, dataLabel) => FULL[rowId]?.[key] || dataLabel || key;

/** Largest-remainder rounding of counts into n figures (the pipeline's method, for rows without figures). */
export function largestRemainder(counts, keys, n) {
  const tot = keys.reduce((a, k) => a + (counts[k] || 0), 0);
  if (!(tot > 0)) return null;
  const raw = keys.map((k) => ((counts[k] || 0) / tot) * n);
  const out = raw.map(Math.floor);
  let left = n - out.reduce((a, v) => a + v, 0);
  const order = raw.map((v, j) => [v - Math.floor(v), j]).sort((a, b) => b[0] - a[0] || a[1] - b[1]);
  for (let k = 0; k < left; k++) out[order[k][1]]++;
  return Object.fromEntries(keys.map((k, j) => [k, out[j]]));
}

/** "十人中有 6 人", "每 7 人中有 1 人", "不足千分之一". */
export function oneIn(share) {
  if (share == null || !Number.isFinite(share)) return null;
  if (share <= 0) return { text: "无人", plural: true };
  if (share < 0.001) return { text: "不足千分之一", plural: false };
  if (share >= 0.3) {
    const k = Math.round(share * 10);
    return k >= 10 ? { text: "几乎所有人", plural: true } : { text: "十人中有 " + k + " 人", plural: k !== 1 };
  }
  const n = Math.round(1 / share);
  return { text: `每 ${int(n)} 人中有 1 人`, plural: false };
}

function sentence(rowId, key, share, natShare, cityName, noun) {
  const a = oneIn(share);
  if (!a) return "";
  const ph = PHRASE[rowId]?.[key] || ["属于这一类", "属于这一类"];
  const prov = oneIn(natShare);
  return `${cityName} 的${noun[1]}中，${a.text}${a.plural ? ph[1] : ph[0]}${prov ? `（全国：${prov.text}）` : ""}`;
}

function rowModel(rowDef, row, nat, groups, figuresN) {
  const keys = (groups[rowDef.id] || []).map((g) => g.key);
  const n = figuresN[rowDef.id] ?? rowDef.n ?? 10;
  const figs = row.figures || largestRemainder(row.counts || {}, keys, n);
  const natFigs = nat?.figures || (nat ? largestRemainder(nat.counts || {}, keys, n) : null);
  return { keys, n, figs, natFigs };
}

// Specialists by row/key from the file (ratios from unrounded shares).
function specMap(city) {
  const m = new Map();
  for (const s of city?.specialists || []) m.set(`${s.row}|${s.key}`, s);
  return m;
}

/** The Citizens rows. data = citizens.json (or null / undefined while loading). */
export function citizensHtml(m, data) {
  const c = m.city;
  if (data === undefined) return `<p class="muted cv-note">正在加载居民构成…</p>`;
  if (!data || !data.cities) return `<p class="muted cv-note">居民构成数据不可用。</p>`;
  const row0 = data.cities[c.id];
  if (!row0) {
    return `<p class="muted cv-note">${esc(data.vintage || "第七次全国人口普查")} 中没有 ${esc(c.name)} 的居民表，因此此处没有居民图示。</p>`;
  }
  const nat = data.national || {};
  const groups = data.groups || {};
  const specs = specMap(row0);
  const label = Object.fromEntries(Object.entries(groups).map(([r, gs]) => [r, Object.fromEntries(gs.map((g) => [g.key, fullLabel(r, g.key, g.label)]))]));

  // Headline: working-age share, university share, primary-sector share.
  const age = row0.age, edu = row0.education, work = row0.workforce;
  const chip = (v, prov, fmt, lbl, tip) => (v == null ? "" : `<div class="cv-cz-chip" title="${esc(tip)}"><b>${fmt(v)}</b><span>${esc(lbl)}</span>${prov != null ? `<small>全国 ${fmt(prov)}</small>` : ""}</div>`);
  const top = (row0.specialists || []).find((s) => s.ratio >= (data.rule?.specialist_high ?? 1.5));
  const topRow = ROWS.find((r) => r.id === top?.row);
  const great = top && topRow ? `<div class="cv-great" style="--fc:${esc(CATEGORY_COLOR[top.row]?.[top.key] || "#c9a45c")}">
      <span class="cv-great-fig" data-great="${esc(top.row)}|${esc(top.key)}" aria-hidden="true"></span>
      <div><small>突出的结构特征</small><b>${esc(label[top.row]?.[top.key] || top.key)}</b>
      <span>本地 ${esc(topRow.noun[1])}中占 ${pct(top.share, 1)}，全国占 ${pct(top.national, 1)}：为全国占比的 ${top.ratio.toFixed(1)} 倍。</span></div></div>` : "";

  const rows = ROWS.map((rd) => {
    const row = row0[rd.id];
    const head = `<div class="cv-cz-h"><b>${esc(rd.title)}</b><span>${esc(rd.sub)}</span></div>`;
    if (!row) {
      return `<div class="cv-cz-row missing" data-row="${rd.id}">${head}
        <p class="muted cv-note">${esc(data.vintage || "第七次全国人口普查")} 中没有 ${esc(c.name)} 的这张表，因此省略此行。</p></div>`;
    }
    const { keys, n, figs } = rowModel(rd, row, nat[rd.id], groups, data.figures || {});
    if (!figs) return `<div class="cv-cz-row missing" data-row="${rd.id}">${head}<p class="muted cv-note">此行没有计数数据。</p></div>`;
    const per = row.total / n;
    const cells = [];
    for (const k of keys) {
      for (let j = 0; j < (figs[k] || 0); j++) {
        const sp = specs.get(`${rd.id}|${k}`);
        const mark = sp ? (sp.ratio >= 1 ? "up" : "down") : "";
        cells.push(`<span class="cv-fig${mark ? ` ${mark}` : ""}" tabindex="${j ? -1 : 0}" role="img" data-k="${esc(k)}" aria-label="${esc(label[rd.id]?.[k] || k)}"></span>`);
      }
    }
    // Legend: every category, with its share, the province share and a chevron for specialists.
    const legend = keys.map((k) => {
      const sh = row.shares?.[k], prov = nat[rd.id]?.shares?.[k];
      const sp = specs.get(`${rd.id}|${k}`);
      const chev = sp ? `<em class="${sp.ratio >= 1 ? "up" : "down"}" title="为全国占比的 ${sp.ratio.toFixed(1)} 倍">${sp.ratio >= 1 ? "▲" : "▼"}</em>` : "";
      return `<span class="cv-cz-k${figs[k] ? "" : " zero"}" data-k="${esc(k)}" title="${esc(label[rd.id]?.[k] || k)}：${sh != null ? pct(sh, 1) : "–"}${prov != null ? `（全国 ${pct(prov, 1)}）` : ""}${figs[k] ? "" : "。四舍五入后不显示人物图示。"}"><i style="background:${esc(CATEGORY_COLOR[rd.id]?.[k] || "#888")}"></i>${esc(SHORT[rd.id]?.[k] || k)} <small>${sh != null ? pct(sh, 0) : "–"}</small>${chev}</span>`;
    }).join("");
    // Province comparison bar (shares), aligned with the figures' order.
    const provBar = nat[rd.id]?.shares ? `<div class="cv-cz-us" title="全国构成，顺序相同"><span>全国</span><div>${keys.map((k) => {
      const s = nat[rd.id].shares[k] || 0;
      return s > 0 ? `<i style="flex:${s};background:${esc(CATEGORY_COLOR[rd.id]?.[k] || "#888")}" title="${esc(SHORT[rd.id]?.[k] || k)}：在全国占 ${pct(s, 1)}"></i>` : "";
    }).join("")}</div></div>` : "";
    const cap = `每个人物 ≈ ${compact(per)} 名${rd.noun[1]} · 共 ${compact(row.total)} 名${rd.n && !row.figures ? " · 此处已四舍五入" : ""}`;
    return `<div class="cv-cz-row" data-row="${rd.id}" style="--n:${n}">${head}
      <div class="cv-figs" role="group" aria-label="${esc(rd.title)}：${keys.filter((k) => figs[k]).map((k) => `${n} 个人物中有 ${figs[k]} 个代表${SHORT[rd.id]?.[k] || k}`).join("，")}">${cells.join("")}</div>
      ${provBar}
      <div class="cv-cz-out" aria-live="polite" data-default="${esc(cap)}">${esc(cap)}</div>
      <div class="cv-cz-legend">${legend}</div>
    </div>`;
  }).join("");

  const assumed = `<p class="cv-warn">年龄与受教育程度直接取自本行政区自己的第七次全国人口普查分县表；就业结构取自同一张表的「按行业分组的人口」，该表是 10% 住户抽样的长表，已按本县实际抽样率放大回全人口口径。普查未发布分县数据的行政区，这三行会直接说明没有这张表。</p>`;
  return `
    <div class="cv-cz-top">
      ${chip(age?.shares?.young, nat.age?.shares?.young, (v) => pct(v, 0), "劳动年龄人口", "15—59 岁人口占常住人口比重（七普）")}
      ${chip(edu?.shares?.university, nat.education?.shares?.university, (v) => pct(v, 0), "大专及以上", "大学专科及以上学历人口占 6 岁及以上人口比重（七普）")}
      ${chip(work?.shares?.primary, nat.workforce?.shares?.primary, (v) => pct(v, 0), "第一产业就业", "第一产业从业人员占全部就业人员比重（七普分县表）")}
    </div>
    ${great}
    ${assumed}
    <div class="cv-cz">${rows}</div>
    <p class="cv-note">${esc(data.vintage || "第七次全国人口普查")}。年龄按 0—14 岁、15—59 岁、60—64 岁、65 岁及以上分组；受教育程度按小学及以下、初中、高中与中专、大学专科及以上分组；就业按三次产业分组。人物数按最大余数法四舍五入，因此每行总数保持一致；悬停或点击人物可查看其占比。▲▼ = 至少为全国占比的 1.5 倍，或至多为 0.67 倍。</p>`;
}

/** Paint the figure canvases and wire the read-outs. */
export function mountCitizens(host, m, data) {
  if (!host || !data?.cities?.[m.city.id]) return;
  const row0 = data.cities[m.city.id];
  const nat = data.national || {};
  const dpr = Math.min(3, Math.max(1, Math.round((devicePixelRatio || 1) * 2) / 2));
  const paintAll = () => {
    host.querySelectorAll(".cv-cz-row[data-row]").forEach((rowEl) => {
      const rid = rowEl.dataset.row;
      rowEl.querySelectorAll(".cv-fig").forEach((el) => {
        const src = figureCanvas(rid, el.dataset.k, 36, dpr);
        const cv = document.createElement("canvas");
        cv.width = src.width;
        cv.height = src.height;
        cv.getContext("2d").drawImage(src, 0, 0);
        el.replaceChildren(cv);
      });
    });
    const g = host.querySelector("[data-great]");
    if (g) {
      const [rid, k] = g.dataset.great.split("|");
      const src = figureCanvas(rid, k, 36, dpr);
      const cv = document.createElement("canvas");
      cv.width = src.width;
      cv.height = src.height;
      cv.getContext("2d").drawImage(src, 0, 0);
      g.replaceChildren(cv);
    }
  };
  paintAll();
  loadPainter().then(() => { if (host.isConnected) paintAll(); });

  host.querySelectorAll(".cv-cz-row[data-row]").forEach((rowEl) => {
    const rid = rowEl.dataset.row;
    const rd = ROWS.find((r) => r.id === rid);
    const row = row0[rid];
    const out = rowEl.querySelector(".cv-cz-out");
    if (!row || !out) return;
    const show = (k) => {
      rowEl.querySelectorAll("[data-k]").forEach((el) => el.classList.toggle("lit", el.dataset.k === k));
      rowEl.classList.toggle("focus", !!k);
      if (!k) {
        out.textContent = out.dataset.default;
        out.classList.remove("on");
        return;
      }
      const sh = row.shares?.[k], prov = nat[rid]?.shares?.[k];
      out.innerHTML = `${esc(sentence(rid, k, sh, prov, m.city.name, rd.noun))}<small>本地 ${sh != null ? pct(sh, 1) : "–"}${prov != null ? ` · 全国 ${pct(prov, 1)}` : ""}${row.counts?.[k] != null ? ` · 约 ${compact(row.counts[k])} 人` : ""}</small>`;
      out.classList.add("on");
    };
    let pinned = null;
    rowEl.addEventListener("pointerover", (e) => {
      const el = e.target.closest("[data-k]");
      if (el && rowEl.contains(el)) show(el.dataset.k);
    });
    rowEl.addEventListener("pointerleave", () => show(pinned));
    rowEl.addEventListener("focusin", (e) => {
      const el = e.target.closest("[data-k]");
      if (el) show(el.dataset.k);
    });
    rowEl.addEventListener("focusout", () => show(pinned));
    rowEl.addEventListener("click", (e) => {
      const el = e.target.closest("[data-k]");
      if (!el) return;
      pinned = pinned === el.dataset.k ? null : el.dataset.k;
      show(pinned);
    });
  });
}
