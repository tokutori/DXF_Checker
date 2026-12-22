"""Release 配布物の自己試験とバージョンのテスト。"""

import json
from pathlib import Path
import tempfile
import unittest

from dxf_checker import __version__
from dxf_checker.build_app import _receipt_ok
from dxf_checker.self_test import run_self_test


class TestRelease(unittest.TestCase):
    def test_version(self):
        self.assertEqual(__version__, "0.3.0")

    def test_self_test_receipt(self):
        with tempfile.TemporaryDirectory() as temporary:
            report = Path(temporary) / "self-test.json"
            receipt = run_self_test(report)
            self.assertTrue(receipt["ok"])
            self.assertEqual(receipt["level"], 1)
            self.assertEqual(receipt["drawn_count_a"], 4)
            self.assertEqual(receipt["drawn_count_b"], 4)
            self.assertTrue(_receipt_ok(receipt))
            saved = json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(saved, receipt)


if __name__ == "__main__":
    unittest.main()
