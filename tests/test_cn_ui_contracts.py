import unittest
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def source(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


class ChinaUiContractTests(unittest.TestCase):
    def test_explorer_defaults_only_use_national_fields(self):
        text = source("web/js/ext/advisors/views/explorer.js")
        self.assertIn('states: ["population", "growth", "gdp_pc", "median_income", "urban_rate"]', text)
        self.assertIn('counties: ["state", "population", "density", "urban_rate", "gdp_per_capita"]', text)
        self.assertIn('states: { x: "gdp_pc", y: "growth", s: "population", c: "urban_rate" }', text)
        self.assertIn('counties: { x: "gdp_per_capita", y: "urban_rate", s: "population", c: "density" }', text)
        self.assertNotIn('"acs_5yr"', text)
        self.assertNotIn('"acs_1yr"', text)

    def test_advisor_lenses_reference_published_chinese_sources(self):
        text = source("web/js/ext/advisors/core/lenses.js")
        self.assertIn('source: "county_gdp"', text)
        self.assertIn('source: "census_county_2020"', text)
        self.assertNotIn("pep_population", text)
        self.assertNotIn("acs_1yr", text)
        self.assertNotIn("各都市区", text)

    def test_built_in_lenses_only_use_catalog_source_ids(self):
        text = source("pipeline/build/lenses_cn.py")
        for source_id in ("census_county_2020", "county_gdp", "nbs_province_panel",
                          "gibs_landcover_cn", "terrain_tiles_cn", "usgs_quakes_cn"):
            self.assertIn(f'"source": "{source_id}"', text)
        self.assertNotIn('"source": "modis_landcover"', text)
        self.assertNotIn('"source": "srtm"', text)

    def test_default_lens_shortcuts_are_available(self):
        text = source("web/js/ui/lenses.js")
        self.assertIn('const DEFAULT_RECENT = ["density", "income", "urban_rate"]', text)

    def test_user_facing_copy_does_not_claim_us_or_sichuan_data(self):
        files = [
            "web/js/ext/advisors/index.js",
            "web/js/ext/layers/index.js",
            "web/js/ext/layers/tips.js",
            "web/js/ui/pedia.js",
            "web/index.html",
            "web/js/main.js",
        ]
        text = "\n".join(source(path) for path in files)
        for fragment in ("人口普查局 ACS", "USACE", "FAA 枢纽机场", "FAF5", "原版美国地图",
                         "全国最大的", "四川", "成都", "市州", "scciv", "sichuan-"):
            self.assertNotIn(fragment, text)

    def test_the_employment_copy_admits_the_long_form_expansion(self):
        """就业人口来自 10% 长表，界面必须说明它被放大回全人口口径。"""
        for path in ("web/js/ui/pedia.js", "web/js/ext/cityView/citizens.js",
                     "web/js/ext/cityView/districts.js", "web/js/ext/cityView/screen.js"):
            text = source(path)
            self.assertIn("抽样", text, path)
            self.assertNotIn("没有使用任何推算", text, path)
            self.assertNotIn("没有使用推算值", text, path)
            self.assertNotIn("不用推算", text, path)

    def test_the_industry_count_matches_the_data(self):
        import sys
        sys.path.insert(0, str(ROOT))
        from pipeline.build.cn_common import INDUSTRIES
        self.assertEqual(len(INDUSTRIES), 20)
        text = source("web/js/ui/pedia.js")
        self.assertIn("20 个行业", text)
        self.assertNotIn("19 个行业", text)

    def test_city_panel_does_not_render_the_all_null_unemployment_row(self):
        text = source("web/js/ui/infoPanel.js")
        self.assertNotIn('statRow("unemployment"', text)

    def test_prosperity_scatter_reads_the_county_gdp_per_capita_field(self):
        text = source("web/js/ext/advisors/views/prosperity.js")
        self.assertIn("const pc = (r) => (fin(r.v.gdp_per_capita) ? r.v.gdp_per_capita : null)", text)
        self.assertNotIn("const pc = (r) => (fin(r.v.gdp_pc)", text)

    def test_economy_industry_labels_use_the_chinese_industry_dictionary(self):
        text = source("web/js/ext/advisors/views/economy.js")
        self.assertIn("nation.industries?.[k]", text)

    def test_county_to_prefecture_links_accept_full_names_and_abbreviations(self):
        world = source("web/js/world.js")
        self.assertIn("s.abbr === key || s.name === key", world)
        for path in ("web/js/ui/statePanel.js", "web/js/ui/cityPanel.js"):
            self.assertIn("stateIndexByKey", source(path))
        self.assertIn("s.name === key", source("web/js/ext/cityView/model.js"))

    def test_only_the_seat_of_government_is_marked_as_capital(self):
        text = source("pipeline/build/cities_cn.py")
        self.assertIn('CAPITAL_CODE = "110101"', text)
        self.assertIn('"capital": code == CAPITAL_CODE', text)
        self.assertNotIn('"capital": pref_code == "110100"', text)

    def test_every_resource_site_names_its_county_for_the_city_view(self):
        text = source("pipeline/build/resources_cn.py")
        self.assertNotIn('"cbsa": None', text)
        self.assertIn('"cbsa": code', text)

    def test_resource_checker_requires_a_chinese_hex_and_a_province(self):
        text = source("pipeline/check_cn.py")
        self.assertIn("every mapped site sits on a Chinese hex", text)
        self.assertIn("every mapped site names the county-level division that holds it", text)
        self.assertIn("every mapped site names its province", text)

    def test_the_share_image_and_link_use_the_national_name(self):
        self.assertIn('cciv-${state.lens?.id', source("web/js/main.js"))
        self.assertIn('const SITE_FALLBACK = "cciv"', source("web/js/app/share.js"))
        self.assertIn("中国文明", source("web/index.html"))

    def test_the_grain_output_key_keeps_its_original_placeholder(self):
        for path in ("pipeline/build/cities_cn.py", "pipeline/build/counties_cn.py",
                     "pipeline/build/states_cn.py"):
            self.assertIn("grain_10k_t", source(path), path)

    def test_the_national_checker_expects_the_national_topology(self):
        text = source("pipeline/check_cn.py")
        self.assertIn("PROVINCES = 34", text)
        self.assertIn("COUNTIES = 2874", text)
        self.assertIn('CAPITAL = "110101"', text)
        self.assertIn("higher_edu_students", text)
        self.assertNotIn("universities_count", text)

    def test_commerce_never_formats_missing_values_as_zero(self):
        text = source("web/js/ext/advisors/views/commerce.js")
        self.assertIn("const portYear = fin(topPort?.year)", text)
        self.assertIn("const tradeMusd = (z) => (fin(z.import_export_yi)", text)
        self.assertIn('tradeMusd(z) == null ? "–"', text)
        self.assertIn("...tradeTiles,", text)
        for fragment in ("nm.import", "nm.export", "money(nm.import * MUSD)",
                         "(z.totals_musd.import || 0)"):
            self.assertNotIn(fragment, text)

    def test_energy_distinguishes_unknown_status_from_operating(self):
        text = source("web/js/ext/advisors/views/energy.js")
        self.assertIn("const unspecified = powerItems.filter((it) => it.status === \"unknown\")", text)
        self.assertIn('label: "状态未注明"', text)
        self.assertIn("明确在运", text)
        self.assertIn("来源未说明投运状态", text)

    def test_port_throughput_measurement_year_survives_to_the_ui(self):
        infrastructure = json.loads((ROOT / "web/data/infrastructure.json").read_text(encoding="utf-8"))
        years = {port.get("year") for port in infrastructure["ports"]}
        self.assertEqual(years, {2025})
        self.assertIn("港口吞吐量为 2025 年交通运输部", source("web/js/ext/advisors/views/commerce.js"))

    def test_trade_zones_publish_the_real_published_trade_totals(self):
        trade = json.loads((ROOT / "web/data/trade.json").read_text(encoding="utf-8"))
        zones = trade["zones"]
        self.assertEqual(len(zones), 34)
        published = [z for z in zones if z.get("import_export_yi") is not None]
        self.assertGreaterEqual(len(published), 31)
        self.assertTrue(all(z["import_export_year"] == 2023 for z in published))
        total = sum(z["import_export_yi"] for z in published)
        self.assertEqual(trade["trade_total_musd"], round(total * 100, 1))
        # 每个区域都保留公开的货运量，界面不再显示整列空白。
        self.assertTrue(all("freight_volume_10k_tons" in z for z in zones))
        self.assertNotIn('z.totals_musd?.import', source("web/js/ext/advisors/views/commerce.js"))
        self.assertNotIn("全国口径的进口", source("web/js/ext/advisors/views/commerce.js"))

    def test_trade_table_hides_columns_that_have_no_published_basis(self):
        text = source("web/js/ext/advisors/views/commerce.js")
        self.assertIn("const hasWithin = zones.some((z) => fin(z.totals_musd?.within))", text)
        self.assertIn("...(hasWithin ? [{ key: \"within\"", text)
        self.assertIn("省内货运没有公开的省级口径", text)


if __name__ == "__main__":
    unittest.main()
