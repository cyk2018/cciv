import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import PropertyMock, patch

from pipeline.sources.census_county_2020 import CensusCounty2020


def _excel_column(index: int) -> str:
    result = ""
    value = index + 1
    while value:
        value, remainder = divmod(value - 1, 26)
        result = chr(65 + remainder) + result
    return result


def _row(values: dict[int, object]) -> dict[str, object]:
    return {_excel_column(index): value for index, value in values.items()}


class CensusCounty2010FallbackTests(unittest.TestCase):
    def test_name_matched_yearbook_row_keeps_its_household_total(self):
        with tempfile.TemporaryDirectory() as directory:
            raw_dir = Path(directory)
            for filename in (
                "census_county_2020_v1.xlsx",
                "census_county_2010_v1.xlsx",
            ):
                (raw_dir / filename).touch()

            seventh_census = [
                {},
                _row({0: "110001", 1: "北京市", 2: "北京市", 3: "示例区", 4: 1000}),
            ]
            sixth_census = [
                {},
                _row({0: "示例县", 1: "110002", 2: 456, 11: 123}),
            ]

            def fake_xlsx_rows(path):
                return seventh_census if path.name == "census_county_2020_v1.xlsx" else sixth_census

            with (
                patch.object(CensusCounty2020, "raw_dir", new_callable=PropertyMock, return_value=raw_dir),
                patch("pipeline.sources.census_county_2020.xlsx_rows", side_effect=fake_xlsx_rows),
            ):
                data = CensusCounty2020().process()

        county = data["counties"]["110001"]
        self.assertEqual(county["pop_2010"], 456)
        self.assertEqual(county["households_2010"], 123)


