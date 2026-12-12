"""合成 DXF ペアによる判定テスト。"""

import unittest

from dxf_checker.compare import Options, compare
from dxf_checker.dxf import DxfError, parse_document


def dxf(entities, header=None, blocks=""):
    """entities は実体文字列の列。最小構成の ASCII DXF を組み立てる。"""
    if header is None:
        header = "  9\n$ACADVER\n  1\nAC1032\n  9\n$INSUNITS\n 70\n     4\n"
    parts = [
        "  0\nSECTION\n  2\nHEADER\n",
        header,
        "  0\nENDSEC\n",
    ]
    if blocks:
        parts.append("  0\nSECTION\n  2\nBLOCKS\n")
        parts.append(blocks)
        parts.append("  0\nENDSEC\n")
    parts.append("  0\nSECTION\n  2\nENTITIES\n")
    parts.extend(entities)
    parts.append("  0\nENDSEC\n  0\nEOF\n")
    return "".join(parts).encode("utf-8")


def line(x1, y1, x2, y2, layer="0", handle="1A", extra=""):
    return (
        f"  0\nLINE\n  5\n{handle}\n  8\n{layer}\n{extra}"
        f" 10\n{x1}\n 20\n{y1}\n 30\n0.0\n"
        f" 11\n{x2}\n 21\n{y2}\n 31\n0.0\n"
    )


def lwpolyline(points, closed=1, layer="OUTLINE", bulges=None):
    out = [
        f"  0\nLWPOLYLINE\n  5\n2B\n100\nAcDbEntity\n  8\n{layer}\n"
        f"100\nAcDbPolyline\n 90\n{len(points)}\n 70\n{closed}\n"
    ]
    for idx, (x, y) in enumerate(points):
        out.append(f" 10\n{x}\n 20\n{y}\n")
        if bulges and bulges[idx]:
            out.append(f" 42\n{bulges[idx]}\n")
    return "".join(out)


def circle(cx, cy, r, layer="0"):
    return (
        f"  0\nCIRCLE\n  5\n3C\n  8\n{layer}\n"
        f" 10\n{cx}\n 20\n{cy}\n 30\n0.0\n 40\n{r}\n"
    )


def text_entity(s, x=0.0, y=0.0, layer="TEXT"):
    return (
        f"  0\nTEXT\n  5\n4D\n  8\n{layer}\n"
        f" 10\n{x}\n 20\n{y}\n 30\n0.0\n 40\n2.5\n  1\n{s}\n"
    )


SPLINE = (
    "  0\nSPLINE\n  5\n5E\n  8\nOUTLINE\n"
    " 70\n     8\n 71\n     3\n 72\n     8\n 73\n     4\n 74\n     0\n"
    " 40\n0.0\n 40\n0.0\n 40\n0.0\n 40\n0.0\n"
    " 40\n1.0\n 40\n1.0\n 40\n1.0\n 40\n1.0\n"
    " 10\n0.0\n 20\n0.0\n 30\n0.0\n"
    " 10\n10.0\n 20\n5.0\n 30\n0.0\n"
    " 10\n20.0\n 20\n5.0\n 30\n0.0\n"
    " 10\n30.0\n 20\n0.0\n 30\n0.0\n"
)

SPLINE_REVERSED = (
    "  0\nSPLINE\n  5\n5E\n  8\nOUTLINE\n"
    " 70\n     8\n 71\n     3\n 72\n     8\n 73\n     4\n 74\n     0\n"
    " 40\n0.0\n 40\n0.0\n 40\n0.0\n 40\n0.0\n"
    " 40\n1.0\n 40\n1.0\n 40\n1.0\n 40\n1.0\n"
    " 10\n30.0\n 20\n0.0\n 30\n0.0\n"
    " 10\n20.0\n 20\n5.0\n 30\n0.0\n"
    " 10\n10.0\n 20\n5.0\n 30\n0.0\n"
    " 10\n0.0\n 20\n0.0\n 30\n0.0\n"
)


def judge(data_a, data_b, **kwargs):
    opts = Options(**kwargs)
    return compare(
        data_a, data_b, parse_document(data_a), parse_document(data_b), opts
    )


