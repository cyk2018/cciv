// The advisors' data model: three "levels" (prefectures, county-level cities, county divisions) of rows with typed fields, plus the links
// between rows and the hex map (row → highlight, cell → row). Built once from app.data (counties.json optional).
//
//   level = {id, label, noun, rows: [row], fields: [field], field(key), value(row, key),
//            highlight(rows, opts) → app.state.highlight, rowAtCell(cell) → row | null, focus(row), byKey: Map}
//   row   = {key, name, sub, level, ref, v: {fieldKey: value}}
//   field = {key, label, format, unit, higher_is, source, description, lens?, group, derived?}
import { fin, ratio } from "./util.js";
import { frameBox } from "./frame.js";

const COUNTY_LENS = {
  density: "density", income: "income", home_value: "home", poverty: "poverty", median_age: "age", foreign_born: "foreign_born",
  bachelors: "bachelors", broadband: "broadband", commute: "commute", homeownership: "homeownership", uninsured: "uninsured",
  forest: "forest", developed: "developed",
  // county lenses: columns that exist in counties.json only (land cover, grain); the rest stay null
  faith: "faith", faith_tradition: "faith_tradition", amenities: "amenities", disasters: "disasters", veterans_pct: "veterans",
};
// County measures we can roll up to states and metros as population-weighted means.
const ROLLUP = ["density", "poverty", "median_age", "foreign_born", "bachelors", "broadband", "commute", "homeownership", "uninsured", "faith", "amenities"];
// Rolled-up means that only approximate the area's true value (a median, a mean of rates or of an index).
const APPROX = new Set(["median_age", "commute", "faith", "amenities"]);
// County counts summed to states and metros, with their share recomputed from the implied denominators
// (count ÷ share = the county's base population), so the area's share is exact, not a mean of county shares.
const SUMS = [["veterans", "veterans_pct"], ["armed_forces", "armed_forces_pct"]];
const LAND_KEYS = ["forest", "crop", "pasture", "grass", "shrub", "wetland", "developed"];
export const LAND_LABEL = {
  forest: "森林", crop: "耕地", pasture: "牧场与干草", grass: "草地", shrub: "灌丛与荒漠", wetland: "湿地", developed: "建设用地",
};
export const LAND_COLOR = {
  forest: "#3f7a3a", crop: "#d2c457", pasture: "#93b852", grass: "#b9b06a", shrub: "#c9a874", wetland: "#4f9a86", developed: "#9a8f9e",
};
export { LAND_KEYS };

