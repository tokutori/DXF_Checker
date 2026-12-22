"""配布アプリの自己試験。

合成 DXF ペアで等価判定とプレビュー構築を行い、結果を JSON へ書く。
Release ビルドでは凍結した実行ファイルに ``--self-test <path>`` を渡し、
この結果で配布物の動作を検証する。GUI は起動しない。
"""

from __future__ import annotations

import json
from pathlib import Path

from . import __version__
from .compare import Options, compare
from .dxf import parse_document
from .preview import build_preview

_ENTITIES = (
    # LWPOLYLINE（閉、bulge 付き）
    "  0\nLWPOLYLINE\n  5\n2B\n100\nAcDbEntity\n  8\nOUTLINE\n"
    "100\nAcDbPolyline\n 90\n4\n 70\n1\n"
    " 10\n0.0\n 20\n0.0\n 42\n0.2\n"
    " 10\n120.0\n 20\n0.0\n"
    " 10\n120.0\n 20\n35.0\n"
    " 10\n0.0\n 20\n35.0\n",
    # CIRCLE
    "  0\nCIRCLE\n  5\n3C\n  8\n0\n"
    " 10\n30.0\n 20\n17.5\n 30\n0.0\n 40\n8.0\n",
    # LINE
    "  0\nLINE\n  5\n1A\n  8\nGUIDE\n"
    " 10\n0.0\n 20\n0.0\n 30\n0.0\n"
    " 11\n120.0\n 21\n35.0\n 31\n0.0\n",
    # TEXT
    "  0\nTEXT\n  5\n4D\n  8\nTEXT\n"
    " 10\n45.0\n 20\n40.0\n 30\n0.0\n 40\n2.5\n  1\nDXF Checker\n",
)


def _dxf(entities) -> bytes:
    parts = [
        "  0\nSECTION\n  2\nHEADER\n",
        "  9\n$ACADVER\n  1\nAC1032\n  9\n$INSUNITS\n 70\n     4\n",
        "  0\nENDSEC\n",
        "  0\nSECTION\n  2\nENTITIES\n",
        *entities,
        "  0\nENDSEC\n  0\nEOF\n",
    ]
    return "".join(parts).encode("utf-8")


def run_self_test(report_path: str | Path) -> dict:
    """自己試験を実行し、結果を JSON ファイルへ書いて返す。"""
    data_a = _dxf(_ENTITIES)
    data_b = _dxf(tuple(reversed(_ENTITIES)))
    doc_a = parse_document(data_a)
    doc_b = parse_document(data_b)
    comparison = compare(data_a, data_b, doc_a, doc_b, Options())
    preview_a = build_preview(doc_a)
    preview_b = build_preview(doc_b)
    receipt = {
        "ok": (
            comparison.level == 1
            and preview_a.drawn_count == len(_ENTITIES)
            and preview_b.drawn_count == len(_ENTITIES)
            and preview_a.bounds is not None
            and preview_b.bounds is not None
        ),
        "version": __version__,
        "level": comparison.level,
        "entity_count": preview_a.entity_count,
        "drawn_count_a": preview_a.drawn_count,
        "drawn_count_b": preview_b.drawn_count,
        "bounds_a": list(preview_a.bounds) if preview_a.bounds else None,
        "bounds_b": list(preview_b.bounds) if preview_b.bounds else None,
    }
    Path(report_path).write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return receipt
