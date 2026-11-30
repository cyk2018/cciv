"""Validate the national data contract written to ``web/data``.

The original usaciv checker encodes United States-specific assumptions such
as five-digit CBSA identifiers and ACS sources.  This checker instead guards
the fixed national map topology and the data contracts consumed by the web UI.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from .build import BUILDERS
from .core.paths import WEB_DATA

REQUIRED = (
    "world.json", "cities.json", "cities-detail.json", "jobs.json", "states.json", "nation.json", "lenses.json",
    "sources.json", "counties.json", "citizens.json", "districts.json",
    "disasters.json", "infrastructure.json", "military.json", "trade.json",
    "wonders.json", "resources.json",
)
YIELD_KEYS = {"food", "production", "gold", "science", "culture"}
LENS_FORMATS = {"int", "usd", "pct", "float", "minutes", "years", "category"}
LENS_SCALES = {"linear", "log"}
WONDER_KINDS = {"natural", "monument", "university", "landmark"}
MILITARY_TIERS = {"major", "base", "site"}
FIGURES = {"age": 10, "education": 10, "workforce": 12}
# The fields of a city record that only the City View reads; they live in cities-detail.json.
CITY_DETAIL_FIELDS = ("ranks", "peers", "pop_series", "gdp_by_industry", "gdp_estimated")
# The employment table (where residents work) is a file of its own; the map's city list must not carry it.
CITY_OWN_FIELDS = CITY_DETAIL_FIELDS + ("jobs",)

PROVINCES = 34
COUNTIES = 2874
CAPITAL = "110101"
GROWTH_YEARS = [2010, 2020]
# Counties with no published 2010 counterpart (created after the 2010 census).
MAX_WITHOUT_2010 = 20


class Report:
    def __init__(self) -> None:
        self.passes = 0
        self.warnings = 0
        self.failures: list[str] = []

    def passed(self, message: str) -> None:
        self.passes += 1
        print(f"  PASS  {message}")

    def warn(self, message: str) -> None:
        self.warnings += 1
        print(f"  WARN  {message}")

    def fail(self, message: str) -> None:
        self.failures.append(message)
        print(f"  FAIL  {message}")

    def expect(self, condition: bool, message: str) -> bool:
        if condition:
            self.passed(message)
            return True
        self.fail(message)
        return False


def is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def read_documents(report: Report, data_dir: Path) -> dict[str, object]:
    docs: dict[str, object] = {}
    for filename in REQUIRED:
        path = data_dir / filename
        if not path.exists():
            report.fail(f"{filename}: missing")
            continue
        try:
            docs[filename] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            report.fail(f"{filename}: invalid JSON ({exc})")
    return docs


def check_world(report: Report, world: object) -> dict[str, object] | None:
    if not isinstance(world, dict):
        report.fail("world.json: expected an object")
        return None
    grid = world.get("grid")
    if not isinstance(grid, dict):
        report.fail("world.json: missing grid")
        return None
    cols, rows = grid.get("cols"), grid.get("rows")
    if not (isinstance(cols, int) and isinstance(rows, int) and cols > 0 and rows > 0):
        report.fail("world.json: grid has no positive size")
        return None
    cell_count = cols * rows
    states = world.get("states")
    counties = world.get("counties")
    if not report.expect(isinstance(states, list) and len(states) == PROVINCES,
                         f"world.json: {PROVINCES} province-level divisions"):
        return None
    if not report.expect(isinstance(counties, list) and len(counties) == COUNTIES,
                         f"world.json: {COUNTIES} county-level divisions"):
        return None
    owner = world.get("owner")
    county = world.get("county")
    for name, values in (("owner", owner), ("county", county), ("elev", world.get("elev")), ("water", world.get("water")),
                         ("relief", world.get("relief")), ("cover", world.get("cover"))):
        report.expect(isinstance(values, list) and len(values) == cell_count, f"world.json: {name} has {cell_count} cells")
    if not isinstance(owner, list) or not isinstance(county, list):
        return None
    report.expect(all(isinstance(value, int) and -2 <= value < len(states) for value in owner),
                  "world.json: owner values are water, neighbour, or a Chinese province")
    report.expect(all(isinstance(value, int) and -1 <= value < len(counties) for value in county),
                  "world.json: county values are unassigned or a Chinese county")
    land = sum(value >= 0 for value in owner)
    report.expect(land > 5000, f"world.json: {land} Chinese land hexes")
    report.expect(all(isinstance(item, dict) and {"fips", "abbr", "name"} <= item.keys() for item in states),
                  "world.json: province entries have code, abbreviation, and name")
    report.expect(all(isinstance(item, dict) and {"geoid", "name"} <= item.keys() for item in counties),
                  "world.json: county entries have code and name")
    report.expect(isinstance(world.get("rivers"), list) and bool(world.get("rivers")),
                  "world.json: rivers are drawn")
    report.expect(isinstance(world.get("nine_dash"), list) and bool(world.get("nine_dash")),
                  "world.json: the nine-dash line is drawn")
    cross_border = [
        cell for cell, (o, c) in enumerate(zip(owner, county))
        if o >= 0 and c >= 0
        and str(counties[c].get("geoid"))[:2] != str(states[o].get("fips"))[:2]
    ]
    report.expect(not cross_border,
                  "world.json: every county-owned hex sits inside its own province")
    mapped = {cell for cell, c in enumerate(county) if c >= 0}
    report.expect(len(mapped) > 3000, f"world.json: {len(mapped)} hexes carry a county")
    return {"cells": cell_count, "states": states, "counties": counties, "owner": owner}


def check_economic_rows(report: Report, label: str, rows: object, expected_count: int, codes: set[str]) -> None:
    if not report.expect(isinstance(rows, list) and len(rows) == expected_count, f"{label}: {expected_count} rows"):
        return
    identifiers = {str(row.get("fips") if "fips" in row else row.get("id")) for row in rows if isinstance(row, dict)}
    report.expect(identifiers == codes, f"{label}: identifiers match the map")
    malformed = []
    industry_error = []
    for row in rows:
        if not isinstance(row, dict):
            malformed.append("non-object")
            continue
        yields = row.get("yields")
        if not isinstance(yields, dict) or set(yields) != YIELD_KEYS or not all(value is None or is_number(value) for value in yields.values()):
            malformed.append(str(row.get("name") or row.get("id")))
        gdp = row.get("gdp")
        industries = row.get("gdp_by_industry")
        if is_number(gdp) and gdp > 0 and isinstance(industries, dict):
            total = sum(value for value in industries.values() if is_number(value))
            if abs(total - gdp) / gdp > 0.01:
                industry_error.append(str(row.get("name") or row.get("id")))
    report.expect(not malformed, f"{label}: each row has the five Civ yields")
    report.expect(not industry_error, f"{label}: industry GDP sums within 1% of GDP")


def check_states(report: Report, states: object, world_context: dict[str, object] | None) -> None:
    if not world_context:
        return
    world_states = world_context["states"]
    codes = {str(item["fips"]) for item in world_states}
    check_economic_rows(report, "states.json", states, PROVINCES, codes)
    if not isinstance(states, list):
        return
    missing_universities = [row.get("name") for row in states
                            if is_number(row.get("population")) and not is_number(row.get("higher_edu_students"))]
    report.expect(not missing_universities,
                  "states.json: every province with a population has a higher-education student count")
    totals = [row.get("energy", {}).get("total") for row in states if isinstance(row.get("energy"), dict)]
    report.expect(len(set(totals)) > 1 and any(value and value > 0 for value in totals),
                  "states.json: labelled energy capacity varies by province")


def check_cities(report: Report, cities: object, world_context: dict[str, object] | None,
                 detail: object | None = None) -> None:
    if not world_context:
        return
    codes = {str(item["geoid"]) for item in world_context["counties"]}
    check_economic_rows(report, "cities.json", cities, COUNTIES, codes)
    if not isinstance(cities, list):
        return
    cell_count = world_context["cells"]
    bad_cells = [row.get("id") for row in cities
                 if not isinstance(row, dict) or not isinstance(row.get("cell"), int) or not 0 <= row["cell"] < cell_count]
    # A county created after the 2010 census — a district split off, or one of
    # the Xinjiang corps cities — has no published 2010 figure to compare with,
    # so it publishes null and the app shows "—" rather than an invented rate.
    no_2010 = [row.get("id") for row in cities
               if isinstance(row, dict) and row.get("population")
               and (row.get("growth_years") != GROWTH_YEARS or not is_number(row.get("growth")))]
    capitals = [row.get("id") for row in cities if isinstance(row, dict) and row.get("capital")]
    report.expect(not bad_cells, "cities.json: every county-level city points at a valid hex")
    report.expect(len(no_2010) <= MAX_WITHOUT_2010,
                  "cities.json: every county with a population has a 2010–2020 growth rate "
                  "except the %d created after the 2010 census (%s)"
                  % (len(no_2010), ", ".join(str(c) for c in no_2010[:8])))
    report.expect(capitals == [CAPITAL], "cities.json: only 东城区 carries the national-capital marker")
    # The City View's own fields are a separate file: the map's list must not carry them any more.
    carried = sorted({f for row in cities if isinstance(row, dict) for f in CITY_DETAIL_FIELDS if f in row})
    report.expect(not carried, "cities.json: carries none of the City View's own fields")
    if not isinstance(detail, dict):
        report.fail("cities-detail.json: expected an object")
        return
    ids = {str(row.get("id")) for row in cities if isinstance(row, dict)}
    report.expect(set(detail) == ids, "cities-detail.json: one entry per county-level city")
    bad = [cid for cid, row in detail.items()
           if not isinstance(row, dict) or not all(f in row for f in CITY_DETAIL_FIELDS)]
    report.expect(not bad, "cities-detail.json: every entry has the City View's fields")


def check_jobs(report: Report, doc: object, cities: object) -> None:
    """jobs.json — the employment table (where residents work), one row of industry counts per city."""
    if not isinstance(doc, dict):
        report.fail("jobs.json: expected an object")
        return
    industries = doc.get("industries")
    rows = doc.get("jobs")
    if not isinstance(industries, list) or not industries or not all(isinstance(k, str) for k in industries):
        report.fail("jobs.json: needs {industries: [key, …], jobs: {city id: [counts]}}")
        return
    if not isinstance(rows, dict):
        report.fail("jobs.json: jobs must be an object keyed by city id")
        return
    bad = [cid for cid, row in rows.items()
           if not isinstance(row, list) or len(row) != len(industries)
           or not all(is_number(value) and value >= 0 for value in row)]
    report.expect(not bad, f"jobs.json: every row has {len(industries)} industry counts")
    ids = {str(row.get("id")) for row in cities if isinstance(row, dict)} if isinstance(cities, list) else set()
    report.expect(set(rows) == ids, "jobs.json: one row per county-level city")
    carried = sorted({f for row in cities if isinstance(row, dict) for f in ("jobs",) if f in row})
    report.expect(not carried, "cities.json: carries no employment table of its own")


def check_counties(report: Report, counties: object, world_context: dict[str, object] | None) -> None:
    if not isinstance(counties, dict) or not world_context:
        report.fail("counties.json: expected an object")
        return
    columns = counties.get("columns")
    rows = counties.get("rows")
    required = {"geoid", "name", "state", "population", "land_km2", "density", "gdp", "gdp_per_capita", "urban_rate", "cell"}
    valid_shape = isinstance(columns, list) and isinstance(rows, list) and len(rows) == COUNTIES and required <= set(columns)
    if not report.expect(valid_shape, f"counties.json: {COUNTIES} rows with the required national fields"):
        return
    report.expect(all(isinstance(row, list) and len(row) == len(columns) for row in rows),
                  "counties.json: every row matches the column layout")
    index = {name: position for position, name in enumerate(columns)}
    codes = {str(row[index["geoid"]]) for row in rows}
    world_codes = {str(item["geoid"]) for item in world_context["counties"]}
    report.expect(codes == world_codes, "counties.json: county codes match world.json")
    missing_area = [row[index["geoid"]] for row in rows if not is_number(row[index["land_km2"]])]
    report.expect(not missing_area, "counties.json: every county has a measured area")
    with_pop = sum(1 for row in rows if is_number(row[index["population"]]))
    with_gdp = sum(1 for row in rows if is_number(row[index["gdp"]]))
    report.expect(with_pop >= 2800, f"counties.json: {with_pop} counties publish a population")
    report.expect(with_gdp >= 2800, f"counties.json: {with_gdp} counties publish a GDP")


def check_nation(report: Report, nation: object) -> None:
    if not isinstance(nation, dict) or not isinstance(nation.get("nation"), dict):
        report.fail("nation.json: expected a nation object")
        return
    record = nation["nation"]
    report.expect(set(record.get("yields", {})) == YIELD_KEYS, "nation.json: has the five Civ yields")
    report.expect(record.get("growth_years") == GROWTH_YEARS and is_number(record.get("growth")),
                  "nation.json: has a 2010–2020 population growth rate")
    report.expect(is_number(record.get("urban_rate")) and 0 <= record["urban_rate"] <= 1,
                  "nation.json: has a valid national urbanisation rate")
    report.expect(is_number(record.get("gdp")) and record["gdp"] > 0, "nation.json: has a national GDP")


def check_lenses(report: Report, lenses: object, source_ids: set[str], world_context: dict[str, object] | None,
                 data_dir: Path | None = None) -> None:
    if not isinstance(lenses, dict) or not world_context:
        report.fail("lenses.json: expected an object")
        return
    entries = lenses.get("lenses")
    if not report.expect(isinstance(entries, list) and len(entries) == 19, "lenses.json: 19 built-in lenses"):
        return
    identifiers = [item.get("id") for item in entries if isinstance(item, dict)]
    report.expect(len(identifiers) == len(set(identifiers)), "lenses.json: lens identifiers are unique")
    bad = []
    for lens in entries:
        if not isinstance(lens, dict):
            bad.append("non-object")
            continue
        domain = lens.get("domain")
        valid_domain = isinstance(domain, list) and len(domain) == 2 and all(is_number(value) for value in domain) and domain[0] < domain[1]
        valid_style = lens.get("format") in LENS_FORMATS and lens.get("scale") in LENS_SCALES and isinstance(lens.get("ramp"), list) and len(lens["ramp"]) >= 2
        if not valid_domain or not valid_style or lens.get("source") not in source_ids:
            bad.append(str(lens.get("id")))
    report.expect(not bad, "lenses.json: domains, values, styles, and source IDs are valid")
    # The values live one file per lens; each must hold one number per hex.
    if data_dir is None:
        return
    missing, malformed = [], []
    for lens in entries:
        if not isinstance(lens, dict):
            continue
        path = data_dir / "lenses" / ("%s.json" % lens.get("id"))
        if not path.exists():
            missing.append(str(lens.get("id")))
            continue
        try:
            values = json.loads(path.read_text(encoding="utf-8")).get("values")
        except ValueError:
            malformed.append(str(lens.get("id")))
            continue
        if not isinstance(values, list) or len(values) != world_context["cells"] \
                or not all(value is None or is_number(value) for value in values):
            malformed.append(str(lens.get("id")))
    report.expect(not missing, "lenses/*.json: every lens has its own values file")
    report.expect(not malformed, "lenses/*.json: every values file holds one number per hex")


def check_citizens(report: Report, citizens: object, city_codes: set[str]) -> None:
    if not isinstance(citizens, dict):
        report.fail("citizens.json: expected an object")
        return
    groups = citizens.get("groups")
    cities = citizens.get("cities")
    if not report.expect(isinstance(groups, dict) and set(groups) == set(FIGURES), "citizens.json: age, education, and workforce groups"):
        return
    report.expect(citizens.get("figures") == FIGURES, "citizens.json: icon totals follow the display contract")
    if not report.expect(isinstance(cities, dict) and set(cities) == city_codes, "citizens.json: has every county-level city"):
        return
    bad = []
    with_rows = 0
    for city_code, record in cities.items():
        if not isinstance(record, dict):
            continue
        if any(isinstance(record.get(name), dict) for name in FIGURES):
            with_rows += 1
        for group, expected in FIGURES.items():
            row = record.get(group)
            if not isinstance(row, dict):
                continue
            figures = row.get("figures")
            if not isinstance(figures, dict) or sum(value for value in figures.values() if isinstance(value, int)) != expected:
                bad.append(city_code)
                break
    report.expect(not bad, "citizens.json: every city figure row sums to its icon total")
    report.expect(with_rows >= 2800, f"citizens.json: {with_rows} counties publish their own census rows")


def check_features(report: Report, docs: dict[str, object], source_ids: set[str]) -> None:
    wonders = docs.get("wonders.json")
    items = wonders.get("wonders") if isinstance(wonders, dict) else None
    report.expect(isinstance(items, list) and all(item.get("kind") in WONDER_KINDS for item in items if isinstance(item, dict)),
                  "wonders.json: all wonder kinds are supported by the UI")
    military = docs.get("military.json")
    installations = military.get("installations") if isinstance(military, dict) else None
    report.expect(isinstance(installations, list) and bool(installations)
                  and all(item.get("tier") in MILITARY_TIERS for item in installations if isinstance(item, dict)),
                  "military.json: every military airfield has a valid tier")
    world = docs.get("world.json")
    owner = world.get("owner") if isinstance(world, dict) else None
    states = world.get("states") if isinstance(world, dict) else None
    cn_states = set()
    if isinstance(states, list):
        for s in states:
            if isinstance(s, dict):
                cn_states.update(v for v in (s.get("name"), s.get("abbr")) if v)
    report.expect(
        isinstance(installations, list)
        and all(
            isinstance(item, dict)
            and isinstance(owner, list)
            and 0 <= item.get("cell", -1) < len(owner)
            and owner[item["cell"]] >= 0
            and item.get("state") in cn_states
            for item in installations
        ),
        "military.json: every airfield is on a Chinese hex in a Chinese province",
    )
    trade = docs.get("trade.json")
    zones = trade.get("zones") if isinstance(trade, dict) else None
    routes = trade.get("routes") if isinstance(trade, dict) else None
    report.expect(isinstance(zones, list) and len(zones) == PROVINCES and isinstance(routes, list) and len(routes) >= 20,
                  f"trade.json: {PROVINCES} province zones and freight corridors")
    notes = (trade.get("notes") if isinstance(trade, dict) else "") or ""
    report.expect("不代表实际货运量" in notes, "trade.json: the corridors are labelled as schematic")
    resources = docs.get("resources.json")
    resource_types = resources.get("types") if isinstance(resources, dict) else None
    report.expect(isinstance(resource_types, list) and all(item.get("source") in source_ids for item in resource_types if isinstance(item, dict)),
                  "resources.json: every resource type cites a catalogued source")
    items = resources.get("items") if isinstance(resources, dict) else None
    cities = docs.get("cities.json")
    city_ids = {str(row.get("id")) for row in cities if isinstance(row, dict)} if isinstance(cities, list) else set()
    located = [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []
    report.expect(
        bool(located) and all(
            isinstance(item.get("cell"), int)
            and isinstance(owner, list)
            and 0 <= item["cell"] < len(owner)
            and owner[item["cell"]] >= 0
            for item in located
        ),
        "resources.json: every mapped site sits on a Chinese hex",
    )
    report.expect(
        bool(located) and all(item.get("cbsa") in city_ids for item in located),
        "resources.json: every mapped site names the county-level division that holds it",
    )
    report.expect(
        bool(located) and all(item.get("state") for item in located),
        "resources.json: every mapped site names its province",
    )


def run_builder_checks(report: Report) -> None:
    for name, builder in BUILDERS.items():
        checker = getattr(builder, "check", None)
        if not callable(checker):
            continue
        try:
            lines = checker(WEB_DATA)
        except Exception as exc:  # pragma: no cover - protects the command-line validator
            report.fail(f"{name}: builder check raised {exc}")
            continue
        for level, message in lines or []:
            if level == "FAIL":
                report.fail(f"{name}: {message}")
            elif level == "WARN":
                report.warn(f"{name}: {message}")
            elif level == "PASS":
                report.passed(f"{name}: {message}")


def main() -> int:
    report = Report()
    print("[China data contracts]")
    docs = read_documents(report, WEB_DATA)
    world_context = check_world(report, docs.get("world.json"))
    states = docs.get("states.json")
    cities = docs.get("cities.json")
    check_states(report, states, world_context)
    check_cities(report, cities, world_context, docs.get("cities-detail.json"))
    check_jobs(report, docs.get("jobs.json"), cities)
    check_counties(report, docs.get("counties.json"), world_context)
    check_nation(report, docs.get("nation.json"))
    source_ids = {item.get("id") for item in docs.get("sources.json", []) if isinstance(item, dict) and item.get("id")}
    report.expect(len(source_ids) >= 12, f"sources.json: {len(source_ids)} unique source entries")
    check_lenses(report, docs.get("lenses.json"), source_ids, world_context, WEB_DATA)
    city_codes = {str(row.get("id")) for row in cities if isinstance(row, dict)} if isinstance(cities, list) else set()
    check_citizens(report, docs.get("citizens.json"), city_codes)
    check_features(report, docs, source_ids)
    run_builder_checks(report)
    print(f"\ncheck: {report.passes} pass, {report.warnings} warn, {len(report.failures)} fail")
    return 1 if report.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