class TestLevels(unittest.TestCase):
    def test_byte_identical(self):
        data = dxf([line(0, 0, 10, 10)])
        self.assertEqual(judge(data, data).level, 0)

    def test_entity_order_and_handle(self):
        a = dxf([line(0, 0, 10, 10, handle="1A"),
                 circle(5, 5, 2.5)])
        b = dxf([circle(5, 5, 2.5),
                 line(0, 0, 10, 10, handle="FF")])
        self.assertEqual(judge(a, b).level, 1)

    def test_number_format(self):
        a = dxf([line("0.0", "0.00", "10.0", "1e1")])
        b = dxf([line("0", "0", "10.00", "10.0")])
        self.assertEqual(judge(a, b).level, 1)

    def test_header_difference_only(self):
        a = dxf([line(0, 0, 10, 10)])
        b = dxf(
            [line(0, 0, 10, 10)],
            header="  9\n$ACADVER\n  1\nAC1015\n  9\n$INSUNITS\n 70\n     4\n"
                   "  9\n$TDCREATE\n 40\n2460000.5\n",
        )
        self.assertEqual(judge(a, b).level, 1)

    def test_line_endpoint_swap_is_level2(self):
        a = dxf([line(0, 0, 10, 10)])
        b = dxf([line(10, 10, 0, 0)])
        self.assertEqual(judge(a, b).level, 2)

    def test_polyline_rotation_and_reverse(self):
        pts = [(0, 0), (10, 0), (10, 10), (0, 10)]
        a = dxf([lwpolyline(pts)])
        rotated = [(10, 10), (0, 10), (0, 0), (10, 0)]
        self.assertEqual(judge(a, dxf([lwpolyline(rotated)])).level, 2)
        reversed_pts = [(0, 0), (0, 10), (10, 10), (10, 0)]
        self.assertEqual(judge(a, dxf([lwpolyline(reversed_pts)])).level, 2)

    def test_polyline_bulge_reverse(self):
        pts = [(0, 0), (10, 0), (10, 10)]
        a = dxf([lwpolyline(pts, closed=0, bulges=[0.5, 0, 0])])
        # 反転: 区間 (10,10)->(10,0) bulge 0、(10,0)->(0,0) bulge -0.5
        b = dxf([lwpolyline([(10, 10), (10, 0), (0, 0)],
                             closed=0, bulges=[0, -0.5, 0])])
        self.assertEqual(judge(a, b).level, 2)
        # bulge の符号が同じままでは等しくない
        c = dxf([lwpolyline([(10, 10), (10, 0), (0, 0)],
                             closed=0, bulges=[0, 0.5, 0])])
        self.assertEqual(judge(a, c).level, -1)

    def test_tolerance(self):
        a = dxf([line(0, 0, 10, 10)])
        b = dxf([line(0, 0, 10.01, 10)])
        self.assertEqual(judge(a, b, tol=0.001).level, -1)
        self.assertEqual(judge(a, b, tol=0.1).level, 1)

    def test_quantization_boundary(self):
        # 量子化境界を跨いでも許容差内なら一致する
        a = dxf([line(0.0004, 0, 10, 10)])
        b = dxf([line(0.0006, 0, 10, 10)])
        self.assertEqual(judge(a, b, tol=0.001).level, 1)

    def test_layer_difference(self):
        a = dxf([line(0, 0, 10, 10, layer="OUTLINE")])
        b = dxf([line(0, 0, 10, 10, layer="GUIDE")])
        self.assertEqual(judge(a, b).level, -1)
        self.assertEqual(judge(a, b, ignore_layer=True).level, 1)

    def test_added_entity(self):
        a = dxf([line(0, 0, 10, 10)])
        b = dxf([line(0, 0, 10, 10), circle(5, 5, 2.5)])
        comp = judge(a, b)
        self.assertEqual(comp.level, -1)
        self.assertEqual(len(comp.result.only_b), 1)
        self.assertEqual(comp.result.only_b[0].kind, "CIRCLE")

    def test_spline(self):
        a = dxf([SPLINE])
        same = SPLINE.replace("  5\n5E", "  5\n9A")
        self.assertEqual(judge(a, dxf([same])).level, 1)
        self.assertEqual(judge(a, dxf([SPLINE_REVERSED])).level, 2)

    def test_text(self):
        a = dxf([text_entity("二番翼-1")])
        b = dxf([text_entity("二番翼-2")])
        self.assertEqual(judge(a, b).level, -1)
        self.assertEqual(judge(a, b, ignore_text=True).level, 1)

    def test_attrs(self):
        a = dxf([line(0, 0, 10, 10, extra=" 62\n     1\n")])
        b = dxf([line(0, 0, 10, 10, extra=" 62\n     2\n")])
        self.assertEqual(judge(a, b).level, -1)
        self.assertEqual(judge(a, b, ignore_attrs=True).level, 1)

    def test_arc_angle_wrap(self):
        def arc(start, end):
            return (
                "  0\nARC\n  5\n6F\n  8\n0\n"
                " 10\n0.0\n 20\n0.0\n 30\n0.0\n 40\n5.0\n"
                f" 50\n{start}\n 51\n{end}\n"
            )
        a = dxf([arc(350.0, 10.0)])
        b = dxf([arc(-10.0, 370.0)])
        self.assertEqual(judge(a, b).level, 2)

    def test_insert_and_block_definition(self):
        block = (
            "  0\nBLOCK\n  5\n10\n  8\n0\n  2\nPART\n"
            " 10\n0.0\n 20\n0.0\n 30\n0.0\n"
            + line(0, 0, 10, 0)
            + "  0\nENDBLK\n  5\n11\n  8\n0\n"
        )
        insert = (
            "  0\nINSERT\n  5\n12\n  8\n0\n  2\nPART\n"
            " 10\n100.0\n 20\n50.0\n 30\n0.0\n"
        )
        a = dxf([insert], blocks=block)
        self.assertEqual(judge(a, a).level, 0)
        # ブロック定義内の形状が違えば等しくない
        block2 = block.replace(" 11\n10\n", " 11\n12\n")
        b = dxf([insert], blocks=block2)
        self.assertEqual(judge(a, b).level, -1)

    def test_insunits_warning(self):
        a = dxf([line(0, 0, 10, 10)])
        b = dxf(
            [line(0, 0, 10, 10)],
            header="  9\n$ACADVER\n  1\nAC1032\n  9\n$INSUNITS\n 70\n     1\n",
        )
        comp = judge(a, b)
        self.assertTrue(any("INSUNITS" in w for w in comp.warnings))

    def test_binary_dxf_rejected(self):
        data = b"AutoCAD Binary DXF\x1a\x00" + b"\x00" * 100
        with self.assertRaises(DxfError):
            parse_document(data)

    def test_old_style_polyline(self):
        def polyline(points, closed=1):
            out = [
                "  0\nPOLYLINE\n  5\n70\n  8\nOUTLINE\n"
                f" 66\n     1\n 70\n{closed}\n"
                " 10\n0.0\n 20\n0.0\n 30\n0.0\n"
            ]
            for x, y in points:
                out.append(
                    "  0\nVERTEX\n  5\n71\n  8\nOUTLINE\n"
                    f" 10\n{x}\n 20\n{y}\n 30\n0.0\n"
                )
            out.append("  0\nSEQEND\n  5\n72\n  8\nOUTLINE\n")
            return "".join(out)

        pts = [(0, 0), (10, 0), (10, 10), (0, 10)]
        a = dxf([polyline(pts)])
        rotated = [(10, 0), (10, 10), (0, 10), (0, 0)]
        self.assertEqual(judge(a, dxf([polyline(rotated)])).level, 2)

    def test_unknown_entity_fallback(self):
        hatch = (
            "  0\nHATCH\n  5\n80\n  8\n0\n"
            " 10\n0.0\n 20\n0.0\n 30\n0.0\n 70\n     1\n 71\n     0\n"
        )
        a = dxf([hatch])
        same = hatch.replace("  5\n80", "  5\n81")
        self.assertEqual(judge(a, dxf([same])).level, 1)
        other = hatch.replace("70\n     1", "70\n     0")
        self.assertEqual(judge(a, dxf([other])).level, -1)

    def test_max_deviation_reported(self):
        a = dxf([line(0, 0, 10, 10)])
        b = dxf([line(0, 0, 10.0005, 10)])
        comp = judge(a, b, tol=0.001)
        self.assertEqual(comp.level, 1)
        self.assertAlmostEqual(comp.result.max_deviation, 0.0005, places=9)


if __name__ == "__main__":
    unittest.main()
