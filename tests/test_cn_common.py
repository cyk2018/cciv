import unittest

from pipeline.build import cn_common


class ProvinceShortNameTests(unittest.TestCase):
    def test_full_names_become_the_statistical_short_names(self):
        self.assertEqual(cn_common.short_province("广西壮族自治区"), "广西")
        self.assertEqual(cn_common.short_province("内蒙古自治区"), "内蒙古")
        self.assertEqual(cn_common.short_province("新疆维吾尔自治区"), "新疆")
        self.assertEqual(cn_common.short_province("香港特别行政区"), "香港")
        self.assertEqual(cn_common.short_province("北京市"), "北京")
        self.assertEqual(cn_common.short_province("黑龙江省"), "黑龙江")


class CityShortNameTests(unittest.TestCase):
    def test_prefecture_names_follow_the_statistical_convention(self):
        self.assertEqual(cn_common.short_city("阿坝藏族羌族自治州"), "阿坝州")
        self.assertEqual(cn_common.short_city("甘孜藏族自治州"), "甘孜州")
        self.assertEqual(cn_common.short_city("凉山彝族自治州"), "凉山州")
        self.assertEqual(cn_common.short_city("锡林郭勒盟"), "锡林郭勒盟")
        self.assertEqual(cn_common.short_city("大理白族自治州"), "大理州")
        self.assertEqual(cn_common.short_city("黔东南苗族侗族自治州"), "黔东南州")
        self.assertEqual(cn_common.short_city("苏州市"), "苏州")
        self.assertEqual(cn_common.short_city("大兴安岭地区"), "大兴安岭")


class CountyBaseNameTests(unittest.TestCase):
    def test_administrative_suffixes_are_stripped(self):
        self.assertEqual(cn_common.base_county("海门区"), "海门")
        self.assertEqual(cn_common.base_county("库车县"), "库车")
        self.assertEqual(cn_common.base_county("德清县"), "德清")
        self.assertEqual(cn_common.base_county("神农架林区"), "神农架")


class LongFormScaleTests(unittest.TestCase):
    def test_a_county_uses_its_own_sampling_factor(self):
        row = {"long_form_scale": 10.2, "sample_15plus": 5000}
        self.assertEqual(cn_common.long_form_scale(row), 10.2)

    def test_a_tiny_sample_falls_back_to_the_province(self):
        row = {"long_form_scale": 5.2, "sample_15plus": 120}
        province = {"long_form_scale": 10.3}
        self.assertEqual(cn_common.long_form_scale(row, province), 10.3)

    def test_a_missing_sample_falls_back_to_the_province(self):
        row = {"long_form_scale": None, "sample_15plus": None}
        province = {"long_form_scale": 10.3}
        self.assertEqual(cn_common.long_form_scale(row, province), 10.3)

    def test_without_any_source_there_is_no_factor(self):
        self.assertIsNone(cn_common.long_form_scale({}, {}))


class JobsFromCensusTests(unittest.TestCase):
    def test_the_long_form_sample_is_restored_to_population_level(self):
        row = {
            "long_form_scale": 10.0,
            "industries_sample": {"农林牧渔业": 100, "制造业": 50},
        }
        jobs = cn_common.jobs_from_census(row)
        self.assertEqual(jobs["agriculture"], 1000)
        self.assertEqual(jobs["manufacturing"], 500)
        self.assertEqual(sum(jobs.values()), 1500)

    def test_wholesale_and_retail_are_split_with_the_economic_census_shares(self):
        row = {"long_form_scale": 1.0, "industries_sample": {"批发和零售业": 1000}}
        jobs = cn_common.jobs_from_census(row)
        self.assertEqual(jobs["wholesale"] + jobs["retail"], 1000)
        self.assertGreater(jobs["wholesale"], jobs["retail"])

    def test_international_organisations_fall_into_other_services(self):
        row = {"long_form_scale": 1.0, "industries_sample": {"国际组织": 7}}
        jobs = cn_common.jobs_from_census(row)
        self.assertEqual(jobs["other"], 7)

    def test_a_row_without_data_yields_no_jobs_at_all(self):
        self.assertEqual(cn_common.jobs_from_census({}), {})
        self.assertEqual(cn_common.jobs_from_census({"industries_sample": {"制造业": 10}}), {})


class IndustryKeyTests(unittest.TestCase):
    def test_the_census_groups_map_onto_every_app_industry(self):
        mapped = set(cn_common.CENSUS_INDUSTRY_TO_APP.values())
        self.assertTrue(mapped.issubset(set(cn_common.INDUSTRIES)))
        # 批发和零售业 becomes two keys, 国际组织 joins 居民服务.
        for key in ("wholesale", "retail", "other", "public_admin"):
            self.assertIn(key, cn_common.INDUSTRIES)


class PopulationGrowthTests(unittest.TestCase):
    """Growth must pair the two counts that describe the same boundary."""

    def test_the_paired_counts_are_used_together(self):
        row = {"population": 1545491, "pop_2020_csv": 915827, "pop_2010": 494780}
        change = cn_common.population_growth(row)
        self.assertEqual(change["growth"], 0.851)
        self.assertEqual(change["growth_basis"], "boundary_adjusted")
        self.assertEqual(change["growth_years"], [2010, 2020])
        self.assertEqual(change["growth_base_2020"], 915827)

    def test_the_published_count_is_the_fallback(self):
        row = {"population": 778047, "pop_2020_csv": None, "pop_2010": 515082}
        change = cn_common.population_growth(row)
        self.assertEqual(change["growth"], 0.5105)
        self.assertEqual(change["growth_basis"], "published")

    def test_no_2010_count_means_no_rate(self):
        change = cn_common.population_growth({"population": 18856, "pop_2020_csv": 18856})
        self.assertIsNone(change["growth"])
        self.assertIsNone(change["growth_years"])
        self.assertIsNone(change["growth_basis"])

    def test_the_published_population_is_never_the_growth_numerator_when_paired(self):
        row = {"population": 999999, "pop_2020_csv": 500, "pop_2010": 1000}
        self.assertEqual(cn_common.population_growth(row)["growth"], -0.5)


if __name__ == "__main__":
    unittest.main()
