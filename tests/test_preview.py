"""DXF プレビュー用幾何変換のテスト。"""

import unittest

from dxf_checker.dxf import parse_document
from dxf_checker.preview import build_preview, fit_transform

try:
    from tests.test_dxf_checker import (
        SPLINE,
        circle,
        dxf,
        line,
        lwpolyline,
        text_entity,
    )
except ModuleNotFoundError:  # discover -s tests で実行した場合
    from test_dxf_checker import (  # type: ignore[no-redef]
        SPLINE,
        circle,
        dxf,
        line,
        lwpolyline,
        text_entity,
    )


def preview(data):
    return build_preview(parse_document(data))


class TestPreview(unittest.TestCase):
    def test_line_circle_text_bounds_and_counts(self):
        result = preview(
            dxf(
                [
                    line(0, 0, 10, 5, layer="OUTLINE"),
                    circle(20, 10, 5),
                    text_entity("二番翼-1", x=0, y=20),
                ]
            )
        )
        self.assertEqual(result.entity_count, 3)
        self.assertEqual(result.drawn_count, 3)
        self.assertEqual(result.unsupported_count, 0)
        self.assertEqual(len(result.primitives), 3)
        self.assertIsNotNone(result.bounds)
        min_x, min_y, max_x, max_y = result.bounds
        self.assertAlmostEqual(min_x, 0.0)
        self.assertAlmostEqual(min_y, 0.0)
        self.assertAlmostEqual(max_x, 25.0)
        self.assertGreater(max_y, 20.0)
        text = [p for p in result.primitives if p.kind == "text"][0]
        self.assertEqual(text.text, "二番翼-1")

    def test_positive_bulge_arcs_clockwise_from_chord(self):
        # (0,0)->(10,0)、bulge=1 は下側の半円である
        result = preview(
            dxf([lwpolyline([(0, 0), (10, 0)], closed=0, bulges=[1, 0])])
        )
        self.assertIsNotNone(result.bounds)
        _min_x, min_y, _max_x, max_y = result.bounds
        self.assertAlmostEqual(min_y, -5.0, places=6)
        self.assertAlmostEqual(max_y, 0.0, places=6)

    def test_arc_and_ellipse(self):
        arc = (
            "  0\nARC\n  5\n6F\n  8\n0\n"
            " 10\n0.0\n 20\n0.0\n 30\n0.0\n 40\n5.0\n"
            " 50\n0.0\n 51\n90.0\n"
        )
        ellipse = (
            "  0\nELLIPSE\n  5\n70\n  8\n0\n"
            " 10\n20.0\n 20\n0.0\n 30\n0.0\n"
            " 11\n10.0\n 21\n0.0\n 31\n0.0\n"
            " 40\n0.5\n 41\n0.0\n 42\n6.283185307179586\n"
        )
        result = preview(dxf([arc, ellipse]))
        self.assertEqual(result.drawn_count, 2)
        self.assertIsNotNone(result.bounds)
        min_x, min_y, max_x, max_y = result.bounds
        self.assertAlmostEqual(min_x, 0.0, places=6)
        self.assertAlmostEqual(min_y, -5.0, places=6)
        self.assertAlmostEqual(max_x, 30.0, places=6)
        self.assertAlmostEqual(max_y, 5.0, places=6)

    def test_spline_curve_endpoints(self):
        result = preview(dxf([SPLINE]))
        self.assertEqual(result.drawn_count, 1)
        points = result.primitives[0].points
        self.assertFalse(result.primitives[0].dashed)
        self.assertAlmostEqual(points[0][0], 0.0)
        self.assertAlmostEqual(points[0][1], 0.0)
        self.assertAlmostEqual(points[-1][0], 30.0)
        self.assertAlmostEqual(points[-1][1], 0.0)
        self.assertTrue(all(0.0 <= y <= 5.0 for _x, y in points))
        self.assertGreater(max(y for _x, y in points), 3.0)

    def test_insert_expansion_with_base_scale_and_rotation(self):
        block = (
            "  0\nBLOCK\n  5\n10\n  8\n0\n  2\nPART\n"
            " 10\n1.0\n 20\n1.0\n 30\n0.0\n"
            + line(1, 1, 11, 1, layer="0", extra=" 62\n     0\n")
            + "  0\nENDBLK\n  5\n11\n  8\n0\n"
        )
        insert = (
            "  0\nINSERT\n  5\n12\n  8\nPART_LAYER\n 62\n     1\n"
            "  2\nPART\n"
            " 10\n100.0\n 20\n50.0\n 30\n0.0\n"
            " 41\n2.0\n 42\n2.0\n 43\n1.0\n 50\n90.0\n"
        )
        result = preview(dxf([insert], blocks=block))
        self.assertEqual(result.entity_count, 1)
        self.assertEqual(result.drawn_count, 1)
        self.assertEqual(len(result.primitives), 1)
        primitive = result.primitives[0]
        self.assertEqual(primitive.layer, "PART_LAYER")
        self.assertEqual(primitive.color, "#e03131")
        self.assertAlmostEqual(primitive.points[0][0], 100.0)
        self.assertAlmostEqual(primitive.points[0][1], 50.0)
        self.assertAlmostEqual(primitive.points[1][0], 100.0)
        self.assertAlmostEqual(primitive.points[1][1], 70.0)

    def test_hidden_and_unsupported_entities_are_counted(self):
        hatch = (
            "  0\nHATCH\n  5\n80\n  8\n0\n"
            " 10\n0.0\n 20\n0.0\n 30\n0.0\n 70\n     1\n 71\n     0\n"
        )
        hidden = line(0, 0, 10, 0, extra=" 60\n     1\n")
        result = preview(dxf([hatch, hidden, line(0, 0, 1, 1)]))
        self.assertEqual(result.entity_count, 3)
        self.assertEqual(result.drawn_count, 1)
        self.assertEqual(result.unsupported_count, 1)
        self.assertEqual(result.hidden_count, 1)

    def test_mtext_formatting_is_stripped(self):
        mtext = (
            "  0\nMTEXT\n  5\n90\n  8\nTEXT\n"
            " 10\n0.0\n 20\n0.0\n 30\n0.0\n 40\n2.5\n 41\n100.0\n"
            "  1\n{\\fSimplex;二番翼\\P-1}\n"
        )
        result = preview(dxf([mtext]))
        self.assertEqual(result.primitives[0].text, "二番翼\n-1")

    def test_fit_transform_preserves_aspect_and_centers(self):
        transform = fit_transform((0.0, 0.0, 100.0, 10.0), 420, 220, padding=10)
        self.assertAlmostEqual(transform.scale, 4.0)
        center = transform.apply((50.0, 5.0))
        self.assertAlmostEqual(center[0], 210.0)
        self.assertAlmostEqual(center[1], 110.0)
        # Y 軸は画面上で上向きである
        self.assertLess(
            transform.apply((50.0, 10.0))[1],
            transform.apply((50.0, 0.0))[1],
        )
        world = transform.inverse(center)
        self.assertAlmostEqual(world[0], 50.0)
        self.assertAlmostEqual(world[1], 5.0)


if __name__ == "__main__":
    unittest.main()
