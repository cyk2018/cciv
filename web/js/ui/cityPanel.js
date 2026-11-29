import { css } from "../color.js";
import { esc } from "../format.js";
import { isCapital, stateIndexByKey } from "../world.js";
import { yieldGrid, amenities, industries, gdpRow, popLine, growthSpan, showPanel, hidePanel } from "./infoPanel.js";

/**
 * ctx: {w, nation, onClose, onPedia, onState(stateIndex)}
 */
export function openCityPanel(city, ctx) {
  const { w, nation } = ctx;
  const n = nation.nation;
  const owner = city.cell != null ? w.raw.owner[city.cell] : -1;
  const col = css(w.stateColor[owner] || [190, 190, 190]);

  // The city's states as links to their state panels.
  const states = (city.states || [])
    .map((key) => ({ key, i: stateIndexByKey(w, key) }))
    .map(({ key, i }) => (i >= 0 && ctx.onState
      ? `<button class="chip" data-state="${i}" title="打开 ${esc(w.raw.states[i].name)}">${esc(w.raw.states[i].abbr || key)}</button>`
      : `<span class="chip">${esc(key)}</span>`))
    .join("");

  const growth = growthSpan(city, n);

  showPanel({
    kind: "city",
    stripe: col,
    title: city.name,
    titleHtml: `${isCapital(city) ? `<span class="cap" title="省会">★</span> ` : ""}${esc(city.name)}`,
    sub: `${esc(city.full || "")}${states ? `<div class="chips">${states}</div>` : ""}`,
    headExtra: popLine(city, growth),
    sections: [
      { title: "产出", html: `<div class="yield-grid">${yieldGrid(nation, city.yields)}</div>` },
      { title: "城镇化与人均产出", html: amenities(city, n) + gdpRow(city) },
      { title: "行业 · 居民就业所在", html: industries(city, nation) },
    ],
    foot: `数据来源：${esc(nation.vintage)}${city.gdp_year ? `；GDP：本县级单位 ${city.gdp_year} 年、全国 ${nation.nation?.gdp_year || "—"} 年，均为当年价格` : "；本县级单位未公布 GDP"}；行业就业取自七普分县表。
      绿色 ×N = 该行业的就业占比是全国占比的 N 倍。`,
    onClose: ctx.onClose,
    onPedia: ctx.onPedia,
    wire(panel) {
      panel.querySelectorAll("[data-state]").forEach((b) => (b.onclick = () => ctx.onState(+b.dataset.state)));
    },
  });
}

export const closeCityPanel = hidePanel;