export function buildData(app) {
  const { cities = [], states = [], nation = {}, counties, resources, sources = [] } = app.data;
  const w = app.w;
  const grid = w.grid;
  const owner = w.raw.owner;
  const countyOf = w.raw.county || [];
  const n = grid.size;

  // --- cell indexes ---------------------------------------------------------------------------------------------
  const stateCells = new Map();
  const countyCells = new Map();
  for (let i = 0; i < n; i++) {
    const o = owner[i];
    if (!(o >= 0)) continue;
    if (!stateCells.has(o)) stateCells.set(o, []);
    stateCells.get(o).push(i);
    const c = countyOf[i];
    if (c >= 0) {
      if (!countyCells.has(c)) countyCells.set(c, []);
      countyCells.get(c).push(i);
    }
  }
  // cell → metro: footprints, smaller metros first so a bigger metro's majority wins; then every city's own cell.
  const cellMetro = new Map();
  for (let k = cities.length - 1; k >= 0; k--) for (const cell of cities[k].footprint || []) cellMetro.set(cell, cities[k]);
  for (const c of cities) if (c.cell != null) cellMetro.set(c.cell, c);

  const srcTitle = new Map(sources.map((s) => [s.id, s]));
  const nat = nation.nation || {};
  const vintage = nation.vintage || "国家统计局公开数据";
  const countyVintage = counties?.vintage || "第七次全国人口普查与分县地区生产总值汇编";

  // --- fields ---------------------------------------------------------------------------------------------------
  const F = (key, label, format, o = {}) => ({ key, label, format, unit: o.unit || null, higher_is: o.higher_is || "neutral", source: o.source || "", description: o.description || "", lens: o.lens || null, group: o.group || "经济", derived: !!o.derived });
  const econFields = (src) => [
    F("population", "人口", "int", { unit: "人", source: src, group: "人口", description: `常住人口（${vintage}）。`, lens: "density" }),
    F("growth", "增长", "signed", { unit: "人口变化", higher_is: "neutral", source: "census_county_2020", group: "人口", description: `${(nat.growth_years || []).join("–")} 期间的人口变化（六普与七普，同一行政边界）。` }),
    F("gdp", "GDP", "money", { unit: "元／年", source: "county_gdp", description: `按当年价格计算的地区生产总值（分县地区生产总值汇编）。县级单位各自取最近一次可查的公布值，年份从 2014 到 2025 年不等；全国口径为 ${nation.gdp_vintage || "分省地区生产总值"}。` }),
    F("gdp_pc", "人均 GDP", "usd", { unit: "元／人", higher_is: "good", source: "county_gdp", description: "地区生产总值 ÷ 常住人口。" }),
    F("median_income", "收入", "usd", { unit: "城镇居民人均可支配收入", higher_is: "good", source: src, group: "繁荣", description: `城镇居民人均可支配收入（${vintage}，省份一级）。县级单位一级不公布，留空。`, lens: "income" }),
    F("median_rent", "租金", "usd", { unit: "月租金中位数", source: src, group: "繁荣", description: `每月租金中位数（${vintage}）。中国公开数据中没有这一项，留空。` }),
    F("home_value", "房价", "usd", { unit: "住房单价", source: src, group: "繁荣", description: `住房价格（${vintage}）。中国公开数据中没有县级单位一级的统一口径，留空。`, lens: "home" }),
    F("affordability", "房价 ÷ 收入", "ratio", { unit: "相当于几年收入", higher_is: "bad", group: "繁荣", description: "房价 ÷ 居民人均可支配收入。缺少任一项时留空。", derived: true }),
    F("rent_burden", "租金 ÷ 收入", "pct", { unit: "年租金 ÷ 年收入", higher_is: "bad", source: src, group: "繁荣", description: "月租金 × 12 ÷ 年收入。中国公开数据中没有这一项，留空。" }),
    F("unemployment", "失业率", "pct", { unit: "城镇登记失业率", higher_is: "bad", source: src, group: "繁荣", description: `城镇登记失业率（${vintage}）。县级单位一级不公布，留空。` }),
    F("urban_rate", "城镇化率", "pct", { unit: "城镇常住人口占比", higher_is: "good", source: "census_county_2020", group: "人口", description: `城镇常住人口占常住人口的比重（${vintage}）。`, lens: "urban_rate" }),
    F("employed", "就业人口", "int", { unit: "就业人员数", source: src, description: `年末就业人员数（${vintage}）。` }),
    ...(nation.yields || []).filter((y) => y.unit !== "usd").map((y) => F(`y_${y.key}`, `${y.label}从业人员`, "int", { unit: "从业人员", source: src, group: "产出", description: y.description })),
  ];
  const rollupFields = () => counties ? [...ROLLUP.map((k) => {
    const f = counties.fields.find((x) => x.key === k);
    if (!f) return null;
    const approx = APPROX.has(k);
    return F(k, f.label + (approx ? " ≈" : ""), f.format, {
      unit: f.unit, higher_is: f.higher_is, source: f.source || "census_county_2020", group: groupOf(k), lens: COUNTY_LENS[k],
      description: k === "density" ? `人口 ÷ 土地面积，按所属县级单位汇总（${countyVintage}）。`
        : `${f.description} 由各县按人口加权平均汇总${approx ? "（属于近似值：并非该地区自身的数据）" : ""}${f.source === "census_county_2020" || !f.source ? `（${countyVintage}）` : ""}。`,
      derived: true,
    });
  }), ...SUMS.flatMap(([n, p]) => {
    const fn = counties.fields.find((x) => x.key === n), fp = counties.fields.find((x) => x.key === p);
    if (!fn || !fp) return [];
    return [
      F(n, fn.label, fn.format, { unit: fn.unit, source: fn.source, group: groupOf(n), description: `${fn.description} 按所属县级单位求和（${countyVintage}）。`, derived: true }),
      F(p, fp.label, fp.format, { unit: fp.unit, source: fp.source, group: groupOf(p), lens: COUNTY_LENS[p], description: `${fp.description} 各县级单位的数量之和 ÷ 其基数人口之和（${countyVintage}）。`, derived: true }),
    ];
  })].filter(Boolean) : [];

  // --- roll-ups from counties -------------------------------------------------------------------------------------
  const roll = { states: new Map(), metros: new Map() };
  const cRows = [];
  if (counties) {
    const col = Object.fromEntries(counties.columns.map((k, j) => [k, j]));
    counties.rows.forEach((r, i) => cRows.push({ r, i }));
    const add = (map, key, r) => {
      if (key == null) return;
      let a = map.get(key);
      if (!a) map.set(key, (a = { pop: 0, land: 0, s: {}, wt: {}, n: {}, d: {}, dn: {}, dp: {}, zp: {} }));
      const pop = r[col.population];
      if (fin(pop)) a.pop += pop;
      if (fin(r[col.land_km2])) a.land += r[col.land_km2];
      for (const k of ROLLUP) {
        if (k === "density") continue;
        const v = r[col[k]];
        if (fin(v) && fin(pop) && pop > 0) {
          a.s[k] = (a.s[k] || 0) + v * pop;
          a.wt[k] = (a.wt[k] || 0) + pop;
        }
      }
      for (const [n, p] of SUMS) {
        if (col[n] == null) continue;
        const c = r[col[n]], s = col[p] != null ? r[col[p]] : null;
        if (!fin(c)) continue;
        a.n[n] = (a.n[n] || 0) + c;
        // A county with a zero count (share 0) has no implied base: it is estimated from its population at the
        // base-to-population ratio of the other counties (if every county is zero the share stays null, not 0).
        if (fin(s) && s > 0) {
          a.d[n] = (a.d[n] || 0) + c / s;
          a.dn[n] = (a.dn[n] || 0) + c;
          if (fin(pop)) a.dp[n] = (a.dp[n] || 0) + pop;
        } else if (c === 0 && fin(pop)) a.zp[n] = (a.zp[n] || 0) + pop;
      }
    };
    for (const { r } of cRows) {
      add(roll.states, r[col.state], r);
      add(roll.metros, r[col.metro], r);
    }
  }
  const rolled = (map, key) => {
    const a = map.get(key);
    const out = {};
    if (!a) return out;
    out.density = a.land > 0 ? a.pop / a.land : null;
    out.land_km2 = a.land || null;
    for (const k of ROLLUP) if (k !== "density") out[k] = a.wt[k] ? a.s[k] / a.wt[k] : null;
    for (const [n, p] of SUMS) {
      out[n] = a.n[n] ?? null;
      const zeroBase = a.zp[n] && a.dp[n] ? (a.zp[n] * a.d[n]) / a.dp[n] : 0;
      out[p] = a.d[n] > 0 ? a.dn[n] / (a.d[n] + zeroBase) : null;
    }
    return out;
  };

  const econValues = (o) => ({
    population: o.population ?? null,
    growth: o.growth ?? null,
    gdp: o.gdp ?? o.yields?.gold ?? null,
    gdp_pc: ratio(o.gdp ?? o.yields?.gold, o.population),
    median_income: o.median_income ?? null,
    median_rent: o.median_rent ?? null,
    home_value: o.home_value ?? null,
    affordability: ratio(o.home_value, o.median_income),
    rent_burden: o.rent_burden ?? null,
    unemployment: o.unemployment ?? null,
    urban_rate: o.urban_rate ?? null,
    employed: o.employed ?? null,
    ...Object.fromEntries((nation.yields || []).filter((y) => y.unit !== "usd").map((y) => [`y_${y.key}`, o.yields?.[y.key] ?? null])),
  });

  // --- resources by place ---------------------------------------------------------------------------------------
  const items = resources?.items || [];
  const typeById = new Map((resources?.types || []).map((t) => [t.id, t]));
  const mwByMetro = new Map();
  items.forEach((it) => {
    if (typeById.get(it.type)?.unit !== "MW" || !fin(it.value) || !it.cbsa) return;
    mwByMetro.set(it.cbsa, (mwByMetro.get(it.cbsa) || 0) + it.value);
  });

  // --- states ---------------------------------------------------------------------------------------------------
  const stateRows = (Array.isArray(states) ? states : []).map((s, idx) => ({
    key: s.abbr, name: s.name, sub: s.abbr, level: "states", ref: idx,
    v: {
      name: s.name, abbr: s.abbr, ...econValues(s), ...rolled(roll.states, s.abbr),
      ...Object.fromEntries(LAND_KEYS.map((k) => [`land_${k}`, s.land?.[k] ?? null])),
      universities: s.higher_edu_students ?? null,
      rd_expenditure: s.rd_expenditure_yi ?? null,
      edu_expenditure: s.edu_expenditure_yi ?? null,
      energy_mw: s.energy ? s.energy.total : null,
    },
  }));
  const landFields = LAND_KEYS.map((k) => F(`land_${k}`, LAND_LABEL[k], "pct", { unit: "土地占比", source: "gibs_landcover_cn", group: "土地", description: `土地中${LAND_LABEL[k]}的占比（MODIS 2024 土地覆盖，取该地区各六边形的平均值）。`, lens: k === "forest" ? "forest" : k === "developed" ? "developed" : null }));
  const energyField = F("energy_mw", "已标注电站", "mw", { unit: "已标注电站装机（MW）", source: "power_plants_cn", group: "能源", description: "作为资源标注的电站装机容量（每类只收录超过其规模门槛的电站）：并不等于全国总装机。" });
  const states_ = makeLevel({
    id: "states", label: "省份", noun: "省份",
    rows: stateRows,
    fields: [F("name", "省份", "text", { group: "名称" }), ...econFields("county_gdp"), ...rollupFields(), F("land_km2", "土地面积", "km2", { unit: "km²", source: "datav_boundaries_cn", group: "土地", derived: true }), ...landFields, energyField],
    highlight: (rows) => ({ states: new Set(rows.map((r) => r.ref)) }),
    rowAtCell: (cell, byKey) => (owner[cell] >= 0 ? stateRows[owner[cell]] || null : null),
    focus: (row) => app.selectState(row.ref, { fly: true }),
    cellsOf: (row) => stateCells.get(row.ref) || [],
  });

  // --- metros ---------------------------------------------------------------------------------------------------
  const metroRows = cities.map((c) => ({
    key: c.id, name: c.name, sub: (c.states || []).join("–"), level: "metros", ref: c,
    v: {
      name: c.name, states: (c.states || []).join("–"), kind: "县级单位",
      ...econValues(c), ...rolled(roll.metros, c.id), energy_mw: mwByMetro.get(c.id) ?? 0,
    },
  }));
  const metroByCity = new Map(metroRows.map((r) => [r.ref, r]));
  const metros = makeLevel({
    id: "metros", label: "县级单位", noun: "县级单位",
    rows: metroRows,
    fields: [F("name", "县级单位", "text", { group: "名称" }), F("states", "所属省份", "text", { group: "名称" }), F("kind", "类型", "text", { group: "名称", description: "地图上每个县级单位都是一个县（市、区）级行政单元。" }), ...econFields("county_gdp"), ...rollupFields(), F("land_km2", "土地面积", "km2", { unit: "km²", source: "datav_boundaries_cn", group: "土地", derived: true }), energyField],
    highlight: (rows, o = {}) => {
      const cells = new Set();
      for (const r of rows) for (const c of r.ref.footprint || [r.ref.cell]) cells.add(c);
      return { cells, cities: rows.length <= (o.ringMax ?? 30) ? new Set(rows.map((r) => r.key)) : undefined };
    },
    rowAtCell: (cell) => { const c = cellMetro.get(cell); return c ? metroByCity.get(c) : null; },
    focus: (row) => app.selectCity(row.ref, { fly: true }),
    cellsOf: (row) => row.ref.footprint || [row.ref.cell],
  });

  // --- counties ---------------------------------------------------------------------------------------------------
  let counties_ = null;
  if (counties) {
    const cols = counties.columns;
    const cityName = new Map(cities.map((c) => [c.id, c.name]));
    // counties.json carries the faith_tradition category id; tables and filters read better with its name.
    const tradName = new Map((app.lensById?.get("faith_tradition")?.categories || []).map((c) => [c.id, c.name]));
    const countyRows = cRows.map(({ r, i }) => {
      const v = {};
      cols.forEach((k, j) => (v[k] = r[j]));
      v.metro = v.metro ? cityName.get(v.metro) || null : null;
      if (v.faith_tradition != null) v.faith_tradition = tradName.get(v.faith_tradition) || v.faith_tradition;
      return { key: v.geoid, name: shortCounty(v.name), full: v.name, sub: v.state, level: "counties", ref: i, v };
    });
    // counties.json rows follow world.json counties; map by geoid anyway in case they ever diverge.
    const worldIdx = new Map((w.raw.counties || []).map((c, k) => [c.geoid, k]));
    for (const row of countyRows) row.ref = worldIdx.get(row.key) ?? row.ref;
    const rowByWorld = new Map(countyRows.map((r) => [r.ref, r]));
    // Counties smaller than a hex own no cell: counties.json `cell` (the hex nearest the county's centre) stands in.
    const cellsOfRow = (r) => countyCells.get(r.ref) || (Number.isInteger(r.v.cell) ? [r.v.cell] : []);
    const fields = counties.fields.filter((f) => f.key !== "cbsa" && f.key !== "geoid" && f.key !== "cell" && !String(f.key).includes("SECRET")).map((f) => ({
      ...F(f.key, f.key === "name" ? "县级单位" : f.label, f.format, { unit: f.unit, higher_is: f.higher_is, source: f.source, description: f.description, lens: COUNTY_LENS[f.key], group: groupOf(f.key) }),
    }));
    fields.splice(2, 0, F("metro", "县级单位", "text", { group: "名称", description: "该县级单位在地图上对应的城市条目。" }));
    counties_ = makeLevel({
      id: "counties", label: "县级区划", noun: "县级区划",
      rows: countyRows, fields,
      highlight: (rows) => {
        const cells = new Set();
        for (const r of rows) for (const c of cellsOfRow(r)) cells.add(c);
        return { cells };
      },
      rowAtCell: (cell) => (countyOf[cell] >= 0 ? rowByWorld.get(countyOf[cell]) || null : null),
      focus: (row) => {
        let cells = cellsOfRow(row);
        // A county smaller than a hex owns no cell: frame its city instead, or open its prefecture.
        if (!cells.length && row.v.cbsa) cells = cities.find((c) => c.id === row.v.cbsa)?.footprint || [];
        if (!cells.length) return app.selectState(row.v.state, { fly: true });
        let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
        for (const c of cells) {
          const x = grid.cx(c), y = grid.cy(c);
          x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y);
        }
        const R = grid.R * 6;
        frameBox(app, { x0: x0 - R, y0: y0 - R, x1: x1 + R, y1: y1 + R }, { pad: 24, maxScale: 2.4 });
      },
      cellsOf: (row) => cellsOfRow(row),
    });
  }

  const countiesOffMap = counties_ ? counties_.rows.filter((r) => !counties_.cellsOf(r).length).length : 0; // no hex, not even a stand-in
  return {
    app, nation, nat, vintage, countyVintage, countiesOffMap,
    levels: { states: states_, metros, counties: counties_ },
    stateCells, countyCells, cellMetro, metroByCity,
    items, typeById,
    source: (id) => srcTitle.get(id) || null,
  };
}

