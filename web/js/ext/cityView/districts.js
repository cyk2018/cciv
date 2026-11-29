// City View "Districts": the county-level city's industry specialisation (districts.json, derived from the
// three-sector employment and the provincial industry mix) as strategy-game districts, plus the Encampment tier
// from military.json (military airfields; no personnel counts are published).
//
//   cityDistricts(ddata, mil, id) → [district]   the city's districts, strongest first, each with what the dock and
//                                                the map plaques need ({id, name, short, color, icon, lq, emp, …})
//   badgeOf(ddata, id) → {label, text, color, icon, district} | null | undefined   the city-type badge
//   districtsHtml(m, ddata, mil) → HTML          the section body
//   badgeHtml(m, ddata) → HTML                   the header badge
import { esc, int, pct } from "../../format.js";
import { compact, money } from "./fmt.js";
import { icon } from "../../ui/icon.js";
import { hasIcon } from "../../icons.js";

// Icons the district catalog names (d-*) are not drawn yet; until they are, a near icon from the set stands in,
// and canvas plaques without any icon get the letter in `mark`.
const FALLBACK = {
  campus: ["y-science", "🎓"], commercial_hub: ["i-finance", "💰"], industrial_zone: ["i-manufacturing", "🏭"],
  harbor: ["i-transportation", "⚓"], theater_square: ["i-arts", "🎭"], entertainment_complex: ["i-accommodation", "🎡"],
  aerodrome: ["i-transportation", "✈️"], government_plaza: ["i-public_admin", "🏛"], encampment: [null, "⛺"],
  aqueduct: ["i-utilities", "💧"],
};
const SHORT = {
  campus: "校园", commercial_hub: "商业", industrial_zone: "工业", harbor: "港口", theater_square: "剧院",
  entertainment_complex: "休闲", aerodrome: "机场", government_plaza: "政府广场", encampment: "营地",
  aqueduct: "引水渠",
};
const TIER = { garrison: "卫戍区", fortress: "要塞" };

const catCache = new WeakMap();
function catalog(ddata) {
  let m = catCache.get(ddata);
  if (!m) catCache.set(ddata, (m = new Map((ddata?.catalog || []).map((c) => [c.id, c]))));
  return m;
}

export function iconFor(id, cat) {
  if (cat?.icon && hasIcon(cat.icon)) return cat.icon;
  const f = FALLBACK[id]?.[0];
  return f && hasIcon(f) ? f : null;
}

const instCache = new WeakMap();
function installationsById(mil) {
  let m = instCache.get(mil);
  if (!m) instCache.set(mil, (m = new Map((mil?.installations || []).map((i) => [i.id, i]))));
  return m;
}

/**
 * The city's districts: districts.json entries (strongest first), with military.json's Encampment merged in (its
 * tier label; added at the end when only military.json has one).
 */
export function cityDistricts(ddata, mil, id) {
  const cat = catalog(ddata);
  const row = ddata?.cities?.[id] || null;
  const mc = mil?.cities?.[id] || null;
  const out = [];
  for (const d of row?.districts || []) {
    const c = cat.get(d.id) || {};
    const spec = d.via === "specialty" && d.sub;
    out.push({
      ...d, name: c.name || d.id, color: c.color || "#5a6a7a", icon: iconFor(d.id, c), emoji: FALLBACK[d.id]?.[1] || "◆",
      cat: c, subName: d.sub ? c.sub?.[d.sub] || ddata.industries?.[d.sub]?.title || d.sub : null,
      // The map plaque: a speciality-qualified district is labelled by that speciality (its own LQ is the reason).
      short: spec ? c.sub?.[d.sub] || SHORT[d.id] : SHORT[d.id] || c.name || d.id,
      mapLq: spec ? d.sub_lq : d.lq,
      military: d.id === "encampment" ? mc : null,
    });
  }
  if (mc && !out.some((d) => d.id === "encampment")) {
    const c = cat.get("encampment") || {};
    out.push({
      id: "encampment", name: c.name || "营地", color: c.color || "#8a4a3a", icon: iconFor("encampment", c), emoji: "⛺",
      cat: c, lq: null, emp: null, short: TIER[mc.tier] || "营地", mapLq: null, military: mc, militaryOnly: true,
    });
  }
  for (const d of out) {
    if (d.military) d.tierLabel = TIER[d.military.tier] || d.military.tier;
  }
  return out;
}

/** The city-type badge; undefined while districts.json is loading, null when there is none. */
export function badgeOf(ddata, id) {
  if (!ddata) return ddata; // undefined (loading) or null (missing)
  const row = ddata.cities?.[id];
  if (!row) return null;
  if (!row.badge) return { label: "多元化", text: "没有街区符合规则：没有哪个行业组特别突出。", color: "#6a7484", icon: null, district: null };
  const c = catalog(ddata).get(row.badge.district) || {};
  return { ...row.badge, color: c.color || "#6a7484", icon: iconFor(row.badge.district, c), emoji: FALLBACK[row.badge.district]?.[1] };
}

