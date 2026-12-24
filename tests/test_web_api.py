"""ウェブ版 JSON API のテスト。"""

import json
import unittest

from dxf_checker.web_api import analyze_json, analyze_payload, preview_json

try:
    from tests.test_dxf_checker import circle, dxf, line, lwpolyline, text_entity
except ModuleNotFoundError:  # discover -s tests で実行した場合
    from test_dxf_checker import (  # type: ignore[no-redef]
        circle,
        dxf,
        line,
        lwpolyline,
        text_entity,
    )


ENTITIES = [
    lwpolyline([(0, 0), (120, 0), (120, 35), (0, 35)], closed=1,
               bulges=[0.2, 0, 0, 0]),
    circle(30, 17.5, 8),
    line(0, 0, 120, 35, layer="GUIDE"),
    text_entity("二番翼-1", x=45, y=40),
]


class TestWebApi(unittest.TestCase):
    def test_preview_json(self):
        payload = json.loads(preview_json(dxf(ENTITIES)))
        self.assertEqual(payload["version"], "0.5.1")
        preview = payload["preview"]
        self.assertEqual(preview["entity_count"], 4)
        self.assertEqual(preview["drawn_count"], 4)
        self.assertEqual(len(preview["primitives"]), 4)
        self.assertIsNotNone(preview["bounds"])
        self.assertEqual(
            [p["entity_index"] for p in preview["primitives"]], [0, 1, 2, 3]
        )
        info = payload["info"]
        self.assertEqual(info["entity_count"], 4)
        self.assertEqual(info["by_type"]["CIRCLE"], 1)
        self.assertEqual(info["by_layer"]["GUIDE"], 1)

    def test_analyze_payload_and_json(self):
        data_a = dxf(ENTITIES)
        data_b = dxf(list(reversed(ENTITIES)))
        payload = analyze_payload(data_a, data_b, "a.dxf", "b.dxf")
        self.assertTrue(payload["equal"])
        self.assertEqual(payload["level"], 1)
        self.assertIn("レベル1", payload["verdict"])
        self.assertIn("判定:", payload["report"])
        self.assertEqual(payload["preview_a"]["drawn_count"], 4)
        self.assertEqual(payload["preview_b"]["drawn_count"], 4)
        # JSON 文字列として往復できる
        round_trip = json.loads(
            analyze_json(data_a, data_b, "a.dxf", "b.dxf", 0.001,
                         False, False, False)
        )
        self.assertEqual(round_trip["level"], 1)
        self.assertEqual(payload["diff_a"], [])
        self.assertEqual(payload["diff_b"], [])

    def test_analyze_diff_indices(self):
        changed = list(ENTITIES)
        changed[1] = circle(38, 17.5, 11)
        changed.append(line(0, 35, 120, 0, layer="GUIDE"))
        payload = analyze_payload(
            dxf(ENTITIES), dxf(changed), "a.dxf", "b.dxf"
        )
        self.assertFalse(payload["equal"])
        self.assertEqual(payload["diff_count_a"], 1)
        self.assertEqual(payload["diff_count_b"], 2)
        self.assertEqual(payload["diff_a"], [1])
        self.assertEqual(payload["diff_b"], [1, 4])


if __name__ == "__main__":
    unittest.main()