/** Chinese county names carry their suffix already (锦江区, 双流区, 峨眉山市); keep them as published. */
export function shortCounty(name) {
  return String(name || "");
}

function groupOf(k) {
  if (["population", "density", "median_age", "foreign_born", "growth", "urban_rate"].includes(k)) return "人口";
  if (["income", "home_value", "poverty", "homeownership", "uninsured"].includes(k)) return "繁荣";
  if (["bachelors", "broadband", "universities"].includes(k)) return "知识";
  if (["commute"].includes(k)) return "日常生活";
  if (["forest", "crop", "pasture", "developed", "land_km2"].includes(k)) return "土地";
  if (["name", "state", "metro"].includes(k)) return "名称";
  if (["faith", "faith_tradition"].includes(k)) return "信仰";
  if (["amenities", "mhlth", "loneliness"].includes(k)) return "福祉";
  if (["disasters"].includes(k)) return "灾害";
  if (["veterans", "veterans_pct", "armed_forces", "armed_forces_pct"].includes(k)) return "军事";
  return "其他";
}

function makeLevel(def) {
  const fieldByKey = new Map(def.fields.map((f) => [f.key, f]));
  const byKey = new Map(def.rows.map((r) => [r.key, r]));
  return {
    ...def,
    byKey,
    field: (k) => fieldByKey.get(k) || null,
    value: (row, k) => row.v[k] ?? null,
    numericFields: () => def.fields.filter((f) => f.format !== "text"),
    /** Add fields after the fact (optional files that load on demand); a key already present is skipped. */
    addFields(list) {
      for (const f of list) {
        if (fieldByKey.has(f.key)) continue;
        def.fields.push(f);
        fieldByKey.set(f.key, f);
      }
    },
  };
}