export function badgeHtml(m, ddata) {
  const b = badgeOf(ddata, m.city.id);
  if (!b) return "";
  return `<span class="cv-type${b.district ? "" : " plain"}" style="--tc:${esc(b.color)}" title="城市类型：${esc(b.text || b.label)}（${esc(String(ddata.year || ""))} 年普查）">
    <span class="cv-type-ic">${icon(b.icon, b.emoji || "◆", { size: 13 })}</span>${esc(b.label)}</span>`;
}

const ge = (lb) => (lb ? "≥" : "");
const signed = (x) => (x == null ? "–" : `${x >= 0 ? "+" : "−"}${Math.abs(x * 100).toFixed(1)}%`);

function lqTag(lq, lb, tip) {
  if (lq == null) return "";
  const cls = lq >= 1.25 ? "hi" : lq <= 0.75 ? "lo" : "mid";
  return `<span class="cv-lq ${cls}" title="${esc(tip || `区位商：为全国就业占比的 ${lq.toFixed(2)} 倍`)}">×${ge(lb)}${lq.toFixed(1)}</span>`;
}

function districtCard(d, row, ddata, mil) {
  const nat = ddata?.national || {};
  const c = d.cat || {};
  const lb = !!d.lower_bound;
  const supTip = lb ? " 这个数字是下限：部分行业无法单独拆分。" : "";
  const facts = [];
  if (d.emp != null) {
    facts.push(`<div><span>岗位</span><b>${ge(lb)}${compact(d.emp)}</b><small>${d.share != null ? `占县级单位的 ${pct(d.share, 1)}` : ""}</small></div>`);
  }
  if (d.avg_pay != null) {
    facts.push(`<div><span>平均薪酬</span><b>${money(d.avg_pay)}</b><small>${row?.avg_pay != null ? `县级单位 ${money(row.avg_pay)}` : ""}</small></div>`);
  }
  if (d.strength != null) {
    facts.push(`<div title="超出全国常规水平的岗位数：岗位 − 岗位 ÷ 区位商（街区排名依据）"><span>超出常规</span><b>${ge(lb)}${compact(Math.max(0, d.strength))}</b><small>个岗位</small></div>`);
  }
  let spec = "";
  if (d.sub && d.subName) {
    // the speciality's own withheld flag (districts.json sub_lower_bound; older files: the top-industries row)
    const slb = d.sub_lower_bound ?? !!(row?.top || []).find((t) => t.naics === d.sub)?.lower_bound;
    spec = `<p class="cv-dc-sub">${d.via === "specialty" ? "入选依据" : "最强专长"}：<b>${esc(d.subName)}</b> ${lqTag(d.sub_lq, slb, slb ? `区位商：至少为全国占比的 ${d.sub_lq.toFixed(2)} 倍（部分行业无法单独拆分，因此这是一个下限）` : undefined)}${
      d.sub_emp != null ? ` <small>${ge(slb)}${compact(d.sub_emp)} 个岗位</small>` : ""}${
      d.via === "specialty" && d.lq != null ? `<br><small>该街区的行业整体为全国占比的 ${d.lq.toFixed(2)} 倍；仅凭这一专长就满足了规则。</small>` : ""}</p>`;
  }
  let milHtml = "";
  if (d.military) {
    const mc = d.military;
    const inst = installationsById(mil);
    const names = (mc.installations || []).map((i) => inst.get(i)?.name).filter(Boolean);
    milHtml = `<div class="cv-dc-mil">
      <p><b>${esc(d.tierLabel)}</b>：${mc.armed_forces != null ? `${int(mc.armed_forces)} 名现役军人居民，占 16 岁及以上人口的 ${pct(mc.share, mc.share < 0.01 ? 2 : 1)}。` : "中国不公布设施级兵力，因此这里只标注机场位置，不填人数。"}</p>
      ${names.length ? `<p class="cv-dc-inst">${names.slice(0, 5).map((n) => `<span>${esc(n)}</span>`).join("")}${
        mc.installation_count > Math.min(5, names.length) ? `<small>另有 ${mc.installation_count - Math.min(5, names.length)} 处</small>` : ""}</p>` : ""}
    </div>`;
  }
  const caveat = c.caveat ? `<p class="cv-dc-cav">${esc(c.caveat)}</p>` : "";
  const title = d.militaryOnly ? `${esc(d.name)} · ${esc(d.tierLabel)}` : d.military ? `${esc(d.name)} · ${esc(d.tierLabel)}` : esc(d.name);
  return `<div class="cv-dc" style="--dc:${esc(d.color)}" title="${esc(c.description || "")}${esc(supTip)}">
    <div class="cv-dc-h"><span class="cv-dc-hex">${icon(d.icon, d.emoji, { size: 18 })}</span>
      <div class="cv-dc-t"><b>${title}</b><small>${esc(c.description || "")}</small></div>
      ${d.lq != null ? lqTag(d.lq, lb, `区位商：该县级单位在这些行业的就业占比为全国占比的 ${d.lq.toFixed(2)} 倍。${supTip}`) : ""}</div>
    ${facts.length ? `<div class="cv-dc-f">${facts.join("")}</div>` : ""}
    ${spec}${milHtml}${caveat}
  </div>`;
}

