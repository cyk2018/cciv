// The Almanac: what every number means and exactly where it comes from.
import { resolveTables } from "../terrain.js";
import { esc } from "../format.js";
import { parseHex, luminance } from "../color.js";
import { icon, glyph } from "./icon.js";

const COVER_ICON = { forest_deciduous: "l-forest", forest_evergreen: "l-forest", forest_mixed: "l-forest", cropland: "l-farmland", pasture: "l-farmland", urban: "l-developed" };
// Glyph colour that reads on a resource medallion (dark on light faces such as nuclear yellow or silver).
const inkOn = (hex) => {
  try { return /^#[0-9a-f]{6}$/i.test(hex || "") && luminance(parseHex(hex)) > 0.4 ? "#1c1710" : "#f8f0d8"; } catch { return "#f8f0d8"; }
};
const CATEGORY = { energy: "能源", mineral: "矿产", agri: "农业", trade: "交通与口岸", knowledge: "知识与文教" };
// The page keys stay in English (they are the ids used by app.pedia.open("Yields") and data-pedia="Sources");
// only the visible labels are localised.
const PAGE_LABEL = {
  "About this map": "关于本地图",
  Yields: "产出",
  States: "省份",
  Terrain: "地形",
  Lenses: "透镜",
  Resources: "资源",
  Sources: "数据来源",
};

export function initPedia(data) {
  const modal = document.getElementById("pedia");
  const card = modal.querySelector(".modal-card");
  const nav = document.getElementById("pedia-nav");
  const body = document.getElementById("pedia-body");
  const srcName = (id) => data.sources?.find((s) => s.id === id)?.title || id || "";
  let current = "About this map"; // the page on screen, so refresh() can redraw it
  let restoreFocus = null;

  const h2 = (ic, fb, text) => `<h2>${icon(ic, fb, { size: 24 })}<span>${esc(text)}</span></h2>`;

  const pages = {
    "About this map": () => `
      ${h2("pedia", "📖", "关于本地图")}
      <p>这就是真实的中国，被画成了一款策略游戏。地图与地形来自公开地理数据，人口与经济数字来自第七次全国人口普查、
      分县地区生产总值汇编与国家统计局分省年度数据；凡属推算的字段都在下文与<i>产出</i>一节中注明。
      数据来源列在<i>数据来源</i>一节中。</p>
      <h4>它是如何构建的</h4>
      <p>全国 ${data.world.states.length} 个省级行政区、${data.world.counties.length} 个县级单位经过投影
      （Albers 等积投影，标准纬线 25°、47°，中央经线 105°）后
      被切分为 ${data.world.grid.cols}×${data.world.grid.rows} 个六边形，每个六边形对角长 ${data.world.grid.radius * 2} 公里。
      每个六边形归属于其中心所在的省份与县级单位；地形取自每个六边形内部的高程采样点。</p>
      <p><b>城市</b>是 ${data.world.counties.length} 个县级单位及其政府驻地，按面积平均分布，使旗帜密度接近参考地图。
      一个县级单位的数字覆盖整个辖区，而不只是城区；面板中会同时给出所属省份，便于对照。</p>
      <h4>操作方式</h4>
      <p>拖动或使用方向键 / WASD 平移 · 滚轮、+/– 或双击缩放 · 点击城市或省份即可打开它 ·
      / 或 ⌘K 搜索 · L 循环切换透镜 · R 显示或隐藏资源 · ? 查看全部快捷键 · Esc 关闭。</p>
      <p>地址栏中始终保存着一个指向当前所看内容的链接（透镜、选中项与视野）；使用<i>分享</i>可以复制它，
      也可以下载一张图片。</p>`,
    Yields: () => `
      ${h2("y-production", "⚙️", "产出")}
      <p>把《文明》的各项产出映射到中国的真实指标上。基于就业的产出统计的是在某行业就业的<i>居民</i>
      （按居住地统计，而不是按工作地）。<b>财富即地区生产总值（GDP）</b>：一年的增加值，按当年价格计算。
      县级单位没有统一的公布年份：本数据中各县取最近一次可查的公布值，最早为 2014 年、最晚为 2025 年，
      因此每个县级单位的面板与城市视图都会标出自己的 GDP 年份，占比也按同一年的全国合计计算。</p>
      <table>${data.nation.yields.map((y) => `<tr><td class="ic" style="color:${esc(y.color)}">${glyph(y, 26)}</td><td><b style="color:${esc(y.color)}">${esc(y.label)}${y.key === "gold" ? " (GDP)" : ""}</b><br>${esc(y.description)}</td></tr>`).join("")}</table>
      <h4>生活配套与住房</h4>
      <p>就业人数直接来自第七次全国人口普查分县表的「按行业分组的人口」（十五岁及以上人口），按国家统计局
      的三次产业划分归并到 20 个行业。该表是 10% 住户抽样的长表，所以每个县的人数都按本县实际的抽样率
      （短表 15+ 人口 ÷ 长表抽样 15+ 人数）放大回全人口口径；这是有据可查的还原，不是另一次估计。
      租金、房价、失业率等字段在县级没有统一口径的公布值，一律留空，不用估计数填充。</p>
      <p>行业增加值以公布的三次产业增加值为骨架，再按全国行业结构拆分到 20 个行业；县级单位的拆分是
      <b>推算值</b>（面板中标注为「≈」），只用于展示结构，不应作为统计口径引用。</p>`,
    States: () => `
      ${h2("terrain", "🗺️", "省份")}
      <p>点击任何没有城市的陆地六边形即可打开它所属的省份。省份数字取自统计年鉴与统计公报中的省份级总量
      （${esc(data.nation.vintage)}${data.nation.gdp_vintage ? `；GDP 来自 ${esc(data.nation.gdp_vintage)}` : ""}），
      而不是其下属县级单位的加总，因此乡村地区同样计入。</p>
      <p><b>排名</b>（“#3 / ${data.world.states.length}”）比较的是地图上的 ${data.world.states.length} 个省级行政区；1 为最大。
      内蒙古、新疆、西藏等面积大而人口少的省级行政区在总量榜上靠后，但在人均或密度榜上会呈现完全不同的位置。</p>
      <p>县级单位与省份是两级统计口径：县级单位数据来自县级公报与年鉴，省份数据来自省份级公报。
      两者在加总时可能有少量出入，面板中会分别标注来源年份。</p>
      ${data.states ? "" : `<p class="muted">本数据版本中没有 states.json，因此省份面板只显示名称与城市。</p>`}`,
    Terrain: () => {
      const t = data.w?.tables || resolveTables(data.world.tables);
      const hasCover = Array.isArray(data.world.cover);
      const row = (x) => `<tr><td class="nm">${x.color ? `<span class="swatch" style="background:${esc(x.color)}"></span>` : ""}${
        COVER_ICON[x.key] ? icon(COVER_ICON[x.key], "", { size: 15 }) + " " : ""}<b>${esc(x.name)}</b></td><td>${esc(x.rule || "")}</td></tr>`;
      return `
      ${h2("terrain", "🗺️", "地形")}
      <p>每个六边形取其内部 SRTM 高程采样点（经 AWS terrarium 瓦片提供）的平均值。地貌起伏来自这些采样点的平均高程与粗糙度
      （标准差）；明暗阴影来自与相邻六边形之间的高程差，光源在西北方向。</p>
      <h4>${icon("l-forest", "🌲", { size: 16 })} 地表覆盖</h4>
      ${hasCover
        ? `<p>每个六边形的基础颜色是其占主导的地表覆盖类别（MODIS IGBP，2024 年），即其内部陆地采样点中占比最大的那一类。
           旁边的小符号显示其混合构成：树木按森林占比缩放，农田、芦苇、灌木与草丛分别标示耕地、
           湿地、灌丛与草地。</p>
           <table>${t.cover.filter((x) => x.id > 0).map(row).join("")}</table>`
        : `<p class="muted">本数据版本尚无地表覆盖图层；陆地以高程着色。</p>`}
      <h4>地貌</h4>
      <table>${t.relief.map(row).join("")}</table>
      <h4>${icon("r-hydro", "💧", { size: 16 })} 水域</h4>
      <table>${t.water.filter((x) => x.id > 0).map(row).join("")}</table>
      <h4>省界之外</h4>
      <p class="muted">境外陆地以淡淡的雾色绘制：
      仅作背景参照，不作详细绘制。青藏高原在图上表现为开阔的草甸与缓丘，而不是连绵雪峰；
      只有海拔足够高的少数山峰才带雪。</p>`;
    },
    Lenses: () => `
      ${h2("layers", "▤", "透镜")}
      <p>透镜用单一指标为地图重新着色，数据由县级单位级数据构建（${esc(data.lenses.vintage)}）。每个六边形按约
      2.5 公里的网格采样。若一个县级单位覆盖其中若干点，就假定它覆盖该六边形相应的比例。没有被任何采样点命中的
      高密度小辖区会被归入包含其中心点的那个六边形。县级总量按其占有的格子数平均分摊到格子上。</p>
      <p>图例会显示每个数值上落有多少个六边形。在图例上悬停或拖动，即可在地图上只显示该范围。</p>
      ${(data.lenses.groups || [{ id: null, name: "" }]).map((g) => {
        const ls = data.lenses.lenses.filter((l) => !g.id || l.group === g.id);
        if (!ls.length) return "";
        return `${g.name ? `<h3 class="grp">${icon(`g-${g.id}`, "", { size: 16 })} ${esc(g.name)}</h3>` : ""}${ls.map((l) => `
          <div class="lens-entry"><div class="le-ic">${glyph(l, 26)}</div><div>
          <h4>${esc(l.name)}</h4><p>${esc(l.description)}<br>
          <i class="le-ramp" style="background:linear-gradient(90deg, ${(l.ramp || []).map(esc).join(",")})"></i>
          <span class="muted">量程：${esc(l.scale)}，${l.domain[0].toLocaleString()}–${l.domain[1].toLocaleString()} ${esc(l.unit)}${
            l.higher_is === "good" ? " · 越高越好" : l.higher_is === "bad" ? " · 越高越差" : ""}${l.source ? " · " + esc(srcName(l.source)) : ""}</span></p></div></div>`).join("")}`;
      }).join("")}`,
    Resources: () => {
      const r = data.resources;
      if (!r?.types?.length) return `${h2("resources", "⛏️", "资源")}<p class="muted">本数据版本没有资源图层。</p>`;
      const count = new Map();
      for (const it of r.items || []) count.set(it.type, (count.get(it.type) || 0) + 1);
      const cats = [...new Set(r.types.map((t) => t.category || "other"))];
      return `
      ${h2("resources", "⛏️", "资源")}
      <p>资源会在其所在的六边形上标出中国规模较大的发电厂与工业用地。
      只显示有意义的地点：每种类型的规模门槛都写在它的说明里。缩小地图时，一个六边形只显示排名最高的资源；
      放大后可以看到更多。按 <b>R</b> 可显示或隐藏它们。</p>
      ${cats.map((c) => `<h4>${esc(CATEGORY[c] || c)}</h4><table class="res-table">
        <tr><th></th><th>类型</th><th>统计口径</th><th>地点数</th></tr>
        ${r.types.filter((t) => (t.category || "other") === c).map((t) => `<tr>
          <td class="ic"><span class="res-ic" style="background:${esc(t.color || "#24384f")};color:${inkOn(t.color)}">${glyph(t, 20)}</span></td>
          <td class="nm"><b>${esc(t.name)}</b>${t.unit ? `<br><span class="muted">数值单位：${esc(t.unit)}</span>` : ""}</td>
          <td>${esc(t.description || "")}<br><span class="muted">数据来源：${esc(srcName(t.source))}</span></td>
          <td class="num">${count.get(t.id) || 0}</td></tr>`).join("")}</table>`).join("")}`;
    },
    Sources: () => `
      ${h2("pedia", "📖", "数据来源")}
      ${data.sources?.length ? "" : `<p class="muted">正在载入数据来源…</p>`}
      ${data.sources.map((s) => `
        <h4>${esc(s.title)}</h4>
        <p>${esc(s.description)}<br>
        <span class="muted">${esc(s.publisher)} · ${esc(s.license)}${s.vintage ? " · " + esc(s.vintage) : ""}${
          s.homepage ? ` · <a href="${esc(s.homepage)}" target="_blank" rel="noopener">主页</a>` : ""}</span></p>
        <table>${(s.files || []).map((f) => `<tr><td><code>${esc(f.url)}</code></td><td class="muted" style="white-space:nowrap">${esc((f.retrieved || "").slice(0, 10))}<br>${((f.bytes || 0) / 1e6).toFixed(1)} MB</td></tr>`).join("")}</table>`).join("")}`,
  };

  const show = (name) => {
    if (!pages[name]) name = "About this map";
    current = name;
    body.innerHTML = pages[name]();
    body.scrollTop = 0;
    nav.querySelectorAll("button").forEach((b) => {
      const on = b.dataset.page === name;
      b.classList.toggle("active", on);
      b.setAttribute("aria-current", on ? "page" : "false");
    });
  };
  nav.innerHTML = `<div class="hd">年鉴</div>` + Object.keys(pages).map((p) => `<button data-page="${esc(p)}">${esc(PAGE_LABEL[p] || p)}</button>`).join("");
  nav.onclick = (e) => {
    const b = e.target.closest("button[data-page]");
    if (b) show(b.dataset.page);
  };
  const close = () => {
    if (modal.hidden) return;
    modal.hidden = true;
    if (restoreFocus && document.contains(restoreFocus)) restoreFocus.focus();
    restoreFocus = null;
  };
  modal.onclick = (e) => {
    if (e.target === modal || e.target.closest("[data-close]")) close();
  };
  // Keep Tab inside the dialog.
  modal.addEventListener("keydown", (e) => {
    if (e.key !== "Tab") return;
    const f = [...card.querySelectorAll("button, a[href], [tabindex]:not([tabindex='-1'])")].filter((x) => x.offsetParent);
    if (!f.length) return;
    const first = f[0], last = f[f.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  });

  return {
    open(page = "About this map") {
      if (modal.hidden) restoreFocus = document.activeElement;
      show(page);
      modal.hidden = false;
      (nav.querySelector("button.active") || card.querySelector("[data-close]"))?.focus();
    },
    close,
    // Re-draw the open page: the bibliography arrives in the background, after the first frame.
    refresh() {
      if (modal.hidden) return;
      show(current);
    },
    get isOpen() {
      return !modal.hidden;
    },
  };
}