// --- fields from files that load on demand ------------------------------------------------------------------------
// extendData(data, names) loads the named files (military, districts, citizens) through app.loadData and adds their
// columns to the levels once per data model. Missing files (null) add nothing. Returns the loaded files by name.
const F4 = (key, label, format, o = {}) => ({ key, label, format, unit: o.unit || null, higher_is: o.higher_is || "neutral", source: o.source || "", description: o.description || "", lens: o.lens || null, group: o.group || "其他", derived: !!o.derived });

export async function extendData(data, names) {
  const app = data.app;
  const files = Object.fromEntries(await Promise.all(names.map(async (n) => [n, await app.loadData(n).catch(() => null)])));
  data.extended ??= new Set();
  for (const n of names) {
    if (data.extended.has(n) || !files[n]) continue;
    data.extended.add(n);
    try {
      if (n === "military") extendMilitary(data, files[n]);
      if (n === "districts") extendDistricts(data, files[n]);
      if (n === "citizens") extendCitizens(data, files[n]);
    } catch (err) {
      console.error(`advisors: could not add the ${n} columns`, err);
    }
  }
  return files;
}

function extendMilitary(data, mil) {
  const { states, metros } = data.levels;
  const v = mil.vintage || {};
  const instBy = (k) => {
    const m = new Map();
    for (const it of mil.installations || []) if (it[k]) m.set(it[k], (m.get(it[k]) || 0) + 1);
    return m;
  };
  const byState = instBy("state"), byMetro = instBy("cbsa");
  const src = { installations: "osm_features_cn", personnel: "cciv" };
  states.addFields([
    F4("mil_active", "现役军人", "int", { unit: "人", source: src.personnel, group: "军事", description: "中国不公布按省份的设施级兵力，留空。" }),
    F4("mil_guard_reserve", "预备役与民兵", "int", { unit: "人", source: src.personnel, group: "军事", description: "未公布，留空。" }),
    F4("mil_civilian", "军工与文职人员", "int", { unit: "人", source: src.personnel, group: "军事", description: "未公布，留空。" }),
    F4("def_spending", "国防相关支出", "money", { unit: "元／年", source: src.personnel, group: "军事", description: "中国不公布按省份的国防支出，留空。" }),
    F4("def_per_resident", "人均国防支出", "usd", { unit: "元／人", source: src.personnel, group: "军事", description: "未公布，留空。" }),
    F4("def_pct_gdp", "国防支出占 GDP 比重", "pct", { unit: "占本省份 GDP", source: src.personnel, group: "军事", description: "未公布，留空。" }),
    F4("installations", "军用机场与设施", "int", { unit: "处", source: src.installations, group: "军事", description: `公开资料能定位的军用机场与场站（${v.installations || "OurAirports 与公开资料"}），按所在省份统计。` }),
  ]);
  for (const r of states.rows) {
    Object.assign(r.v, {
      mil_active: null, mil_guard_reserve: null, mil_civilian: null,
      def_spending: null, def_per_resident: null, def_pct_gdp: null,
      installations: byState.get(r.key) ?? 0,
    });
  }
  metros.addFields([
    F4("encampment", "驻军地", "text", { source: src.installations, group: "军事", description: `县级单位内有公开军用机场时标注级别，否则留空。${mil.rules?.encampment || mil.rule || ""}` }),
    F4("installations", "军用机场与设施", "int", { unit: "处", source: src.installations, group: "军事", description: "坐标落在该县级单位范围内的军用机场与场站。规模之间不可比。" }),
  ]);
  for (const r of metros.rows) {
    const c = mil.cities?.[r.key];
    r.v.encampment = c ? (c.tier === "fortress" ? "要塞" : c.tier === "major" ? "大型基地" : "驻军地") : null;
    r.v.installations = byMetro.get(r.key) || 0;
  }
}

