"""コマンドラインインターフェース。

終了コードは 0=等しい、1=等しくない、2=エラーである。
"""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .compare import Options, compare, format_report
from .dxf import DxfError, parse_document, read_bytes


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dxf_checker",
        description="2つの DXF が真に等しいかを判定する。",
    )
    parser.add_argument("file_a", help="比較対象 A の DXF ファイル")
    parser.add_argument("file_b", help="比較対象 B の DXF ファイル")
    parser.add_argument(
        "--tol",
        type=float,
        default=0.001,
        help="座標の許容差（DXF 単位、通常 mm。既定 0.001）",
    )
    parser.add_argument(
        "--ignore-layer", action="store_true", help="レイヤ名を無視する"
    )
    parser.add_argument(
        "--ignore-text",
        action="store_true",
        help="TEXT / MTEXT を無視する",
    )
    parser.add_argument(
        "--ignore-attrs",
        action="store_true",
        help="色・線種・線の太さ等の属性を無視する",
    )
    parser.add_argument(
        "--json", action="store_true", help="結果を JSON で出力する"
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    return parser


def run(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.tol <= 0:
        print("エラー: --tol は正の値でなければならない。", file=sys.stderr)
        return 2
    opts = Options(
        tol=args.tol,
        ignore_layer=args.ignore_layer,
        ignore_text=args.ignore_text,
        ignore_attrs=args.ignore_attrs,
    )
    try:
        data_a = read_bytes(args.file_a)
        data_b = read_bytes(args.file_b)
        doc_a = parse_document(data_a)
        doc_b = parse_document(data_b)
    except (OSError, DxfError) as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 2

    comp = compare(data_a, data_b, doc_a, doc_b, opts)
    if args.json:
        payload = {
            "equal": comp.equal,
            "level": comp.level,
            "byte_identical": comp.byte_identical,
            "warnings": comp.warnings,
            "entities_a": comp.total_a,
            "entities_b": comp.total_b,
            "matched": len(comp.result.matched),
            "only_a": len(comp.result.only_a),
            "only_b": len(comp.result.only_b),
            "max_deviation": comp.result.max_deviation,
            "tol": opts.tol,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(
            format_report(comp, args.file_a, args.file_b, opts, doc_a, doc_b)
        )
    return 0 if comp.equal else 1


if __name__ == "__main__":
    raise SystemExit(run())
