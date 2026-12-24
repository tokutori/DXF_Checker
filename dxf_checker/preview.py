"""DXF プレビュー用の幾何変換。

Tkinter に依存しない純粋な変換として、DXF 実体を描画プリミティブ
（ポリライン、点、文字）へ展開する。GUI はこの結果を Canvas へ描く。

対応実体は LINE、LWPOLYLINE、POLYLINE、CIRCLE、ARC、ELLIPSE、
SPLINE、POINT、TEXT、MTEXT、ATTRIB、SOLID、TRACE、3DFACE、INSERT
である。INSERT はユーザー定義ブロックを再帰的に展開する。
HATCH、DIMENSION 等は未対応として数える。オブジェクト座標系（OCS）
への変換、TABLES 節のレイヤ色・表示状態は扱わない。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .dxf import DxfDocument, Entity

Point = tuple[float, float]
Bounds = tuple[float, float, float, float]  # (min_x, min_y, max_x, max_y)
# 2次元アフィン変換 (a, b, c, d, e, f):
#   x' = a*x + c*y + e
#   y' = b*x + d*y + f
Matrix = tuple[float, float, float, float, float, float]

IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
MAX_PRIMITIVES = 30000
MAX_INSERT_DEPTH = 16

# AutoCAD カラーインデックスの基本色。7 は白／黒であり、明るい背景では
# 濃い灰色として描く。8・9 は灰色である。
ACI_COLORS = {
    1: "#e03131",
    2: "#e8a100",
    3: "#2f9e44",
    4: "#1098ad",
    5: "#1971c2",
    6: "#c2255c",
    7: "#212529",
    8: "#868e96",
    9: "#ced4da",
}


@dataclass(frozen=True)
class Primitive:
    """描画プリミティブ1件。座標は DXF のモデル空間座標である。"""

    kind: str  # "polyline" / "point" / "text"
    points: tuple[Point, ...]
    closed: bool = False
    layer: str = "0"
    color: str | None = None  # None はレイヤ色で描く
    text: str = ""
    height: float = 0.0
    rotation: float = 0.0  # 度、反時計回り
    dashed: bool = False
    # 計測用メタデータ。shape は line / polyline / circle / arc / ellipse /
    # spline / polygon / point / text のいずれかである。
    shape: str = ""
    vertices: tuple[Point, ...] = ()  # 元実体の頂点（スナップ用）
    center: Point | None = None
    radius: float = 0.0
    radii: tuple[float, float] | None = None  # 楕円の長半径・短半径
    sweep_deg: float = 0.0
    entity_index: int = -1  # doc.entities 内の元実体（INSERT 展開時は INSERT）の位置  # 円弧・楕円弧の中心角


@dataclass
class Preview:
    primitives: list[Primitive] = field(default_factory=list)
    bounds: Bounds | None = None
    entity_count: int = 0  # モデル空間の実体数
    drawn_count: int = 0  # 描画できたモデル空間実体数
    unsupported_count: int = 0
    hidden_count: int = 0
    truncated_count: int = 0


@dataclass(frozen=True)
class ViewTransform:
    """モデル座標から画面座標への変換。画面の Y 軸は下向きである。"""

    scale: float
    offset_x: float
    offset_y: float

    def apply(self, point: Point) -> Point:
        return (
            point[0] * self.scale + self.offset_x,
            -point[1] * self.scale + self.offset_y,
        )

    def inverse(self, point: Point) -> Point:
        return (
            (point[0] - self.offset_x) / self.scale,
            -(point[1] - self.offset_y) / self.scale,
        )


def fit_transform(
    bounds: Bounds, width: float, height: float, padding: float = 18.0
) -> ViewTransform:
    """bounds 全体が縦横比を保って収まる変換を返す。"""
    min_x, min_y, max_x, max_y = bounds
    span_x = max_x - min_x
    span_y = max_y - min_y
    # 点や直線など潰れた範囲でも倍率が発散しないよう最小の広がりを与える
    floor = max(span_x, span_y) * 0.05
    if floor <= 0:
        floor = 1.0
    span_x = max(span_x, floor)
    span_y = max(span_y, floor)
    usable_x = max(width - 2 * padding, 1.0)
    usable_y = max(height - 2 * padding, 1.0)
    scale = min(usable_x / span_x, usable_y / span_y)
    center_x = (min_x + max_x) / 2
    center_y = (min_y + max_y) / 2
    return ViewTransform(
        scale=scale,
        offset_x=width / 2 - center_x * scale,
        offset_y=height / 2 + center_y * scale,
    )


def _f(entity: Entity, code: int, default: float = 0.0) -> float:
    raw = entity.first(code)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if math.isfinite(value) else default


def _i(entity: Entity, code: int, default: int = 0) -> int:
    raw = entity.first(code)
    if raw is None:
        return default
    try:
        return int(float(raw))
    except ValueError:
        return default


def _point(entity: Entity, base: int) -> Point:
    return (_f(entity, base), _f(entity, base + 10))


def _repeated_points(entity: Entity, base: int) -> list[Point]:
    points: list[list[float]] = []
    for code, raw in entity.codes:
        if code == base:
            try:
                points.append([float(raw), 0.0])
            except ValueError:
                points.append([0.0, 0.0])
        elif points and code == base + 10:
            try:
                points[-1][1] = float(raw)
            except ValueError:
                pass
    return [(x, y) for x, y in points]


def _compose(outer: Matrix, inner: Matrix) -> Matrix:
    a1, b1, c1, d1, e1, f1 = outer
    a2, b2, c2, d2, e2, f2 = inner
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _apply(matrix: Matrix, point: Point) -> Point:
    a, b, c, d, e, f = matrix
    return (a * point[0] + c * point[1] + e, b * point[0] + d * point[1] + f)


def _apply_vector(matrix: Matrix, vector: Point) -> Point:
    a, b, c, d, _e, _f = matrix
    return (a * vector[0] + c * vector[1], b * vector[0] + d * vector[1])


def _matrix_scales(matrix: Matrix) -> tuple[float, float, bool]:
    """変換の最大・最小尺度と、相似変換であるかを返す。"""
    a, b, c, d, _e, _f = matrix
    # M^T M の固有値から特異値を求める
    trace = a * a + b * b + c * c + d * d
    determinant = a * d - b * c
    discriminant = math.sqrt(max(trace * trace / 4 - determinant * determinant, 0.0))
    max_scale = math.sqrt(max(trace / 2 + discriminant, 0.0))
    min_scale = math.sqrt(max(trace / 2 - discriminant, 0.0))
    column_x = math.hypot(a, b)
    column_y = math.hypot(c, d)
    dot = a * c + b * d
    reference = max(column_x, column_y, 1e-12)
    similarity = (
        abs(column_x - column_y) <= reference * 1e-9
        and abs(dot) <= reference * reference * 1e-9
    )
    return max_scale, min_scale, similarity


def _translation(point: Point) -> Matrix:
    return (1.0, 0.0, 0.0, 1.0, point[0], point[1])


def _insert_matrix(entity: Entity, base: Point) -> Matrix:
    angle = math.radians(_f(entity, 50))
    sx = _f(entity, 41, 1.0)
    sy = _f(entity, 42, 1.0)
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    rotate_scale: Matrix = (
        cos_a * sx,
        sin_a * sx,
        -sin_a * sy,
        cos_a * sy,
        0.0,
        0.0,
    )
    return _compose(
        _translation(_point(entity, 10)),
        _compose(rotate_scale, _translation((-base[0], -base[1]))),
    )


def _entity_color(entity: Entity, inherited: str | None) -> str | None:
    true_color = entity.first(420)
    if true_color is not None:
        try:
            value = int(float(true_color)) & 0xFFFFFF
        except ValueError:
            value = -1
        if value >= 0:
            return f"#{value:06x}"
    aci = _i(entity, 62, 256)
    if aci == 0:  # ByBlock
        return inherited
    if aci == 256:  # ByLayer
        return None
    return ACI_COLORS.get(abs(aci))


def _arc_points(
    center: Point, radius: float, start_deg: float, sweep_deg: float
) -> list[Point]:
    segments = max(8, min(72, math.ceil(abs(sweep_deg) / 5)))
    points = []
    for idx in range(segments + 1):
        angle = math.radians(start_deg + sweep_deg * idx / segments)
        points.append(
            (center[0] + radius * math.cos(angle),
             center[1] + radius * math.sin(angle))
        )
    return points


def _bulge_segment(p1: Point, p2: Point, bulge: float) -> list[Point]:
    """区間 p1→p2 の点列を返す。始点は含み、終点は含まない。"""
    if abs(bulge) < 1e-12:
        return [p1]
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    chord = math.hypot(dx, dy)
    if chord < 1e-12:
        return [p1]
    # 中心は弦の中点から左法線方向へ d だけ離れる
    d = chord * (1 - bulge * bulge) / (4 * bulge)
    center = (
        (p1[0] + p2[0]) / 2 - dy / chord * d,
        (p1[1] + p2[1]) / 2 + dx / chord * d,
    )
    radius = math.hypot(p1[0] - center[0], p1[1] - center[1])
    start = math.degrees(math.atan2(p1[1] - center[1], p1[0] - center[0]))
    sweep = math.degrees(4 * math.atan(bulge))
    return _arc_points(center, radius, start, sweep)[:-1]


def _polyline_points(
    vertices: list[tuple[Point, float]], closed: bool
) -> list[Point]:
    if not vertices:
        return []
    if len(vertices) == 1:
        return [vertices[0][0]]
    points: list[Point] = []
    segment_count = len(vertices) if closed else len(vertices) - 1
    for idx in range(segment_count):
        p1, bulge = vertices[idx]
        p2 = vertices[(idx + 1) % len(vertices)][0]
        points.extend(_bulge_segment(p1, p2, bulge))
    if not closed:
        points.append(vertices[-1][0])
    return points


def _lwpolyline_vertices(entity: Entity) -> list[tuple[Point, float]]:
    vertices: list[list[float]] = []  # [x, y, bulge]
    for code, raw in entity.codes:
        if code == 10:
            try:
                vertices.append([float(raw), 0.0, 0.0])
            except ValueError:
                vertices.append([0.0, 0.0, 0.0])
        elif vertices and code in (20, 42):
            try:
                vertices[-1][1 if code == 20 else 2] = float(raw)
            except ValueError:
                pass
    return [((x, y), bulge) for x, y, bulge in vertices]


def _spline_points(entity: Entity) -> tuple[list[Point], bool]:
    """SPLINE の近似点列と、制御多角形へのフォールバックかどうかを返す。"""
    degree = _i(entity, 71, 3)
    knots = []
    for raw in entity.values(40):
        try:
            knots.append(float(raw))
        except ValueError:
            pass
    weights = []
    for raw in entity.values(41):
        try:
            weights.append(float(raw))
        except ValueError:
            pass
    control = _repeated_points(entity, 10)
    fit = _repeated_points(entity, 11)
    if (
        degree < 1
        or len(control) <= degree
        or len(knots) != len(control) + degree + 1
    ):
        return (fit or control), True
    if len(weights) != len(control):
        weights = [1.0] * len(control)
    if any(w == 0 for w in weights):
        return (fit or control), True

    start = knots[degree]
    end = knots[-degree - 1]
    if end <= start:
        return (fit or control), True

    # 同次座標 (x*w, y*w, w) で de Boor 法を適用する
    homogeneous = [
        (x * w, y * w, w) for (x, y), w in zip(control, weights)
    ]
    segments = 96
    points: list[Point] = []
    for idx in range(segments + 1):
        u = start + (end - start) * idx / segments
        if idx == segments:
            u = math.nextafter(end, start)
        span = degree
        while span < len(control) - 1 and knots[span + 1] <= u:
            span += 1
        work = [homogeneous[span - degree + j] for j in range(degree + 1)]
        for r in range(1, degree + 1):
            for j in range(degree, r - 1, -1):
                knot_index = span - degree + j
                denominator = knots[knot_index + degree - r + 1] - knots[knot_index]
                alpha = (
                    0.0
                    if denominator == 0
                    else (u - knots[knot_index]) / denominator
                )
                work[j] = tuple(
                    (1 - alpha) * work[j - 1][k] + alpha * work[j][k]
                    for k in range(3)
                )
        x, y, w = work[degree]
        points.append((x / w, y / w))
    # 終点は最後の制御点に一致させる（クランプされていない場合は近似）
    if knots[-1] == end:
        points[-1] = control[-1]
    return points, False


_MTEXT_CODE = re.compile(
    r"\\[A-Za-z][^;\\]*;|\\[{}]|\\P|\\~|[{}]"
)


def _clean_text(entity: Entity) -> str:
    if entity.type == "MTEXT":
        raw = "".join(entity.values(3)) + (entity.first(1) or "")

        def replace(match: re.Match) -> str:
            token = match.group(0)
            if token == r"\P":
                return "\n"
            if token == r"\~":
                return " "
            if token in (r"\{", r"\}"):
                return token[1]
            return ""

        return _MTEXT_CODE.sub(replace, raw)
    raw = entity.first(1) or ""
    return (
        raw.replace("%%c", "Ø")
        .replace("%%C", "Ø")
        .replace("%%d", "°")
        .replace("%%D", "°")
        .replace("%%p", "±")
        .replace("%%P", "±")
        .replace("%%%", "%")
    )


class _Builder:
    def __init__(self, doc: DxfDocument) -> None:
        self.preview = Preview()
        self.blocks: dict[str, tuple[Point, list[Entity]]] = {}
        for entity in doc.entities:
            if entity.context.startswith("BLOCK:"):
                name = entity.context[len("BLOCK:"):]
                base, members = self.blocks.setdefault(name, ((0.0, 0.0), []))
                if entity.type == "BLOCK":
                    self.blocks[name] = (_point(entity, 10), members)
                else:
                    members.append(entity)

    def build(self, doc: DxfDocument) -> Preview:
        model = [
            (index, e)
            for index, e in enumerate(doc.entities)
            if e.context == ""
        ]
        self.preview.entity_count = len(model)
        for index, entity in model:
            if self._process(entity, IDENTITY, None, None, (), index):
                self.preview.drawn_count += 1
        self.preview.bounds = self._bounds()
        return self.preview

    def _bounds(self) -> Bounds | None:
        points: list[Point] = []
        for primitive in self.preview.primitives:
            points.extend(primitive.points)
            if primitive.kind == "text" and primitive.points:
                # 文字の占有範囲を概算して範囲へ含める
                height = max(primitive.height, 0.0)
                width = max(
                    (len(line) for line in primitive.text.split("\n")),
                    default=0,
                ) * height * 0.6
                angle = math.radians(primitive.rotation)
                origin = primitive.points[0]
                for local in ((width, 0.0), (0.0, height), (width, height)):
                    points.append(
                        (
                            origin[0]
                            + local[0] * math.cos(angle)
                            - local[1] * math.sin(angle),
                            origin[1]
                            + local[0] * math.sin(angle)
                            + local[1] * math.cos(angle),
                        )
                    )
        if not points:
            return None
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        return (min(xs), min(ys), max(xs), max(ys))

    def _add(self, primitive: Primitive) -> bool:
        if len(self.preview.primitives) >= MAX_PRIMITIVES:
            self.preview.truncated_count += 1
            return False
        self.preview.primitives.append(primitive)
        return True

    def _process(
        self,
        entity: Entity,
        matrix: Matrix,
        inherited_layer: str | None,
        inherited_color: str | None,
        stack: tuple[str, ...],
        entity_index: int = -1,
    ) -> bool:
        if len(self.preview.primitives) >= MAX_PRIMITIVES:
            self.preview.truncated_count += 1
            return False
        if _i(entity, 60) == 1:
            self.preview.hidden_count += 1
            return False

        layer = entity.layer()
        if layer == "0" and inherited_layer:
            layer = inherited_layer
        color = _entity_color(entity, inherited_color)
        kind = entity.type

        def polyline(
            points: list[Point],
            closed: bool = False,
            dashed: bool = False,
            shape: str = "polyline",
            vertices: list[Point] | None = None,
            center: Point | None = None,
            radius: float = 0.0,
            radii: tuple[float, float] | None = None,
            sweep_deg: float = 0.0,
        ) -> bool:
            if not points:
                self.preview.unsupported_count += 1
                return False
            max_scale, min_scale, similarity = _matrix_scales(matrix)
            if radius and not similarity:
                # 非一様尺度では円は楕円になる。特異値で長・短半径を与える。
                radii = (radius * max_scale, radius * min_scale)
                radius = 0.0
                if shape == "circle":
                    shape = "ellipse"
            elif radius:
                radius *= max_scale
            if radii is not None and not radius:
                scaled = sorted(
                    (radii[0] * max_scale, radii[1] * min_scale),
                    reverse=True,
                )
                radii = (scaled[0], scaled[1])
            return self._add(
                Primitive(
                    kind="polyline",
                    points=tuple(_apply(matrix, p) for p in points),
                    closed=closed,
                    layer=layer,
                    color=color,
                    dashed=dashed,
                    shape=shape,
                    vertices=tuple(
                        _apply(matrix, p) for p in (vertices or [])
                    ),
                    center=_apply(matrix, center) if center else None,
                    radius=radius,
                    radii=radii,
                    sweep_deg=sweep_deg,
                    entity_index=entity_index,
                )
            )

        if kind == "LINE":
            endpoints = [_point(entity, 10), _point(entity, 11)]
            return polyline(endpoints, shape="line", vertices=endpoints)
        if kind == "POINT":
            return self._add(
                Primitive(
                    kind="point",
                    points=(_apply(matrix, _point(entity, 10)),),
                    layer=layer,
                    color=color,
                    shape="point",
                    vertices=(_apply(matrix, _point(entity, 10)),),
                    entity_index=entity_index,
                )
            )
        if kind == "LWPOLYLINE":
            closed = bool(_i(entity, 70) & 1)
            raw_vertices = _lwpolyline_vertices(entity)
            points = _polyline_points(raw_vertices, closed)
            return polyline(
                points,
                closed=closed,
                vertices=[point for point, _bulge in raw_vertices],
            )
        if kind == "POLYLINE":
            if _i(entity, 70) & 0x18:  # メッシュは未対応
                self.preview.unsupported_count += 1
                return False
            closed = bool(_i(entity, 70) & 1)
            vertices = [
                (_point(v, 10), _f(v, 42)) for v in entity.vertices
            ]
            return polyline(
                _polyline_points(vertices, closed),
                closed=closed,
                vertices=[point for point, _bulge in vertices],
            )
        if kind == "CIRCLE":
            radius = abs(_f(entity, 40))
            center = _point(entity, 10)
            return polyline(
                _arc_points(center, radius, 0.0, 360.0),
                closed=True,
                shape="circle",
                center=center,
                radius=radius,
                sweep_deg=360.0,
            )
        if kind == "ARC":
            start = _f(entity, 50)
            sweep = (_f(entity, 51) - start) % 360.0
            if sweep == 0:
                sweep = 360.0
            center = _point(entity, 10)
            radius = abs(_f(entity, 40))
            return polyline(
                _arc_points(center, radius, start, sweep),
                shape="arc",
                center=center,
                radius=radius,
                sweep_deg=sweep,
            )
        if kind == "ELLIPSE":
            center = _point(entity, 10)
            major = _point(entity, 11)
            ratio = _f(entity, 40, 1.0)
            minor = (-major[1] * ratio, major[0] * ratio)
            start = _f(entity, 41)
            sweep = (_f(entity, 42, 2 * math.pi) - start) % (2 * math.pi)
            if sweep == 0:
                sweep = 2 * math.pi
            segments = 96
            points = []
            for idx in range(segments + 1):
                t = start + sweep * idx / segments
                points.append(
                    (
                        center[0] + major[0] * math.cos(t) + minor[0] * math.sin(t),
                        center[1] + major[1] * math.cos(t) + minor[1] * math.sin(t),
                    )
                )
            major_radius = math.hypot(major[0], major[1])
            return polyline(
                points,
                closed=sweep >= 2 * math.pi - 1e-12,
                shape="ellipse",
                center=center,
                radii=(major_radius, major_radius * abs(ratio)),
                sweep_deg=math.degrees(sweep),
            )
        if kind == "SPLINE":
            points, fallback = _spline_points(entity)
            closed = bool(_i(entity, 70) & 1)
            return polyline(
                points, closed=closed, dashed=fallback, shape="spline"
            )
        if kind in ("TEXT", "MTEXT", "ATTRIB", "ATTDEF"):
            text = _clean_text(entity)
            if not text:
                self.preview.unsupported_count += 1
                return False
            if kind == "MTEXT" and entity.first(11) is not None:
                direction = _point(entity, 11)
                rotation = math.degrees(math.atan2(direction[1], direction[0]))
            else:
                rotation = _f(entity, 50)
            direction = (
                math.cos(math.radians(rotation)),
                math.sin(math.radians(rotation)),
            )
            transformed = _apply_vector(matrix, direction)
            world_rotation = math.degrees(
                math.atan2(transformed[1], transformed[0])
            )
            determinant = matrix[0] * matrix[3] - matrix[1] * matrix[2]
            height = abs(_f(entity, 40)) * math.sqrt(abs(determinant))
            return self._add(
                Primitive(
                    kind="text",
                    points=(_apply(matrix, _point(entity, 10)),),
                    layer=layer,
                    color=color,
                    text=text,
                    height=height,
                    rotation=world_rotation,
                    shape="text",
                    vertices=(_apply(matrix, _point(entity, 10)),),
                    entity_index=entity_index,
                )
            )
        if kind in ("SOLID", "TRACE", "3DFACE"):
            points = [_point(entity, base) for base in (10, 11, 12, 13)]
            # SOLID/TRACE は 3・4 点目の順序が交差する定義である
            if kind in ("SOLID", "TRACE"):
                points = [points[0], points[1], points[3], points[2]]
            if points[2] == points[3]:
                points = points[:3]
            return polyline(
                points, closed=True, shape="polygon", vertices=points
            )
        if kind == "INSERT":
            return self._insert(
                entity, matrix, layer, color, stack, entity_index
            )

        self.preview.unsupported_count += 1
        return False

    def _insert(
        self,
        entity: Entity,
        matrix: Matrix,
        layer: str,
        color: str | None,
        stack: tuple[str, ...],
        entity_index: int = -1,
    ) -> bool:
        name = (entity.first(2) or "").strip()
        block = self.blocks.get(name)
        if block is None or name in stack or len(stack) >= MAX_INSERT_DEPTH:
            self.preview.unsupported_count += 1
            return False
        base, members = block
        local = _insert_matrix(entity, base)
        columns = max(_i(entity, 70, 1), 1)
        rows = max(_i(entity, 71, 1), 1)
        column_spacing = _f(entity, 44)
        row_spacing = _f(entity, 45)
        drawn = False
        for row in range(rows):
            for column in range(columns):
                if len(self.preview.primitives) >= MAX_PRIMITIVES:
                    self.preview.truncated_count += 1
                    return drawn
                offset = _translation(
                    (column * column_spacing, row * row_spacing)
                )
                child_matrix = _compose(
                    matrix, _compose(offset, local)
                )
                for member in members:
                    if self._process(
                        member,
                        child_matrix,
                        layer,
                        color,
                        stack + (name,),
                        entity_index,
                    ):
                        drawn = True
        return drawn


def build_preview(doc: DxfDocument) -> Preview:
    """DXF 文書からプレビュー用プリミティブを構築する。"""
    return _Builder(doc).build(doc)