function extendDistricts(data, d) {
  const { metros, counties } = data.levels;
  const cat = new Map((d.catalog || []).map((c) => [c.id, c]));
  const vint = d.vintage || "国家统计局公开数据与各县级单位统计公报";
  const lb = (x) => (x?.lower_bound ? "（至少）" : "");
  metros.addFields([
    F4("city_type", "城市类型", "text", { source: "county_gdp", group: "街区", description: `该城市的徽记：以其最强的街区命名，当某一行业组明显突出时才会出现（${vint}）。留空表示没有街区达标（经济结构多元）。` }),
    F4("districts", "街区", "text", { source: "county_gdp", group: "街区", description: `该县级单位达标的街区，按实力排序。${d.rule?.text || ""}` }),
    F4("n_districts", "街区数量", "int", { source: "county_gdp", group: "街区", description: "有多少个街区符合规则（最多 5 个）。" }),
    F4("qcew_jobs", "就业岗位", "int", { unit: "个岗位（七普分行业人数）", source: "census_county_2020", group: "街区", description: `县级单位的十五岁及以上就业人口，按 19 个行业门类分列（${vint}）。` }),
    F4("qcew_pay", "平均薪酬", "usd", { unit: "元／岗位／年", source: "county_gdp", group: "街区", description: "中国不公布县级单位一级的分行业平均薪酬，留空。" }),
    F4("top_industry", "最具专业化特色的行业", "text", { source: "county_gdp", group: "街区", description: "在本项目获取的细分行业中，区位商最高且岗位数不少于 1,000 的行业。" }),
    F4("top_lq", "其区位商", "lq", { unit: "倍于全国就业占比", source: "county_gdp", group: "街区", description: "最具特色行业的区位商：该行业占本县级单位就业的比重 ÷ 其占全国就业的比重。" }),
  ]);
  for (const r of metros.rows) {
    const c = d.cities?.[r.key];
    const top = c?.top?.[0];
    Object.assign(r.v, {
      city_type: c?.badge?.label ?? null,
      districts: c ? (c.districts || []).map((x) => cat.get(x.id)?.name || x.id).join(", ") || null : null,
      n_districts: c ? (c.districts || []).length : null,
      qcew_jobs: c?.emp ?? null, qcew_pay: c?.avg_pay ?? null,
      top_industry: top ? `${d.industries?.[top.naics]?.title || top.naics}${lb(top)}` : null,
      top_lq: top?.lq ?? null,
    });
  }
  if (counties && d.counties) {
    counties.addFields([
      F4("districts", "街区", "text", { source: "county_gdp", group: "街区", description: `该县级单位达标的街区，按实力排序（${vint}）。${d.rule?.county_note || ""}` }),
      F4("qcew_jobs", "就业岗位", "int", { unit: "个岗位（七普分行业人数）", source: "census_county_2020", group: "街区", description: `县级单位的十五岁及以上就业人口，按行业门类分列（${vint}）。` }),
    ]);
    for (const r of counties.rows) {
      const c = d.counties[r.key];
      r.v.districts = c ? (c.districts || []).map((x) => cat.get(x[0])?.name || x[0]).join(", ") || null : null;
      r.v.qcew_jobs = c?.emp ?? null;
    }
  }
}

