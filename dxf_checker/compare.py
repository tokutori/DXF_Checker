"""2つの DXF の等価判定。

判定レベルは次のとおりである。
  レベル0: バイト列が完全一致する。
  レベル1: 正規化一致。ヘッダ、ハンドル、実体順序、空白・改行、
           数値表記の差を無視し、実体の多重集合として一致する。
           座標は許容差以内で一致すればよい。
  レベル2: 幾何等価。レベル1に加え、ポリラインの始点回転・向き反転、
           LINE の端点入替、ARC・ELLIPSE・SPLINE の等価表現を同一視する。

TABLES 節（レイヤ定義など）と OBJECTS 節は比較対象外である。
INSERT はブロック名・挿入点・尺度・回転のみを比較し、展開はしない。
ただしユーザー定義ブロックの定義実体は別途比較する。
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .dxf import DxfDocument, Entity

# 常に無視するコード: ハンドル、所有者、サブクラス、拡張データ
IGNORED_CODES = {5, 100, 102, 330, 360}
# 属性コード（--ignore-attrs で無視する）: 線種、線種尺度、可視性、色、
# 線の太さ、トゥルーカラー、透明度、文字スタイル
ATTR_CODES = {6, 7, 48, 60, 62, 370, 420, 430, 440}
TEXT_TYPES = {"TEXT", "MTEXT"}


@dataclass
class Options:
    tol: float = 0.001
    ignore_layer: bool = False
    ignore_text: bool = False
    ignore_attrs: bool = False


def _is_float_code(code: int) -> bool:
    return (
        10 <= code <= 59
        or 110 <= code <= 149
        or 210 <= code <= 239
        or 460 <= code <= 469
        or 1010 <= code <= 1059
    )


def _is_int_code(code: int) -> bool:
    return (
        60 <= code <= 99
        or 160 <= code <= 179
        or 270 <= code <= 299
        or 370 <= code <= 389
        or 400 <= code <= 409
        or 420 <= code <= 429
        or 440 <= code <= 459
        or 1060 <= code <= 1071
    )


def _f(entity: Entity, code: int, default: float = 0.0) -> float:
    raw = entity.first(code)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _i(entity: Entity, code: int, default: int = 0) -> int:
    raw = entity.first(code)
    if raw is None:
        return default
    try:
        return int(float(raw))
    except ValueError:
        return default


def _point(entity: Entity, base: int) -> tuple[float, float, float]:
    return (
        _f(entity, base),
        _f(entity, base + 10),
        _f(entity, base + 20),
    )


def _quantize(value: float, tol: float) -> int:
    return int(round(value / tol))


def _norm_value(code: int, raw: str, tol: float):
    """非幾何コードの値を正規化する。"""
    if _is_float_code(code):
        try:
            return ("f", _quantize(float(raw), tol))
        except ValueError:
            return ("s", raw.strip())
    if _is_int_code(code):
        try:
            return ("i", int(float(raw)))
        except ValueError:
            return ("s", raw.strip())
    if code in (1, 3):
        # 文字内容は前後の空白も含めてそのまま比較する
        return ("s", raw)
    return ("s", raw.strip())


@dataclass
class Canon:
    """実体の正規形。geom は float を含む入れ子タプルである。"""

    kind: str
    context: str
    layer: str | None
    attrs: tuple
    other: tuple
    geom: tuple
    source: Entity

    def shape(self):
        return _shape(self.geom)

    def coarse_shape(self):
        if self.kind in ("LWPOLYLINE", "POLYLINE"):
            return (self.geom[0], len(self.geom[2]))
        if self.kind == "SPLINE":
            degree, flags, knots, weights, ctrl, fit, tangents = self.geom
            return (
                degree,
                flags,
                len(knots),
                len(weights),
                len(ctrl),
                len(fit),
                len(tangents),
            )
        return self.shape()

    def key(self, tol: float):
        return (
            self.kind,
            self.context,
            self.layer,
            self.attrs,
            self.other,
            self.shape(),
            tuple(_quantize(v, tol) for v in _flatten(self.geom)),
        )

    def bucket_key(self):
        return (
            self.kind,
            self.context,
            self.layer,
            self.attrs,
            self.other,
            self.coarse_shape(),
        )

    def representative(self) -> tuple[float, float, float] | None:
        floats = _flatten(self.geom)
        if len(floats) >= 2:
            z = floats[2] if len(floats) >= 3 else 0.0
            return (floats[0], floats[1], z)
        return None


def _shape(geom):
    if isinstance(geom, float):
        return None
    if isinstance(geom, tuple):
        return tuple(_shape(g) for g in geom)
    return geom


def _flatten(geom) -> list[float]:
    if isinstance(geom, float):
        return [geom]
    if isinstance(geom, tuple):
        out: list[float] = []
        for g in geom:
            out.extend(_flatten(g))
        return out
    return []


def _split_codes(entity: Entity, opts: Options, geom_codes: set[int]):
    """コード列を (layer, attrs, other) に分ける。geom_codes は除外する。"""
    layer = None if opts.ignore_layer else entity.layer()
    attrs: list = []
    other: list = []
    for code, raw in entity.codes:
        if code == 0 or code in IGNORED_CODES or code >= 1000:
            continue
        if code == 8:
            continue
        if code in geom_codes:
            continue
        entry = (code, _norm_value(code, raw, opts.tol))
        if code in ATTR_CODES:
            if not opts.ignore_attrs:
                attrs.append(entry)
        else:
            other.append(entry)
    return layer, tuple(sorted(attrs)), tuple(sorted(other))


def _lwpolyline_vertices(entity: Entity):
    """LWPOLYLINE の頂点列 (x, y, bulge, 開始幅, 終了幅) を返す。"""
    const_width = _f(entity, 43)
    verts: list[list[float]] = []
    for code, raw in entity.codes:
        if code == 10:
            verts.append([float(raw), 0.0, 0.0, const_width, const_width])
        elif verts and code == 20:
            verts[-1][1] = float(raw)
        elif verts and code == 42:
            verts[-1][2] = float(raw)
        elif verts and code == 40:
            verts[-1][3] = float(raw)
        elif verts and code == 41:
            verts[-1][4] = float(raw)
    return tuple(tuple(v) for v in verts)


def _polyline_vertices(entity: Entity):
    verts = []
    for v in entity.vertices:
        x, y, z = _point(v, 10)
        verts.append((x, y, z, _f(v, 42), _f(v, 40), _f(v, 41)))
    return tuple(verts)


def _reverse_vertices(verts: tuple, closed: bool) -> tuple:
    """頂点列を反転する。bulge は符号反転し、幅は開始・終了を入替える。

    頂点 i の bulge・幅は区間 i→i+1 に属する。反転後の区間 j は
    元の区間 (n-2-j)（閉じた場合は (-j-1) mod n）の逆向きである。
    """
    n = len(verts)
    if n == 0:
        return verts
    dim = len(verts[0]) - 3  # 座標の次元数（2 または 3）
    out = []
    for j in range(n):
        src = verts[(-j) % n] if closed else verts[n - 1 - j]
        if closed:
            seg = verts[(-j - 1) % n]
            bulge, sw, ew = -seg[dim], seg[dim + 2], seg[dim + 1]
        elif j < n - 1:
            seg = verts[n - 2 - j]
            bulge, sw, ew = -seg[dim], seg[dim + 2], seg[dim + 1]
        else:
            bulge, sw, ew = 0.0, 0.0, 0.0
        out.append(tuple(src[:dim]) + (bulge, sw, ew))
    return tuple(out)


def _polyline_candidates(verts: tuple, closed: bool):
    """レベル2で同一視する頂点列の候補を列挙する。"""
    yield verts
    rev = _reverse_vertices(verts, closed)
    yield rev
    if closed and len(verts) > 1:
        for base in (verts, rev):
            for k in range(1, len(base)):
                yield base[k:] + base[:k]


def _geom_key(geom, tol: float):
    return (_shape(geom), tuple(_quantize(v, tol) for v in _flatten(geom)))


def canonicalize(entity: Entity, opts: Options, level: int) -> Canon:
    """実体を正規形へ変換する。level は 1 または 2。"""
    kind = entity.type
    geom: tuple = ()
    geom_codes: set[int] = set()

    if kind == "LINE":
        p1, p2 = _point(entity, 10), _point(entity, 11)
        if level >= 2 and p2 < p1:
            p1, p2 = p2, p1
        geom = (p1, p2)
        geom_codes = {10, 20, 30, 11, 21, 31}
    elif kind == "POINT":
        geom = (_point(entity, 10),)
        geom_codes = {10, 20, 30}
    elif kind == "CIRCLE":
        geom = (_point(entity, 10), _f(entity, 40))
        geom_codes = {10, 20, 30, 40}
    elif kind == "ARC":
        start, end = _f(entity, 50), _f(entity, 51)
        if level >= 2:
            start %= 360.0
            end %= 360.0
        geom = (_point(entity, 10), _f(entity, 40), start, end)
        geom_codes = {10, 20, 30, 40, 50, 51}
    elif kind == "ELLIPSE":
        center = _point(entity, 10)
        major = _point(entity, 11)
        ratio = _f(entity, 40)
        start, end = _f(entity, 41), _f(entity, 42)
        if level >= 2:
            # 長軸ベクトルの符号を正規化し、媒介変数を追随させる
            for comp in major:
                if abs(comp) > 1e-12:
                    if comp < 0:
                        major = tuple(-c for c in major)
                        start += math.pi
                        end += math.pi
                    break
            start %= 2 * math.pi
            end %= 2 * math.pi
            if abs(end - start) < 1e-12:
                start, end = 0.0, 2 * math.pi
        geom = (center, major, ratio, start, end)
        geom_codes = {10, 20, 30, 11, 21, 31, 40, 41, 42}
    elif kind == "LWPOLYLINE":
        closed = _i(entity, 70) & 1
        verts = _lwpolyline_vertices(entity)
        if level >= 2:
            verts = min(
                _polyline_candidates(verts, bool(closed)),
                key=lambda vs: _geom_key(vs, opts.tol),
            )
        geom = (closed, _f(entity, 38), verts)
        geom_codes = {10, 20, 40, 41, 42, 38, 70, 43, 90}
        layer, attrs, other = _split_codes(entity, opts, geom_codes)
        rest_flags = _i(entity, 70) & ~1
        if rest_flags:
            other = tuple(sorted(other + ((70, ("i", rest_flags)),)))
        return Canon(kind, entity.context, layer, attrs, other, geom, entity)
    elif kind == "POLYLINE" and not (_i(entity, 70) & 0x18):
        # ポリフェースメッシュ（16）・ポリゴンメッシュ（8）は生比較へ回す
        closed = _i(entity, 70) & 1
        verts = _polyline_vertices(entity)
        if level >= 2:
            verts = min(
                _polyline_candidates(verts, bool(closed)),
                key=lambda vs: _geom_key(vs, opts.tol),
            )
        vflags = tuple(_i(v, 70) for v in entity.vertices)
        geom = (closed, _f(entity, 38), verts, vflags)
        geom_codes = {10, 20, 30, 38, 70}
        layer, attrs, other = _split_codes(entity, opts, geom_codes)
        rest_flags = _i(entity, 70) & ~1
        if rest_flags:
            other = tuple(sorted(other + ((70, ("i", rest_flags)),)))
        return Canon(kind, entity.context, layer, attrs, other, geom, entity)
    elif kind == "SPLINE":
        knots = tuple(float(v) for v in entity.values(40))
        weights = tuple(float(v) for v in entity.values(41))
        ctrl = _points_from(entity, 10)
        fit = _points_from(entity, 11)
        tangents: tuple = ()
        if entity.first(12) is not None or entity.first(13) is not None:
            tangents = (_point(entity, 12), _point(entity, 13))
        geom = (
            _i(entity, 71),
            _i(entity, 70),
            knots,
            weights,
            ctrl,
            fit,
            tangents,
        )
        if level >= 2:
            rev = _reverse_spline(geom)
            geom = min((geom, rev), key=lambda g: _geom_key(g, opts.tol))
        geom_codes = {
            10, 20, 30, 11, 21, 31, 12, 22, 32, 13, 23, 33,
            40, 41, 70, 71, 72, 73, 74,
        }
    elif kind == "TEXT":
        geom = (
            _point(entity, 10),
            _point(entity, 11) if entity.first(11) is not None else (),
            _f(entity, 40),
            _f(entity, 50) % 360.0 if level >= 2 else _f(entity, 50),
        )
        geom_codes = {10, 20, 30, 11, 21, 31, 40, 50}
    elif kind == "MTEXT":
        geom = (
            _point(entity, 10),
            _f(entity, 40),
            _f(entity, 41),
            _f(entity, 50) % 360.0 if level >= 2 else _f(entity, 50),
        )
        geom_codes = {10, 20, 30, 40, 41, 50}
        # 文字列は 3 の繰り返し + 1 の連結として比較する
        text = "".join(entity.values(3)) + (entity.first(1) or "")
        layer, attrs, other = _split_codes(
            entity, opts, geom_codes | {1, 3}
        )
        other = tuple(sorted(other + ((1, ("s", text)),)))
        return Canon(kind, entity.context, layer, attrs, other, geom, entity)
    elif kind == "INSERT":
        geom = (
            _point(entity, 10),
            _f(entity, 41, 1.0),
            _f(entity, 42, 1.0),
            _f(entity, 43, 1.0),
            _f(entity, 50) % 360.0 if level >= 2 else _f(entity, 50),
        )
        geom_codes = {10, 20, 30, 41, 42, 43, 50}
    elif kind == "BLOCK":
        geom = (_point(entity, 10),)
        geom_codes = {10, 20, 30}
    else:
        # 未対応実体は生のコード列を順序込みで正規化比較する
        layer, attrs, _other = _split_codes(entity, opts, set())
        raw = tuple(
            (code, _norm_value(code, raw_v, opts.tol))
            for code, raw_v in entity.codes
            if code != 0
            and code not in IGNORED_CODES
            and code < 1000
            and code != 8
            and not (opts.ignore_attrs and code in ATTR_CODES)
        )
        # 代表座標として最初の 10/20 を拾う
        geom = ((_f(entity, 10), _f(entity, 20), _f(entity, 30)),)
        return Canon(
            kind, entity.context, layer, attrs, (("raw", raw),), geom, entity
        )

    layer, attrs, other = _split_codes(entity, opts, geom_codes)
    return Canon(kind, entity.context, layer, attrs, other, geom, entity)


def _points_from(entity: Entity, base: int):
    xs = entity.values(base)
    ys = entity.values(base + 10)
    zs = entity.values(base + 20)
    points = []
    for idx, x in enumerate(xs):
        y = float(ys[idx]) if idx < len(ys) else 0.0
        z = float(zs[idx]) if idx < len(zs) else 0.0
        points.append((float(x), y, z))
    return tuple(points)


def _reverse_spline(geom: tuple) -> tuple:
    degree, flags, knots, weights, ctrl, fit, tangents = geom
    if knots:
        total = knots[0] + knots[-1]
        rknots = tuple(total - k for k in reversed(knots))
    else:
        rknots = knots
    rtangents: tuple = ()
    if tangents:
        (sx, sy, sz), (ex, ey, ez) = tangents
        rtangents = ((-ex, -ey, -ez), (-sx, -sy, -sz))
    return (
        degree,
        flags,
        rknots,
        tuple(reversed(weights)),
        tuple(reversed(ctrl)),
        tuple(reversed(fit)),
        rtangents,
    )


def deviation(a: Canon, b: Canon, level: int) -> float | None:
    """対応する2実体の最大偏差。対応付け不能なら None。

    座標・半径・幅などは DXF の単位（通常 mm）、角度は度である。
    """
    if a.bucket_key() != b.bucket_key():
        return None
    if a.kind in ("LWPOLYLINE", "POLYLINE"):
        closed_a, elev_a, verts_a = a.geom[0], a.geom[1], a.geom[2]
        elev_b, verts_b = b.geom[1], b.geom[2]
        best: float | None = None
        candidates = (
            _polyline_candidates(verts_b, bool(closed_a))
            if level >= 2
            else [verts_b]
        )
        for cand in candidates:
            dev = abs(elev_a - elev_b)
            for va, vb in zip(verts_a, cand):
                for xa, xb in zip(va, vb):
                    dev = max(dev, abs(xa - xb))
            if best is None or dev < best:
                best = dev
        return best
    if a.kind == "SPLINE" and level >= 2:
        devs = [
            _flat_deviation(a.geom, b.geom),
            _flat_deviation(a.geom, _reverse_spline(b.geom)),
        ]
        devs = [d for d in devs if d is not None]
        return min(devs) if devs else None
    if a.shape() != b.shape():
        return None
    return _flat_deviation(a.geom, b.geom)


def _flat_deviation(geom_a, geom_b) -> float | None:
    fa, fb = _flatten(geom_a), _flatten(geom_b)
    if len(fa) != len(fb):
        return None
    return max((abs(x - y) for x, y in zip(fa, fb)), default=0.0)


@dataclass
class MatchResult:
    matched: list[tuple[Canon, Canon, float]] = field(default_factory=list)
    only_a: list[Canon] = field(default_factory=list)
    only_b: list[Canon] = field(default_factory=list)

    @property
    def equal(self) -> bool:
        return not self.only_a and not self.only_b

    @property
    def max_deviation(self) -> float:
        return max((d for _a, _b, d in self.matched), default=0.0)


def match(
    canons_a: list[Canon], canons_b: list[Canon], opts: Options, level: int
) -> MatchResult:
    """多重集合として対応付ける。まず量子化キー、次に許容差内の近傍探索。"""
    result = MatchResult()
    groups_a: dict = defaultdict(list)
    groups_b: dict = defaultdict(list)
    for c in canons_a:
        groups_a[c.key(opts.tol)].append(c)
    for c in canons_b:
        groups_b[c.key(opts.tol)].append(c)

    rest_a: list[Canon] = []
    rest_b: list[Canon] = []
    for key in set(groups_a) | set(groups_b):
        la = groups_a.get(key, [])
        lb = groups_b.get(key, [])
        n = min(len(la), len(lb))
        for i in range(n):
            dev = deviation(la[i], lb[i], level)
            result.matched.append((la[i], lb[i], dev if dev is not None else 0.0))
        rest_a.extend(la[n:])
        rest_b.extend(lb[n:])

    # 量子化境界を跨いだ実体同士を許容差内で対応付ける
    buckets_b: dict = defaultdict(list)
    for c in rest_b:
        buckets_b[c.bucket_key()].append(c)
    used_b: set[int] = set()
    pairs: list[tuple[float, int, Canon, Canon]] = []
    for idx_a, ca in enumerate(rest_a):
        for cb in buckets_b.get(ca.bucket_key(), []):
            dev = deviation(ca, cb, level)
            if dev is not None and dev <= opts.tol:
                pairs.append((dev, idx_a, ca, cb))
    pairs.sort(key=lambda p: p[0])
    matched_a: set[int] = set()
    for dev, idx_a, ca, cb in pairs:
        if idx_a in matched_a or id(cb) in used_b:
            continue
        matched_a.add(idx_a)
        used_b.add(id(cb))
        result.matched.append((ca, cb, dev))
    result.only_a = [c for i, c in enumerate(rest_a) if i not in matched_a]
    result.only_b = [c for c in rest_b if id(c) not in used_b]
    return result


@dataclass
class Comparison:
    level: int  # 0, 1, 2、または -1（等しくない）
    byte_identical: bool
    warnings: list[str]
    counts_a: Counter
    counts_b: Counter
    layers_a: Counter
    layers_b: Counter
    result: MatchResult  # 差分表示に用いる対応付け（レベル2基準）
    total_a: int
    total_b: int

    @property
    def equal(self) -> bool:
        return self.level >= 0


def _canons(doc: DxfDocument, opts: Options, level: int) -> list[Canon]:
    return [
        canonicalize(e, opts, level)
        for e in doc.entities
        if not (opts.ignore_text and e.type in TEXT_TYPES)
    ]


def compare(
    data_a: bytes,
    data_b: bytes,
    doc_a: DxfDocument,
    doc_b: DxfDocument,
    opts: Options,
) -> Comparison:
    warnings: list[str] = []
    if doc_a.insunits != doc_b.insunits:
        warnings.append(
            f"$INSUNITS が異なる（A: {doc_a.insunits}, B: {doc_b.insunits}）。"
            "単位換算は行わない。"
        )
    byte_identical = data_a == data_b

    result2 = match(_canons(doc_a, opts, 2), _canons(doc_b, opts, 2), opts, 2)
    if byte_identical:
        level = 0
    else:
        result1 = match(
            _canons(doc_a, opts, 1), _canons(doc_b, opts, 1), opts, 1
        )
        if result1.equal:
            level = 1
        elif result2.equal:
            level = 2
        else:
            level = -1

    def counts(doc: DxfDocument):
        by_type: Counter = Counter()
        by_layer: Counter = Counter()
        for e in doc.entities:
            if opts.ignore_text and e.type in TEXT_TYPES:
                continue
            by_type[e.type] += 1
            by_layer[e.layer()] += 1
        return by_type, by_layer

    counts_a, layers_a = counts(doc_a)
    counts_b, layers_b = counts(doc_b)
    return Comparison(
        level=level,
        byte_identical=byte_identical,
        warnings=warnings,
        counts_a=counts_a,
        counts_b=counts_b,
        layers_a=layers_a,
        layers_b=layers_b,
        result=result2,
        total_a=sum(counts_a.values()),
        total_b=sum(counts_b.values()),
    )


def diff_entity_indices(
    doc: DxfDocument, canons: list[Canon]
) -> list[int]:
    """差分実体に対応する doc.entities の位置を返す。

    モデル空間の実体はその位置、ブロック定義内の実体はそのブロックを
    参照するモデル空間の INSERT の位置を返す（プレビュー色付け用）。
    """
    index_by_id = {id(e): i for i, e in enumerate(doc.entities)}
    indices: set[int] = set()
    for canon in canons:
        source = canon.source
        if source.context == "":
            if id(source) in index_by_id:
                indices.add(index_by_id[id(source)])
        elif source.context.startswith("BLOCK:"):
            name = source.context[len("BLOCK:"):]
            for i, entity in enumerate(doc.entities):
                if (
                    entity.context == ""
                    and entity.type == "INSERT"
                    and (entity.first(2) or "").strip() == name
                ):
                    indices.add(i)
    return sorted(indices)


INSUNITS_NAMES = {
    0: "単位なし",
    1: "inch",
    2: "feet",
    4: "mm",
    5: "cm",
    6: "m",
}


def _describe(canon: Canon) -> str:
    rep = canon.representative()
    where = ""
    if rep is not None:
        where = f" 代表座標 ({rep[0]:.3f}, {rep[1]:.3f}, {rep[2]:.3f})"
    ctx = f" [{canon.context}]" if canon.context else ""
    layer = canon.layer if canon.layer is not None else "(無視)"
    return f"{canon.kind} レイヤ {layer}{ctx}{where}"


def format_report(
    comp: Comparison,
    name_a: str,
    name_b: str,
    opts: Options,
    doc_a: DxfDocument,
    doc_b: DxfDocument,
    max_list: int = 50,
) -> str:
    lines: list[str] = []
    if comp.level == 0:
        verdict = "等しい（レベル0：バイト列が完全一致）"
    elif comp.level == 1:
        verdict = "等しい（レベル1：正規化一致）"
    elif comp.level == 2:
        verdict = "等しい（レベル2：幾何等価）"
    else:
        verdict = "等しくない"
    lines.append(f"判定: {verdict}")
    lines.append(f"A: {name_a}")
    lines.append(f"B: {name_b}")
    applied = [f"許容差 {opts.tol}"]
    if opts.ignore_layer:
        applied.append("レイヤ名を無視")
    if opts.ignore_text:
        applied.append("TEXT/MTEXT を無視")
    if opts.ignore_attrs:
        applied.append("色・線種等の属性を無視")
    lines.append("条件: " + "、".join(applied))
    for w in comp.warnings:
        lines.append(f"警告: {w}")
    lines.append(
        f"形式: A $ACADVER={doc_a.acadver} $INSUNITS={doc_a.insunits}"
        f"（{INSUNITS_NAMES.get(doc_a.insunits, '?')}）/ "
        f"B $ACADVER={doc_b.acadver} $INSUNITS={doc_b.insunits}"
        f"（{INSUNITS_NAMES.get(doc_b.insunits, '?')}）"
    )
    lines.append(f"実体数: A {comp.total_a} 件 / B {comp.total_b} 件")

    kinds = sorted(set(comp.counts_a) | set(comp.counts_b))
    if kinds:
        lines.append("種類別実体数（A / B）:")
        for kind in kinds:
            lines.append(
                f"  {kind}: {comp.counts_a.get(kind, 0)} / "
                f"{comp.counts_b.get(kind, 0)}"
            )
    layers = sorted(set(comp.layers_a) | set(comp.layers_b))
    if layers:
        lines.append("レイヤ別実体数（A / B）:")
        for layer in layers:
            lines.append(
                f"  {layer}: {comp.layers_a.get(layer, 0)} / "
                f"{comp.layers_b.get(layer, 0)}"
            )

    result = comp.result
    lines.append(f"対応付いた実体: {len(result.matched)} 件")
    if result.matched:
        lines.append(
            f"対応実体間の最大偏差: {result.max_deviation:.6f}"
            "（座標は DXF 単位、角度は度）"
        )
    for label, only in (("A にのみ存在", result.only_a),
                        ("B にのみ存在", result.only_b)):
        if only:
            lines.append(f"{label}: {len(only)} 件")
            for canon in only[:max_list]:
                lines.append(f"  {_describe(canon)}")
            if len(only) > max_list:
                lines.append(f"  …他 {len(only) - max_list} 件")
    return "\n".join(lines)
