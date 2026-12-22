"""計測とスナップのテスト。"""

import math
import unittest

from dxf_checker.dxf import parse_document
from dxf_checker.measure import (
    format_angle_result,
    format_distance_result,
    format_shape_result,
    measure_angle,
    measure_distance,
    nearest_primitive,
    primitive_metrics,
    snap_point,
)
from dxf_checker.preview import build_preview

try:
    from tests.test_dxf_checker import circle, dxf, line, lwpolyline
except ModuleNotFoundError:  # discover -s tests で実行した場合
    from test_dxf_checker import circle, dxf, line, lwpolyline  # type: ignore[no-redef]


def arc(cx, cy, radius, start, end):
    return (
        "  0\nARC\n  5\n6F\n  8\n0\n"
        f" 10\n{cx}\n 20\n{cy}\n 30\n0.0\n 40\n{radius}\n"
        f" 50\n{start}\n 51\n{end}\n"
    )


def preview_of(entities):
    return build_preview(parse_document(dxf(entities)))


class TestMeasure(unittest.TestCase):
    def test_distance_and_angle(self):
        result = measure_distance((0, 0), (3, 4))
        self.assertAlmostEqual(result["distance"], 5)
        self.assertAlmostEqual(result["angle_deg"], math.degrees(math.atan2(4, 3)))
        self.assertIn("距離 5.000", format_distance_result(result))

        angle = measure_angle((10, 0), (0, 0), (0, 10))
        self.assertAlmostEqual(angle["angle_deg"], 90)
        self.assertIn("角度 90.000°", format_angle_result(angle))

    def test_snap_vertex_center_midpoint_segment(self):
        preview = preview_of([
            line(0, 0, 100, 0),
            circle(50, 50, 10),
        ])
        self.assertEqual(snap_point(preview, (1, 1), 3).kind, "vertex")
        center = snap_point(preview, (51, 49), 3)
        self.assertEqual(center.kind, "center")
        self.assertEqual(center.point, (50, 50))
        midpoint = snap_point(preview, (50, 1), 3)
        self.assertEqual(midpoint.kind, "midpoint")
        self.assertEqual(midpoint.point, (50, 0))
        segment = snap_point(preview, (25, 1), 3)
        self.assertEqual(segment.kind, "segment")
        self.assertEqual(segment.point, (25, 0))
        self.assertEqual(snap_point(preview, (25, 20), 3).kind, "free")

    def test_shape_metrics(self):
        preview = preview_of([
            lwpolyline([(0, 0), (120, 0), (120, 35), (0, 35)], closed=1),
            circle(30, 17.5, 8),
            arc(0, 0, 10, 0, 90),
            line(0, 0, 30, 40),
        ])
        by_shape = {p.shape: p for p in preview.primitives}
        rectangle = primitive_metrics(by_shape["polyline"])
        self.assertAlmostEqual(rectangle["perimeter"], 310)
        self.assertAlmostEqual(rectangle["area"], 4200)
        self.assertAlmostEqual(rectangle["centroid"][0], 60)
        self.assertAlmostEqual(rectangle["centroid"][1], 17.5)

        circle_metrics = primitive_metrics(by_shape["circle"])
        self.assertAlmostEqual(circle_metrics["radius"], 8)
        self.assertAlmostEqual(circle_metrics["diameter"], 16)
        self.assertAlmostEqual(circle_metrics["area"], math.pi * 64)
        self.assertIn("半径 8.000", format_shape_result(circle_metrics))

        arc_metrics = primitive_metrics(by_shape["arc"])
        self.assertAlmostEqual(arc_metrics["arc_length"], 5 * math.pi)
        self.assertAlmostEqual(arc_metrics["sweep_deg"], 90)

        line_metrics = primitive_metrics(by_shape["line"])
        self.assertAlmostEqual(line_metrics["length"], 50)

        nearest = nearest_primitive(preview, (60, 1), 3)
        self.assertIsNotNone(nearest)
        self.assertEqual(nearest[1].shape, "polyline")


if __name__ == "__main__":
    unittest.main()