// Citizens: a few telling shares of each row (the City View draws the whole mix as person icons).
const CZ = [
  ["age", "child", "少年儿童（0—14 岁）"], ["age", "young", "劳动年龄人口（15—59 岁）"],
  ["age", "elder60", "低龄老年（60—64 岁）"], ["age", "elder", "老年（65 岁及以上）"],
  ["education", "primary", "小学及以下"], ["education", "junior", "初中"],
  ["education", "highschool", "高中与中专"], ["education", "university", "大学专科及以上"],
  ["workforce", "primary", "第一产业从业人员"], ["workforce", "secondary", "第二产业从业人员"],
  ["workforce", "tertiary", "第三产业从业人员"],
];
function extendCitizens(data, cz) {
  const { metros } = data.levels;
  const vint = cz.vintage || "第七次全国人口普查与国家统计局公开数据";
  const label = new Map(Object.entries(cz.groups || {}).flatMap(([row, list]) => list.map((g) => [`${row}.${g.key}`, g.label])));
  const rowDesc = cz.rows || {};
  const grp = { workforce: "居民：就业", age: "居民：年龄", education: "居民：教育" };
  metros.addFields([
    ...CZ.map(([row, key, lbl]) => F4(`cz_${key}`, lbl, "pct", {
      unit: `占${rowDesc[row] || row}的比重`, source: "census_county_2020", group: grp[row],
      description: `${label.get(`${row}.${key}`) || lbl}：${rowDesc[row] || row}（${vint}）。直接取自本行政区的七普分县表，没有使用推算。`,
    })),
    F4("cz_median_age", "年龄中位数", "years", { unit: "岁", source: "census_county_2020", group: grp.age, description: `居民年龄中位数（${vint}）。七普分县表按年龄分组发布人数，不直接给中位数，留空。` }),
    F4("cz_degree", "大专及以上", "pct", { unit: "占 6 岁及以上人口比重", source: "census_county_2020", group: grp.education, description: `大学专科及以上学历人口占 6 岁及以上人口的比重（${vint}）。` }),
    F4("cz_specialist", "占比最高的一类居民", "text", { source: "census_county_2020", group: "居民", description: `与全国占比相比超出最多的类别（至少 1.5 倍）。${cz.rule?.text || ""}` }),
  ]);
  for (const r of metros.rows) {
    const c = cz.cities?.[r.key];
    for (const [row, key] of CZ) r.v[`cz_${key}`] = c?.[row]?.shares?.[key] ?? null;
    r.v.cz_median_age = c?.age?.median ?? null;
    r.v.cz_degree = c?.education?.bachelors_plus ?? null;
    const sp = (c?.specialists || []).find((s) => s.ratio >= 1);
    r.v.cz_specialist = sp ? `${label.get(`${sp.row}.${sp.key}`) || sp.key} ×${sp.ratio.toFixed(1)}${c.reliable === false ? "（微型区：粗略）" : ""}` : null;
  }
}

/** The highlight for a set of rows of one level, with defaults (gold outline, other land dimmed when asked). */
export function rowsHighlight(level, rows, opts = {}) {
  if (!level || !rows || !rows.length) return null;
  const one = rows.length === 1 ? rows[0] : null;
  const label = opts.label ?? (one ? (one.level === "states" ? one.name : `${one.full || one.name}${one.sub ? `，${one.sub}` : ""}`) : "");
  return { ...level.highlight(rows, opts), dimOthers: !!opts.dim, color: opts.color, label };
}
