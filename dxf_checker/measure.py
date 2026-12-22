"""プレビュー上の計測（距離・角度・形状）とスナップ。

座標と長さは DXF モデル空間の単位である。角度は度で返す。
bulge・スプライン等はプレビュー用折れ線で近似する。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .preview import Point, Preview, Primitive

SNAP_LABELS = {
    "vertex": "頂点",
    "center": "中心",
    "midpoint": "中点",
    "segment": "線分上",
    "free": "自由点",
}


@dataclass(frozen=True)
class SnapResult:
    point: Point
    kind: str  # vertex / center / midpoint / segment / free
    primitive_index: int | None = None
    segment_index: int | None = None

    @property
    def label(self) -> str:
        return SNAP_LABELS.get(self.kind, self.kind)


def distance(p1: Point, p2: Point) -> float:
    return math.hypot(p2[0] - p1[0], p2[1] - p1[1])


def measure_distance(p1: Point, p2: Point) -> dict:
    dx = p2[0] - p1[0]
    dy = p2[1] - p1[1]
    return {
        "distance": math.hypot(dx, dy),
        "dx": dx,
        "dy": dy,
        "angle_deg": math.degrees(math.atan2(dy, dx)),
        "p1": p1,
        "p2": p2,
    }


def measure_angle(p1: Point, vertex: Point, p3: Point) -> dict:
    v1 = (p1[0] - vertex[0], p1[1] - vertex[1])
    v2 = (p3[0] - vertex[0], p3[1] - vertex[1])
    length1 = math.hypot(*v1)
    length2 = math.hypot(*v2)
    if length1 == 0 or length2 == 0:
        angle = 0.0
    else:
        cosine = (v1[0] * v2[0] + v1[1] * v2[1]) / (length1 * length2)
        angle = math.degrees(math.acos(max(-1.0, min(1.0, cosine))))
    return {
        "angle_deg": angle,
        "length1": length1,
        "length2": length2,
        "p1": p1,
        "vertex": vertex,
        "p3": p3,
    }


def _segments(primitive: Primitive) -> list[tuple[Point, Point]]:
    points = list(primitive.points)
    if primitive.kind != "polyline" or len(points) < 2:
        return []
    segments = list(zip(points, points[1:]))
    if primitive.closed and points[0] != points[-1]:
        segments.append((points[-1], points[0]))
    return segments


def _projection(point: Point, start: Point, end: Point) -> tuple[Point, float]:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return start, distance(point, start)
    ratio = ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length_sq
    ratio = max(0.0, min(1.0, ratio))
    projected = (start[0] + ratio * dx, start[1] + ratio * dy)
    return projected, distance(point, projected)


def snap_point(preview: Preview, world: Point, tolerance: float) -> SnapResult:
    """頂点・中心、中点、線分上の順に優先してスナップする。"""
    if tolerance < 0:
        tolerance = 0.0

    exact: list[tuple[float, SnapResult]] = []
    for index, primitive in enumerate(preview.primitives):
        for vertex in primitive.vertices:
            exact.append(
                (distance(world, vertex), SnapResult(vertex, "vertex", index))
            )
        if primitive.center is not None:
            exact.append(
                (
                    distance(world, primitive.center),
                    SnapResult(primitive.center, "center", index),
                )
            )
        if primitive.kind in ("point", "text") and primitive.points:
            point = primitive.points[0]
            exact.append(
                (distance(world, point), SnapResult(point, "vertex", index))
            )
    exact = [item for item in exact if item[0] <= tolerance]
    if exact:
        return min(exact, key=lambda item: item[0])[1]

    midpoints: list[tuple[float, SnapResult]] = []
    projections: list[tuple[float, SnapResult]] = []
    for index, primitive in enumerate(preview.primitives):
        # 円・楕円等の細かい折れ線区間の中点はスナップ対象にしない
        use_midpoints = primitive.shape in ("line", "polyline", "polygon", "")
        for segment_index, (start, end) in enumerate(_segments(primitive)):
            if use_midpoints:
                midpoint = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
                midpoints.append(
                    (
                        distance(world, midpoint),
                        SnapResult(midpoint, "midpoint", index, segment_index),
                    )
                )
            projected, dist = _projection(world, start, end)
            projections.append(
                (dist, SnapResult(projected, "segment", index, segment_index))
            )
    midpoints = [item for item in midpoints if item[0] <= tolerance]
    if midpoints:
        return min(midpoints, key=lambda item: item[0])[1]
    projections = [item for item in projections if item[0] <= tolerance]
    if projections:
        return min(projections, key=lambda item: item[0])[1]
    return SnapResult(world, "free")


def nearest_primitive(
    preview: Preview, world: Point, tolerance: float
) -> tuple[int, Primitive, float] | None:
    """クリック位置に最も近い描画実体を返す。"""
    best: tuple[float, int, Primitive] | None = None
    for index, primitive in enumerate(preview.primitives):
        candidates: list[float] = []
        for start, end in _segments(primitive):
            candidates.append(_projection(world, start, end)[1])
        if primitive.kind in ("point", "text") and primitive.points:
            candidates.append(distance(world, primitive.points[0]))
        if primitive.center is not None:
            candidates.append(distance(world, primitive.center))
        if not candidates:
            continue
        dist = min(candidates)
        if best is None or dist < best[0]:
            best = (dist, index, primitive)
    if best is None or best[0] > tolerance:
        return None
    return best[1], best[2], best[0]


def polyline_length(points: tuple[Point, ...], closed: bool = False) -> float:
    total = sum(distance(p1, p2) for p1, p2 in zip(points, points[1:]))
    if closed and len(points) > 1 and points[0] != points[-1]:
        total += distance(points[-1], points[0])
    return total


def polygon_metrics(points: tuple[Point, ...]) -> dict:
    """閉じた折れ線の周長、面積、重心、範囲を返す。"""
    perimeter = polyline_length(points, closed=True)
    twice_area = 0.0
    centroid_x = 0.0
    centroid_y = 0.0
    ring = list(points)
    if ring and ring[0] != ring[-1]:
        ring.append(ring[0])
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        cross = x1 * y2 - x2 * y1
        twice_area += cross
        centroid_x += (x1 + x2) * cross
        centroid_y += (y1 + y2) * cross
    area = abs(twice_area) / 2
    if abs(twice_area) > 1e-12:
        centroid = (
            centroid_x / (3 * twice_area),
            centroid_y / (3 * twice_area),
        )
    elif points:
        centroid = (
            sum(p[0] for p in points) / len(points),
            sum(p[1] for p in points) / len(points),
        )
    else:
        centroid = (0.0, 0.0)
    return {
        "perimeter": perimeter,
        "area": area,
        "centroid": centroid,
        **_bounds_metrics(points),
    }


def _bounds_metrics(points: tuple[Point, ...]) -> dict:
    if not points:
        return {"bounds": None, "width": 0.0, "height": 0.0}
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    bounds = (min(xs), min(ys), max(xs), max(ys))
    return {
        "bounds": bounds,
        "width": bounds[2] - bounds[0],
        "height": bounds[3] - bounds[1],
    }


def primitive_metrics(primitive: Primitive) -> dict:
    """実体1件の計測値を返す。"""
    shape = primitive.shape or primitive.kind
    metrics: dict = {
        "shape": shape,
        "layer": primitive.layer,
        "closed": primitive.closed,
        **_bounds_metrics(primitive.points),
    }
    if shape == "circle" and primitive.radius > 0:
        radius = primitive.radius
        metrics.update(
            center=primitive.center,
            radius=radius,
            diameter=radius * 2,
            circumference=2 * math.pi * radius,
            area=math.pi * radius * radius,
        )
    elif shape == "arc" and primitive.radius > 0:
        radius = primitive.radius
        sweep = primitive.sweep_deg
        metrics.update(
            center=primitive.center,
            radius=radius,
            diameter=radius * 2,
            arc_length=radius * math.radians(sweep),
            chord=2 * radius * math.sin(math.radians(sweep) / 2),
            sweep_deg=sweep,
        )
    elif shape == "ellipse" and primitive.radii:
        major, minor = primitive.radii
        sweep_ratio = (primitive.sweep_deg or 360.0) / 360.0
        # Ramanujan の近似式
        circumference = math.pi * (
            3 * (major + minor)
            - math.sqrt((3 * major + minor) * (major + 3 * minor))
        )
        metrics.update(
            center=primitive.center,
            major_diameter=major * 2,
            minor_diameter=minor * 2,
            circumference=circumference * sweep_ratio,
            area=math.pi * major * minor * sweep_ratio,
            sweep_deg=primitive.sweep_deg,
        )
    elif primitive.closed and len(primitive.points) >= 3:
        metrics.update(polygon_metrics(primitive.points))
    elif primitive.kind == "polyline":
        metrics.update(
            length=polyline_length(primitive.points),
            endpoint_distance=(
                distance(primitive.points[0], primitive.points[-1])
                if len(primitive.points) >= 2
                else 0.0
            ),
        )
        if len(primitive.points) >= 2:
            metrics["angle_deg"] = measure_distance(
                primitive.points[0], primitive.points[-1]
            )["angle_deg"]
    elif primitive.points:
        metrics["point"] = primitive.points[0]
    return metrics


def _fmt(value: float) -> str:
    return f"{value:.3f}"


def _point_text(point: Point) -> str:
    return f"({point[0]:.3f}, {point[1]:.3f})"


def format_distance_result(result: dict) -> str:
    return (
        f"距離 {_fmt(result['distance'])}｜"
        f"ΔX {_fmt(result['dx'])}｜ΔY {_fmt(result['dy'])}｜"
        f"角度 {result['angle_deg']:.3f}°｜"
        f"P1 {_point_text(result['p1'])} → P2 {_point_text(result['p2'])}"
    )


def format_angle_result(result: dict) -> str:
    return (
        f"角度 {result['angle_deg']:.3f}°｜"
        f"腕1 {_fmt(result['length1'])}｜腕2 {_fmt(result['length2'])}｜"
        f"頂点 {_point_text(result['vertex'])}"
    )


SHAPE_LABELS = {
    "line": "線分",
    "polyline": "ポリライン",
    "circle": "円",
    "arc": "円弧",
    "ellipse": "楕円",
    "spline": "スプライン",
    "polygon": "閉じた輪郭",
    "point": "点",
    "text": "文字",
}


def format_shape_result(metrics: dict) -> str:
    shape = metrics["shape"]
    parts = [SHAPE_LABELS.get(shape, shape), f"レイヤ {metrics['layer']}"]
    if shape == "circle" and "radius" in metrics:
        parts += [
            f"中心 {_point_text(metrics['center'])}",
            f"半径 {_fmt(metrics['radius'])}",
            f"直径 {_fmt(metrics['diameter'])}",
            f"円周 {_fmt(metrics['circumference'])}",
            f"面積 {_fmt(metrics['area'])}",
        ]
    elif shape == "arc" and "radius" in metrics:
        parts += [
            f"中心 {_point_text(metrics['center'])}",
            f"半径 {_fmt(metrics['radius'])}",
            f"弧長 {_fmt(metrics['arc_length'])}",
            f"弦長 {_fmt(metrics['chord'])}",
            f"中心角 {metrics['sweep_deg']:.3f}°",
        ]
    elif shape == "ellipse" and "major_diameter" in metrics:
        parts += [
            f"中心 {_point_text(metrics['center'])}",
            f"長径 {_fmt(metrics['major_diameter'])}",
            f"短径 {_fmt(metrics['minor_diameter'])}",
            f"周長(近似) {_fmt(metrics['circumference'])}",
            f"面積 {_fmt(metrics['area'])}",
        ]
    elif "area" in metrics and "perimeter" in metrics:
        parts += [
            f"周長 {_fmt(metrics['perimeter'])}",
            f"面積 {_fmt(metrics['area'])}",
            f"重心 {_point_text(metrics['centroid'])}",
            f"範囲 {_fmt(metrics['width'])} × {_fmt(metrics['height'])}",
        ]
    elif "length" in metrics:
        parts += [
            f"長さ {_fmt(metrics['length'])}",
            f"端点間 {_fmt(metrics['endpoint_distance'])}",
        ]
        if "angle_deg" in metrics:
            parts.append(f"角度 {metrics['angle_deg']:.3f}°")
        parts.append(f"範囲 {_fmt(metrics['width'])} × {_fmt(metrics['height'])}")
    elif "point" in metrics:
        parts.append(f"座標 {_point_text(metrics['point'])}")
    return "｜".join(parts)