function topTable(row, ddata) {
  const top = row?.top || [];
  if (!top.length) return "";
  const max = Math.max(...top.map((t) => t.lq || 0), 1);
  return `<h4 class="cv-h4">最专业化的行业 <span class="muted">按区位商</span></h4>
  <div class="cv-top" role="table" aria-label="最专业化的行业">
    <div class="cv-top-r cv-top-hd" role="row"><span role="columnheader">行业</span><span role="columnheader">岗位</span><span role="columnheader">×全国</span><span role="columnheader">薪酬</span><span role="columnheader">1 年</span></div>
    ${top.map((t) => {
      const title = ddata.industries?.[t.naics]?.title || t.naics;
      const lb = !!t.lower_bound;
      return `<div class="cv-top-r" role="row" title="${esc(title)}${lb ? "。下限：该行业无法单独拆分。" : ""}">
        <span role="cell" class="cv-top-n">${esc(title)}<i style="width:${((Math.log(1 + (t.lq || 0)) / Math.log(1 + max)) * 100).toFixed(1)}%"></i></span>
        <span role="cell">${ge(lb)}${compact(t.emp)}</span>
        <span role="cell"><b>${t.lq != null ? `${ge(lb)}${t.lq.toFixed(1)}` : "–"}</b></span>
        <span role="cell">${money(t.avg_pay)}</span>
        <span role="cell" class="${t.oty_pct == null ? "" : t.oty_pct >= 0 ? "good" : "bad"}">${signed(t.oty_pct)}</span></div>`;
    }).join("")}
  </div>`;
}

/** The Districts section body. ddata: districts.json (undefined while loading, null when missing). */
export function districtsHtml(m, ddata, mil) {
  if (ddata === undefined) return `<p class="muted cv-note">正在加载街区数据…</p>`;
  if (!ddata) return `<p class="muted cv-note">街区数据不可用。</p>`;
  const id = m.city.id;
  const row = ddata.cities?.[id] || null;
  const list = cityDistricts(ddata, mil, id);
  const b = badgeOf(ddata, id);
  let lead;
  if (!row) {
    lead = `<p class="cv-lead">数据中没有 ${esc(m.city.name)} 的行业就业，因此它没有行业街区。</p>`;
  } else {
    const cnt = row.counties ? `，来自 ${row.counties[1]} 个县级单位中的 ${row.counties[0]} 个` : "";
    lead = `<p class="cv-lead">${b?.district ? `<b class="cv-type-l" style="--tc:${esc(b.color)}">${esc(b.label)}</b> · ${esc(b.text || "")}. ` : ""}${
      int(row.emp)} 个岗位被计入${esc(cnt)}${row.avg_pay != null ? `，平均薪酬 ${money(row.avg_pay)}（全国 ${money(ddata.national?.avg_pay)}）` : "；平均薪酬未公布"}。</p>`;
  }
  const cards = list.length
    ? `<div class="cv-dcs">${list.map((d) => districtCard(d, row, ddata, mil)).join("")}</div>`
    : row ? `<p class="muted cv-note">这里没有街区符合规则：该县级单位的就业分布与全国相似。</p>` : "";
  const milRule = mil?.rule && list.some((d) => d.military) ? `<p><b>营地区划</b>（military.json）：${esc(mil.rule)}</p>` : "";
  return `${lead}
    ${cards}
    ${topTable(row, ddata)}
    <div class="cv-schematic">
      <p><b>◆ 在地图上</b>，每个街区都以铭牌的形式立在城市附近的一个六边形上。位置是示意性的：它们表示该县级单位的专长，而非岗位实际所在的位置。</p>
    </div>
    <details class="cv-more cv-rule"><summary>街区的选取方式</summary>
      <p>${esc(ddata.rule?.text || "")}</p>${milRule}
      <p>行业就业直接来自第七次全国人口普查分县表的「按行业分组的人口」（十五岁及以上人口）；该表是 10% 住户抽样的长表，已按本县实际抽样率放大回全人口口径。因此街区表示的是就业结构的相对集中，而非逐家单位的台账。</p>
    </details>
    <p class="cv-note">${esc(ddata.vintage || "国家统计局公开数据与各县级单位统计公报")}。×N = 区位商（相对全国就业占比）；≥ = 下限（部分行业无法单独拆分）。${
      mil && list.some((d) => d.military) ? ` 营地区划：${esc(typeof mil.vintage === "object" ? [mil.vintage.installations, mil.vintage.personnel].filter(Boolean).join("；") : mil.vintage || "")}。` : ""}</p>`;
}
