"""ウェブ版（Pyodide）から呼ぶ JSON API。

ブラウザ側 JavaScript が DXF のバイト列を渡し、判定結果とプレビュー用
プリミティブを JSON 文字列で受け取る。判定・プレビュー本体はローカル版と
同じ compare / preview モジュールを用いる。
"""

from __future__ import annotations

import json
from dataclasses import asdict

from . import __version__
from .compare import Options, compare, diff_entity_indices, format_report
from .dxf import parse_document
from .preview import Preview, build_preview


def _preview_payload(preview: Preview) -> dict:
    return {
        "primitives": [asdict(primitive) for primitive in preview.primitives],
        "bounds": list(preview.bounds) if preview.bounds else None,
        "entity_count": preview.entity_count,
        "drawn_count": preview.drawn_count,
        "unsupported_count": preview.unsupported_count,
        "hidden_count": preview.hidden_count,
        "truncated_count": preview.truncated_count,
    }


def preview_payload(data: bytes) -> dict:
    """DXF 1ファイル分のプレビューとファイル情報を返す。"""
    doc = parse_document(bytes(data))
    by_type: dict[str, int] = {}
    by_layer: dict[str, int] = {}
    for entity in doc.entities:
        if entity.context != "":
            continue
        by_type[entity.type] = by_type.get(entity.type, 0) + 1
        layer = entity.layer()
        by_layer[layer] = by_layer.get(layer, 0) + 1
    return {
        "version": __version__,
        "preview": _preview_payload(build_preview(doc)),
        "info": {
            "acadver": doc.acadver,
            "insunits": doc.insunits,
            "entity_count": sum(by_type.values()),
            "by_type": by_type,
            "by_layer": by_layer,
        },
    }


def analyze_payload(
    data_a: bytes,
    data_b: bytes,
    name_a: str,
    name_b: str,
    tol: float = 0.001,
    ignore_layer: bool = False,
    ignore_text: bool = False,
    ignore_attrs: bool = False,
) -> dict:
    """2ファイルの判定結果、差分報告、両プレビューを返す。"""
    data_a = bytes(data_a)
    data_b = bytes(data_b)
    doc_a = parse_document(data_a)
    doc_b = parse_document(data_b)
    opts = Options(
        tol=float(tol),
        ignore_layer=bool(ignore_layer),
        ignore_text=bool(ignore_text),
        ignore_attrs=bool(ignore_attrs),
    )
    comparison = compare(data_a, data_b, doc_a, doc_b, opts)
    if comparison.level == 0:
        verdict = "等しい（レベル0：バイト列が完全一致）"
    elif comparison.level == 1:
        verdict = "等しい（レベル1：正規化一致）"
    elif comparison.level == 2:
        verdict = "等しい（レベル2：幾何等価）"
    else:
        verdict = "等しくない"
    return {
        "version": __version__,
        "equal": comparison.equal,
        "level": comparison.level,
        "verdict": verdict,
        "report": format_report(
            comparison, name_a, name_b, opts, doc_a, doc_b
        ),
        "preview_a": _preview_payload(build_preview(doc_a)),
        "preview_b": _preview_payload(build_preview(doc_b)),
        "diff_a": diff_entity_indices(doc_a, comparison.result.only_a),
        "diff_b": diff_entity_indices(doc_b, comparison.result.only_b),
        "diff_count_a": len(comparison.result.only_a),
        "diff_count_b": len(comparison.result.only_b),
    }


def preview_json(data: bytes) -> str:
    return json.dumps(preview_payload(data), ensure_ascii=False)


def analyze_json(
    data_a: bytes,
    data_b: bytes,
    name_a: str,
    name_b: str,
    tol: float = 0.001,
    ignore_layer: bool = False,
    ignore_text: bool = False,
    ignore_attrs: bool = False,
) -> str:
    return json.dumps(
        analyze_payload(
            data_a,
            data_b,
            name_a,
            name_b,
            tol,
            ignore_layer,
            ignore_text,
            ignore_attrs,
        ),
        ensure_ascii=False,
    )
