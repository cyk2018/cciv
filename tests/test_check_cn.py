import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def source(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


class ChinaCheckCommandTests(unittest.TestCase):
    def test_pipeline_check_accepts_the_national_data_contract(self):
        import os
        import subprocess
        import sys

        env = {**os.environ, "PYTHONPATH": "."}
        result = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "pipeline", "check"],
            cwd=ROOT, env=env, text=True, encoding="utf-8", capture_output=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("China data contracts", result.stdout)
        self.assertIn("0 fail", result.stdout)

    def test_the_checker_covers_every_web_data_file(self):
        text = source("pipeline/check_cn.py")
        for name in ("world.json", "cities.json", "states.json", "nation.json", "lenses.json",
                     "sources.json", "counties.json", "citizens.json", "districts.json",
                     "disasters.json", "infrastructure.json", "military.json", "trade.json",
                     "wonders.json", "resources.json"):
            self.assertIn(f'"{name}"', text, name)


if __name__ == "__main__":
    unittest.main()