class CensusCounty2010CorrectionTests(unittest.TestCase):
    """The Harbin 平房/松北/香坊 rows are rotated by one in the source files."""

    def _process(self, sixth_rows, seventh_rows, csv_rows=()):
        with tempfile.TemporaryDirectory() as directory:
            raw_dir = Path(directory)
            for filename in ("census_county_2020_v1.xlsx", "census_county_2010_v1.xlsx"):
                (raw_dir / filename).touch()
            if csv_rows:
                with (raw_dir / "census_county_2010-2020_v1.csv").open(
                    "w", encoding="utf-8-sig", newline=""
                ) as handle:
                    writer = csv.DictWriter(
                        handle,
                        fieldnames=[
                            "county", "county_code", "city", "city_code", "province",
                            "province_code", "popu_2020", "popu_2010", "household_2020",
                            "household_2010", "male_female_2020", "male_female_2010",
                            "age_0_14_2020", "age_15_59_2020", "age_60_2020", "age_65_2020",
                            "age_0_14_2010", "age_15_59_2010", "age_60_2010", "age_65_2010",
                            "coord",
                        ],
                    )
                    writer.writeheader()
                    writer.writerows(csv_rows)

            def fake_xlsx_rows(path):
                return seventh_rows if path.name == "census_county_2020_v1.xlsx" else sixth_rows

            with (
                patch.object(CensusCounty2020, "raw_dir", new_callable=PropertyMock, return_value=raw_dir),
                patch("pipeline.sources.census_county_2020.xlsx_rows", side_effect=fake_xlsx_rows),
            ):
                return CensusCounty2020().process()

    def test_rotated_harbin_rows_are_restored_from_the_bulletin(self):
        seventh = [
            {},
            _row({0: "230108", 1: "黑龙江省", 2: "哈尔滨市", 3: "平房区", 4: 238945,
                  14: 2.19, 58: 8.69, 59: 77.12, 60: 9.87}),
            _row({0: "230109", 1: "黑龙江省", 2: "哈尔滨市", 3: "松北区", 4: 413515,
                  14: 2.18, 58: 9.24, 59: 72.89, 60: 12.79}),
            _row({0: "230110", 1: "黑龙江省", 2: "哈尔滨市", 3: "香坊区", 4: 1120185,
                  14: 2.15, 58: 10.11, 59: 79.7, 60: 6.4}),
        ]
        sixth = [
            {},
            _row({0: "  平房区", 1: "230108", 2: 916408, 11: 307058}),
            _row({0: "  松北区", 1: "230109", 2: 190253, 11: 73198}),
            _row({0: "  香坊区", 1: "230110", 2: 236848, 11: 65176}),
        ]
        csv_rows = [
            {"county": "平房区", "county_code": "230108", "popu_2020": 238945,
             "popu_2010": 916408, "household_2010": 2.62,
             "age_0_14_2010": 8.69, "age_15_59_2010": 77.12, "age_65_2010": 9.87},
            {"county": "松北区", "county_code": "230109", "popu_2020": 413515,
             "popu_2010": 190253, "household_2010": 2.49,
             "age_0_14_2010": 9.24, "age_15_59_2010": 72.89, "age_65_2010": 12.79},
            {"county": "香坊区", "county_code": "230110", "popu_2020": 1120185,
             "popu_2010": 236848, "household_2010": 2.74,
             "age_0_14_2010": 10.11, "age_15_59_2010": 79.7, "age_65_2010": 6.4},
        ]
        data = self._process(sixth, seventh, csv_rows)
        counties = data["counties"]
        self.assertEqual(counties["230108"]["pop_2010"], 190253)
        self.assertEqual(counties["230109"]["pop_2010"], 236848)
        self.assertEqual(counties["230110"]["pop_2010"], 916408)
        for code in ("230108", "230109", "230110"):
            self.assertEqual(counties[code]["pop_2010_source"], "sixth_census_bulletin_corrected")
            self.assertIn("轮换了一行", counties[code]["pop_2010_note"])
        # The household size and age shares travel with the population, since
        # the whole 2010 block is rotated, not just the total.
        self.assertAlmostEqual(counties["230108"]["share_014_2010"], 9.24)
        self.assertAlmostEqual(counties["230109"]["share_014_2010"], 10.11)
        self.assertAlmostEqual(counties["230110"]["share_014_2010"], 8.69)
        self.assertAlmostEqual(counties["230110"]["share_65_2010"], 9.87)

    def test_swapped_yili_rows_are_restored_from_the_2010_tables(self):
        seventh = [
            {},
            _row({0: "654002", 1: "新疆维吾尔自治区", 2: "伊犁哈萨克自治州", 3: "伊宁市", 4: 778047}),
            _row({0: "654003", 1: "新疆维吾尔自治区", 2: "伊犁哈萨克自治州", 3: "奎屯市", 4: 229122}),
        ]
        sixth = [
            {},
            _row({0: "  伊宁市", 1: "654002", 2: 166261, 11: 60443}),
            _row({0: "  奎屯市", 1: "654003", 2: 515082, 11: 160651}),
        ]
        data = self._process(sixth, seventh)
        counties = data["counties"]
        self.assertEqual(counties["654002"]["pop_2010"], 515082)
        self.assertEqual(counties["654003"]["pop_2010"], 166261)
        self.assertEqual(counties["654002"]["households_2010"], 160651)
        self.assertEqual(counties["654003"]["households_2010"], 60443)
        for code in ("654002", "654003"):
            self.assertEqual(counties[code]["pop_2010_source"], "sixth_census_bulletin_corrected")
            self.assertIn("对调", counties[code]["pop_2010_note"])

    def test_other_counties_keep_their_published_figures(self):
        seventh = [
            {},
            _row({0: "230102", 1: "黑龙江省", 2: "哈尔滨市", 3: "道里区", 4: 1097430}),
        ]
        sixth = [
            {},
            _row({0: "  道里区", 1: "230102", 2: 923762, 11: 300000}),
        ]
        data = self._process(sixth, seventh)
        county = data["counties"]["230102"]
        self.assertEqual(county["pop_2010"], 923762)
        self.assertEqual(county["pop_2010_source"], "census_2010_yearbook")
        self.assertNotIn("pop_2010_note", county)


if __name__ == "__main__":
    unittest.main()
