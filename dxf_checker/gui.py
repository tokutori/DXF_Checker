"""Tkinter GUI。2ファイルのプレビューと等価判定を行う。"""

from __future__ import annotations

import math
import sys
from collections import Counter
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from .compare import Options, compare, diff_entity_indices, format_report
from .dxf import DxfError, parse_document, read_bytes
from .measure import (
    SnapResult,
    format_angle_result,
    format_distance_result,
    format_shape_result,
    measure_angle,
    measure_distance,
    nearest_primitive,
    primitive_metrics,
    snap_point,
)
from .preview import Preview, ViewTransform, build_preview, fit_transform
from .self_test import run_self_test

MEASURE_MODES = (
    ("move", "移動"),
    ("distance", "距離"),
    ("angle", "角度"),
    ("shape", "形状"),
)
MEASURE_HINTS = {
    "move": "ドラッグで移動、ホイールで拡大縮小する。",
    "distance": "距離：プレビュー上で2点をクリックする。頂点・中心・中点・線分上へスナップする。",
    "angle": "角度：始点、頂点、終点の順に3点をクリックする。",
    "shape": "形状：線分・輪郭・円・円弧・楕円などの実体をクリックする。",
}

LAYER_PALETTE = (
    "#1971c2",
    "#e03131",
    "#2f9e44",
    "#e8a100",
    "#1098ad",
    "#c2255c",
    "#7048e8",
    "#f76707",
    "#0ca678",
    "#862e9c",
    "#3b5bdb",
    "#a61e4d",
)


class PreviewPane(ttk.LabelFrame):
    """DXF 1ファイル分のプレビュー表示。"""

    def __init__(self, parent, title: str, empty_message: str) -> None:
        super().__init__(parent, text=title, padding=6)
        self.empty_message = empty_message
        self.message = empty_message
        self.message_color = "#868e96"
        self.preview: Preview | None = None
        self.transform: ViewTransform | None = None
        self.auto_fit = True
        self.layer_colors: dict[str, str] = {}
        self._drag_start: tuple[int, int] | None = None
        self._down_position: tuple[int, int] | None = None
        self.mode = "move"
        self.measure_points: list[SnapResult] = []
        self.hover_snap: SnapResult | None = None
        self.selected_primitive_index: int | None = None
        self.diff_indices: set[int] = set()
        self.dark = False

        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        header = ttk.Frame(self)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        header.columnconfigure(0, weight=1)
        self.header_hint = ttk.Label(
            header,
            text="ホイール：拡大縮小　ドラッグ：移動",
            foreground="#868e96",
        )
        self.header_hint.grid(row=0, column=0, sticky="w")
        ttk.Button(header, text="全体表示", command=self.fit).grid(
            row=0, column=1, sticky="e"
        )

        self.canvas = tk.Canvas(
            self,
            background="#ffffff",
            highlightthickness=1,
            highlightbackground="#ced4da",
            cursor="crosshair",
        )
        self.canvas.grid(row=1, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", self._on_resize)
        self.canvas.bind("<ButtonPress-1>", self._on_drag_start)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_drag_end)
        self.canvas.bind("<Motion>", self._on_hover)
        self.canvas.bind("<Leave>", self._on_leave)
        self.canvas.bind(
            "<Button-3>", lambda _event: self.clear_measurement()
        )
        self.canvas.bind("<Double-Button-1>", lambda _event: self.fit())
        self.canvas.bind("<MouseWheel>", self._on_mouse_wheel)
        self.canvas.bind("<Button-4>", lambda event: self._zoom(event, 1.1))
        self.canvas.bind("<Button-5>", lambda event: self._zoom(event, 1 / 1.1))

        self.status = ttk.Label(self, text="", anchor="w", justify="left")
        self.status.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        self.measure_status = ttk.Label(
            self,
            text="",
            anchor="w",
            justify="left",
            foreground="#8a2be2",
            font=("", 10, "bold"),
        )
        self.measure_status.grid(row=3, column=0, sticky="ew", pady=(2, 0))

    def clear(self) -> None:
        self.preview = None
        self.transform = None
        self.auto_fit = True
        self.layer_colors = {}
        self.message = self.empty_message
        self.message_color = "#868e96"
        self.status.config(text="", foreground="#f2f2f2" if self.dark else "#17202a")
        self.measure_points = []
        self.selected_primitive_index = None
        self.diff_indices = set()
        self.hover_snap = None
        self.measure_status.config(text="")
        self._redraw()

    def set_preview(self, preview: Preview, filename: str) -> None:
        self.preview = preview
        self.transform = None
        self.auto_fit = True
        layers = sorted({primitive.layer for primitive in preview.primitives})
        self.layer_colors = {"0": "#212529"}
        for index, layer in enumerate(
            layer for layer in layers if layer != "0"
        ):
            self.layer_colors[layer] = LAYER_PALETTE[
                index % len(LAYER_PALETTE)
            ]
        self.message = "描画できる実体が無い。"
        self.message_color = "#868e96"

        parts = [
            filename,
            f"表示 {preview.drawn_count}/{preview.entity_count} 実体",
        ]
        if preview.bounds is not None:
            min_x, min_y, max_x, max_y = preview.bounds
            parts.append(
                f"範囲 {max_x - min_x:.3f} × {max_y - min_y:.3f}"
            )
        if preview.unsupported_count:
            parts.append(f"未対応 {preview.unsupported_count} 件")
        if preview.hidden_count:
            parts.append(f"非表示 {preview.hidden_count} 件")
        if preview.truncated_count:
            parts.append(f"描画上限超過 {preview.truncated_count} 件")
        self.status.config(text="｜".join(parts), foreground="#f2f2f2" if self.dark else "#17202a")
        self.measure_points = []
        self.selected_primitive_index = None
        self.diff_indices = set()
        self.hover_snap = None
        self._update_measure_instruction()
        self.fit()

    def set_error(self, filename: str, error: Exception) -> None:
        self.preview = None
        self.transform = None
        self.auto_fit = True
        self.layer_colors = {}
        self.message = f"プレビューできない。\n{error}"
        self.message_color = "#b00020"
        self.status.config(
            text=f"{filename}｜読込エラー", foreground="#b00020"
        )
        self.measure_points = []
        self.selected_primitive_index = None
        self.diff_indices = set()
        self.hover_snap = None
        self.measure_status.config(text="")
        self._redraw()

    def set_diff(self, indices) -> None:
        self.diff_indices = set(indices or ())
        self._redraw()

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.clear_measurement()

    def clear_measurement(self) -> None:
        self.measure_points = []
        self.selected_primitive_index = None
        self.diff_indices = set()
        self.hover_snap = None
        self._update_measure_instruction()
        self._redraw()

    def set_theme(self, dark: bool) -> None:
        self.dark = dark
        self.canvas.config(
            background="#000000" if dark else "#ffffff",
            highlightbackground="#333333" if dark else "#ced4da",
        )
        self.header_hint.config(
            foreground="#b8b8b8" if dark else "#868e96"
        )
        if "読込エラー" not in self.status.cget("text"):
            self.status.config(foreground="#f2f2f2" if dark else "#17202a")
        self.measure_status.config(
            foreground="#c084fc" if dark else "#8a2be2"
        )
        self._redraw()

    def _theme_color(self, color: str) -> str:
        if not self.dark:
            return color
        if color == "#212529":
            return "#f1f3f5"
        if color == "#868e96":
            return "#adb5bd"
        return color

    def _update_measure_instruction(self) -> None:
        if self.preview is None:
            self.measure_status.config(text="")
        elif self.mode == "distance":
            if len(self.measure_points) == 1:
                snap = self.measure_points[0]
                self.measure_status.config(
                    text=(
                        "距離：2点目をクリック"
                        f"（P1 ({snap.point[0]:.3f}, {snap.point[1]:.3f})、"
                        f"{snap.label}）"
                    )
                )
            else:
                self.measure_status.config(text="距離：1点目をクリック")
        elif self.mode == "angle":
            labels = ("始点をクリック", "頂点をクリック", "終点をクリック")
            index = min(len(self.measure_points), 2)
            self.measure_status.config(text=f"角度：{labels[index]}")
        elif self.mode == "shape":
            self.measure_status.config(text="形状：計測する実体をクリック")
        else:
            self.measure_status.config(text="")

    def _snap_at(self, event: tk.Event) -> SnapResult | None:
        if self.preview is None or self.transform is None:
            return None
        world = self.transform.inverse((event.x, event.y))
        return snap_point(self.preview, world, 12 / self.transform.scale)

    def _on_hover(self, event: tk.Event) -> None:
        if self._drag_start is not None:
            return
        if self.mode == "move" or self.preview is None:
            if self.hover_snap is not None:
                self.hover_snap = None
                self._redraw()
            return
        self.hover_snap = self._snap_at(event)
        self._redraw()

    def _on_leave(self, _event: tk.Event) -> None:
        self.hover_snap = None
        self._redraw()

    def _handle_measure_click(self, event: tk.Event) -> None:
        if self.preview is None or self.transform is None:
            return
        world = self.transform.inverse((event.x, event.y))
        tolerance = 12 / self.transform.scale
        if self.mode == "shape":
            hit = nearest_primitive(self.preview, world, tolerance)
            if hit is None:
                self.selected_primitive_index = None
                self.measure_status.config(
                    text="形状：近くに実体が無い。拡大してクリックすること。"
                )
                self._redraw()
                return
            index, primitive, _dist = hit
            self.selected_primitive_index = index
            self.measure_points = []
            self.measure_status.config(
                text=format_shape_result(primitive_metrics(primitive))
            )
            self._redraw()
            return

        snap = snap_point(self.preview, world, tolerance)
        required = 2 if self.mode == "distance" else 3
        if len(self.measure_points) >= required:
            self.measure_points = []
        self.measure_points.append(snap)
        self.selected_primitive_index = None
        if len(self.measure_points) < required:
            self._update_measure_instruction()
            self._redraw()
            return
        points = [item.point for item in self.measure_points]
        if self.mode == "distance":
            self.measure_status.config(
                text=format_distance_result(
                    measure_distance(points[0], points[1])
                )
            )
        elif self.mode == "angle":
            self.measure_status.config(
                text=format_angle_result(
                    measure_angle(points[0], points[1], points[2])
                )
            )
        self._redraw()

    def fit(self) -> None:
        self.auto_fit = True
        if self.preview is not None and self.preview.bounds is not None:
            width = self.canvas.winfo_width()
            height = self.canvas.winfo_height()
            if width > 1 and height > 1:
                self.transform = fit_transform(
                    self.preview.bounds, width, height
                )
        self._redraw()

    def _on_resize(self, event: tk.Event) -> None:
        self.status.config(wraplength=max(event.width, 1))
        self.measure_status.config(wraplength=max(event.width, 1))
        if self.auto_fit:
            self.fit()
        else:
            self._redraw()

    def _on_drag_start(self, event: tk.Event) -> None:
        self._drag_start = (event.x, event.y)
        self._down_position = (event.x, event.y)
        self.canvas.config(cursor="fleur")

    def _on_drag(self, event: tk.Event) -> None:
        if self._drag_start is None or self.transform is None:
            return
        if self.mode != "move" and self._down_position is not None:
            moved = math.hypot(
                event.x - self._down_position[0],
                event.y - self._down_position[1],
            )
            if moved <= 5:
                return
        dx = event.x - self._drag_start[0]
        dy = event.y - self._drag_start[1]
        self._drag_start = (event.x, event.y)
        self.transform = ViewTransform(
            scale=self.transform.scale,
            offset_x=self.transform.offset_x + dx,
            offset_y=self.transform.offset_y + dy,
        )
        self.auto_fit = False
        self._redraw()

    def _on_drag_end(self, event: tk.Event) -> None:
        was_click = (
            self._down_position is not None
            and math.hypot(
                event.x - self._down_position[0],
                event.y - self._down_position[1],
            )
            <= 5
        )
        self._drag_start = None
        self._down_position = None
        self.canvas.config(cursor="crosshair")
        if was_click and self.mode != "move":
            self._handle_measure_click(event)

    def _on_mouse_wheel(self, event: tk.Event) -> None:
        delta = getattr(event, "delta", 0)
        if delta == 0:
            return
        # Windows は 120 単位、macOS は小さい増分で届く
        steps = delta / 120 if abs(delta) >= 40 else delta
        steps = max(-5.0, min(5.0, steps))
        self._zoom(event, 1.1**steps)

    def _zoom(self, event: tk.Event, factor: float) -> None:
        if self.transform is None:
            return
        world = self.transform.inverse((event.x, event.y))
        scale = max(1e-9, min(1e9, self.transform.scale * factor))
        self.transform = ViewTransform(
            scale=scale,
            offset_x=event.x - world[0] * scale,
            offset_y=event.y + world[1] * scale,
        )
        self.auto_fit = False
        self._redraw()

    def _redraw(self) -> None:
        canvas = self.canvas
        canvas.delete("all")
        width = canvas.winfo_width()
        height = canvas.winfo_height()
        if width <= 1 or height <= 1:
            return
        if (
            self.preview is None
            or not self.preview.primitives
            or self.preview.bounds is None
        ):
            canvas.create_text(
                width / 2,
                height / 2,
                text=self.message,
                fill=self._theme_color(self.message_color),
                justify="center",
                width=max(width - 32, 1),
            )
            return
        if self.transform is None:
            self.transform = fit_transform(self.preview.bounds, width, height)

        self._draw_grid(width, height)
        ordered = [
            p for p in self.preview.primitives
            if p.entity_index not in self.diff_indices
        ] + [
            p for p in self.preview.primitives
            if p.entity_index in self.diff_indices
        ]
        for primitive in ordered:
            is_diff = primitive.entity_index in self.diff_indices
            color = "#e03131" if is_diff else self._theme_color(
                primitive.color
                or self.layer_colors.get(primitive.layer, "#212529")
            )
            if primitive.kind == "polyline":
                points = list(primitive.points)
                if primitive.closed and len(points) > 1:
                    points.append(points[0])
                coords: list[float] = []
                for point in points:
                    coords.extend(self.transform.apply(point))
                if len(coords) == 2:
                    self._draw_point(coords[0], coords[1], color)
                elif len(coords) >= 4:
                    canvas.create_line(
                        *coords,
                        fill=color,
                        width=3.0 if is_diff else 1.4,
                        dash=(4, 3) if primitive.dashed else None,
                    )
            elif primitive.kind == "point" and primitive.points:
                x, y = self.transform.apply(primitive.points[0])
                self._draw_point(x, y, color)
            elif primitive.kind == "text" and primitive.points:
                x, y = self.transform.apply(primitive.points[0])
                if primitive.height > 0:
                    size = round(primitive.height * self.transform.scale)
                    size = max(6, min(64, size))
                else:
                    size = 10
                canvas.create_text(
                    x,
                    y,
                    text=primitive.text,
                    fill=color,
                    anchor="sw",
                    angle=primitive.rotation,
                    font=("", size),
                )
        self._draw_measurement_overlay()

    def _draw_measurement_overlay(self) -> None:
        if self.transform is None or self.preview is None:
            return
        canvas = self.canvas
        color = "#d6336c"
        if self.selected_primitive_index is not None:
            primitive = self.preview.primitives[
                self.selected_primitive_index
            ]
            if primitive.kind == "polyline":
                points = list(primitive.points)
                if primitive.closed and len(points) > 1:
                    points.append(points[0])
                coords: list[float] = []
                for point in points:
                    coords.extend(self.transform.apply(point))
                if len(coords) >= 4:
                    canvas.create_line(*coords, fill=color, width=3)
            elif primitive.points:
                x, y = self.transform.apply(primitive.points[0])
                self._draw_measure_marker(x, y, color, 7)
            if primitive.center is not None:
                x, y = self.transform.apply(primitive.center)
                self._draw_measure_marker(x, y, color, 6)

        points = [snap.point for snap in self.measure_points]
        if len(points) >= 2:
            if self.mode == "angle" and len(points) >= 3:
                ordered = [points[0], points[1], points[2]]
            else:
                ordered = points
            coords = []
            for point in ordered:
                coords.extend(self.transform.apply(point))
            canvas.create_line(
                *coords, fill=color, width=2.2, dash=(6, 4)
            )
        for index, point in enumerate(points):
            x, y = self.transform.apply(point)
            self._draw_measure_marker(x, y, color, 6)
            self._draw_measure_label(f"P{index + 1}", x + 9, y - 9, color)
        if self.mode == "distance" and len(points) == 2:
            result = measure_distance(points[0], points[1])
            midpoint = (
                (points[0][0] + points[1][0]) / 2,
                (points[0][1] + points[1][1]) / 2,
            )
            x, y = self.transform.apply(midpoint)
            self._draw_measure_label(
                f"{result['distance']:.3f}", x, y - 12, color, centered=True
            )
        if self.mode == "angle" and len(points) == 3:
            result = measure_angle(points[0], points[1], points[2])
            vx, vy = self.transform.apply(points[1])
            self._draw_measure_label(
                f"{result['angle_deg']:.3f}°",
                vx,
                vy - 42,
                color,
                centered=True,
            )
        if self.hover_snap is not None and self.mode != "move":
            x, y = self.transform.apply(self.hover_snap.point)
            hover_color = "#7048e8"
            self._draw_measure_marker(x, y, hover_color, 7)
            self._draw_measure_label(
                (
                    f"{self.hover_snap.label} "
                    f"({self.hover_snap.point[0]:.3f}, "
                    f"{self.hover_snap.point[1]:.3f})"
                ),
                x + 10,
                y + 16,
                hover_color,
            )

    def _draw_measure_marker(
        self, x: float, y: float, color: str, radius: float
    ) -> None:
        canvas = self.canvas
        canvas.create_oval(
            x - radius,
            y - radius,
            x + radius,
            y + radius,
            fill="#000000" if self.dark else "#ffffff",
            outline=color,
            width=2,
        )
        canvas.create_line(x - radius, y, x + radius, y, fill=color, width=2)
        canvas.create_line(x, y - radius, x, y + radius, fill=color, width=2)

    def _draw_measure_label(
        self,
        text: str,
        x: float,
        y: float,
        color: str,
        centered: bool = False,
    ) -> None:
        canvas = self.canvas
        item = canvas.create_text(
            x,
            y,
            text=text,
            fill=color,
            anchor="center" if centered else "w",
            font=("", 11, "bold"),
        )
        bbox = canvas.bbox(item)
        if bbox is not None:
            width = canvas.winfo_width()
            height = canvas.winfo_height()
            dx = 0.0
            dy = 0.0
            if bbox[0] - 5 < 2:
                dx = 2 - (bbox[0] - 5)
            elif bbox[2] + 5 > width - 2:
                dx = width - 2 - (bbox[2] + 5)
            if bbox[1] - 2 < 2:
                dy = 2 - (bbox[1] - 2)
            elif bbox[3] + 2 > height - 2:
                dy = height - 2 - (bbox[3] + 2)
            if dx or dy:
                canvas.move(item, dx, dy)
                bbox = canvas.bbox(item)
            rect = canvas.create_rectangle(
                bbox[0] - 5,
                bbox[1] - 2,
                bbox[2] + 5,
                bbox[3] + 2,
                fill="#000000" if self.dark else "#ffffff",
                outline=color,
            )
            canvas.tag_raise(item, rect)

    def _draw_point(self, x: float, y: float, color: str) -> None:
        radius = 3.5
        self.canvas.create_oval(
            x - radius,
            y - radius,
            x + radius,
            y + radius,
            outline=color,
            width=1.4,
        )
        self.canvas.create_line(x - radius, y, x + radius, y, fill=color)
        self.canvas.create_line(x, y - radius, x, y + radius, fill=color)

    def _draw_grid(self, width: int, height: int) -> None:
        assert self.transform is not None
        min_x, min_y = self.transform.inverse((0, height))
        max_x, max_y = self.transform.inverse((width, 0))

        raw_spacing = 80 / self.transform.scale
        exponent = math.floor(math.log10(raw_spacing)) if raw_spacing > 0 else 0
        spacing = 10**exponent
        for candidate in (1, 2, 5, 10):
            if candidate * 10**exponent >= raw_spacing:
                spacing = candidate * 10**exponent
                break

        def lines(start: float, end: float):
            value = math.ceil(start / spacing) * spacing
            count = 0
            while value <= end and count < 200:
                yield value
                value += spacing
                count += 1

        for world_x in lines(min_x, max_x):
            x, _y = self.transform.apply((world_x, 0.0))
            is_axis = abs(world_x) < spacing * 1e-9
            self.canvas.create_line(
                x,
                0,
                x,
                height,
                fill=("#666666" if is_axis else "#222222") if self.dark else ("#adb5bd" if is_axis else "#e9ecef"),
                dash=(4, 4) if is_axis else None,
            )
        for world_y in lines(min_y, max_y):
            _x, y = self.transform.apply((0.0, world_y))
            is_axis = abs(world_y) < spacing * 1e-9
            self.canvas.create_line(
                0,
                y,
                width,
                y,
                fill=("#666666" if is_axis else "#222222") if self.dark else ("#adb5bd" if is_axis else "#e9ecef"),
                dash=(4, 4) if is_axis else None,
            )


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("DXF Checker — DXF比較・プレビュー")
        self.geometry("1240x880")
        self.minsize(980, 700)

        self.path_a = tk.StringVar()
        self.path_b = tk.StringVar()
        self.tol = tk.StringVar(value="0.001")
        self.ignore_layer = tk.BooleanVar(value=False)
        self.ignore_text = tk.BooleanVar(value=False)
        self.ignore_attrs = tk.BooleanVar(value=False)
        self._preview_after: dict[str, str | None] = {
            "a": None, "b": None, "p": None,
        }
        self.path_p = tk.StringVar()
        self.dark_mode = tk.BooleanVar(value=False)

        outer = ttk.Frame(self, padding=12)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(1, weight=1)

        measure_container = ttk.Frame(outer)
        measure_container.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        measure_container.columnconfigure(0, weight=1)
        self.measure_expanded = tk.BooleanVar(value=False)
        self.measure_toggle = ttk.Button(
            measure_container,
            text="▸ 計測（移動）",
            command=self._toggle_measure,
        )
        self.measure_toggle.grid(row=0, column=0, sticky="w")
        measure_bar = ttk.Frame(measure_container)
        measure_bar.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        measure_bar.grid_remove()
        self.measure_bar = measure_bar
        self.measure_mode = tk.StringVar(value="move")
        for mode, label in MEASURE_MODES:
            ttk.Radiobutton(
                measure_bar,
                text=label,
                value=mode,
                variable=self.measure_mode,
                command=self._on_measure_mode_changed,
            ).pack(side="left", padx=(0, 6))
        ttk.Button(
            measure_bar,
            text="計測をクリア",
            command=self._clear_measurements,
        ).pack(side="left", padx=(8, 12))
        self.measure_hint = ttk.Label(
            measure_bar, text=MEASURE_HINTS["move"], foreground="#68707a"
        )
        self.measure_hint.pack(side="left")
        ttk.Checkbutton(
            measure_container,
            text="ダークモード",
            variable=self.dark_mode,
            command=self._apply_theme,
        ).grid(row=0, column=1, sticky="e")

        notebook = ttk.Notebook(outer)
        notebook.grid(row=1, column=0, sticky="nsew")
        preview_frame = ttk.Frame(notebook, padding=12)
        notebook.add(preview_frame, text="プレビュー")
        frame = ttk.Frame(notebook, padding=12)
        notebook.add(frame, text="比較")
        notebook.select(preview_frame)
        self.bind_all("<Escape>", self._on_escape)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(5, weight=3)
        frame.rowconfigure(7, weight=2)

        self._file_row(frame, 0, "DXF A", self.path_a, "a")
        self._file_row(frame, 1, "DXF B", self.path_b, "b")

        ttk.Label(frame, text="許容差").grid(
            row=2, column=0, sticky="e", padx=(0, 8), pady=4
        )
        tol_row = ttk.Frame(frame)
        tol_row.grid(row=2, column=1, sticky="w", pady=4)
        ttk.Entry(tol_row, textvariable=self.tol, width=12).pack(side="left")
        ttk.Label(
            tol_row, text="（DXF 単位、通常 mm。座標がこの範囲内で一致すれば等しい）"
        ).pack(side="left", padx=(6, 0))

        options = ttk.Frame(frame)
        options.grid(row=3, column=1, sticky="w", pady=4)
        ttk.Checkbutton(
            options, text="レイヤ名を無視", variable=self.ignore_layer
        ).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(
            options, text="TEXT/MTEXT を無視", variable=self.ignore_text
        ).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(
            options, text="色・線種等の属性を無視", variable=self.ignore_attrs
        ).pack(side="left")

        actions = ttk.Frame(frame)
        actions.grid(row=4, column=1, sticky="w", pady=8)
        ttk.Button(actions, text="判定する", command=self._judge).pack(
            side="left"
        )
        ttk.Button(
            actions,
            text="両ファイルをクリア",
            command=self._clear_files,
        ).pack(side="left", padx=(8, 0))
        previews = ttk.Frame(frame)
        previews.grid(
            row=5, column=0, columnspan=4, sticky="nsew", pady=4
        )
        previews.columnconfigure(0, weight=1, uniform="preview")
        previews.columnconfigure(1, weight=1, uniform="preview")
        previews.rowconfigure(0, weight=1)
        self.preview_a = PreviewPane(
            previews,
            "プレビュー A",
            "DXF A を選択するとプレビューを表示する。",
        )
        self.preview_a.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.preview_b = PreviewPane(
            previews,
            "プレビュー B",
            "DXF B を選択するとプレビューを表示する。",
        )
        self.preview_b.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        self.previews = {"a": self.preview_a, "b": self.preview_b}
        self.path_vars = {"a": self.path_a, "b": self.path_b}

        self.verdict = tk.Label(
            frame, text="ファイルを選択して「判定する」を押すこと。",
            font=("", 14, "bold"), anchor="w",
        )
        self.verdict.grid(row=6, column=0, columnspan=4, sticky="we", pady=4)

        self.output = scrolledtext.ScrolledText(frame, wrap="none", height=9)
        self.output.grid(
            row=7, column=0, columnspan=4, sticky="nsew", pady=4
        )

        # プレビュータブ（比較とは独立した1ファイル表示）
        preview_frame.columnconfigure(1, weight=1)
        preview_frame.rowconfigure(1, weight=3)
        preview_frame.rowconfigure(2, weight=1)
        ttk.Label(preview_frame, text="DXF ファイル").grid(
            row=0, column=0, sticky="e", padx=(0, 8), pady=4
        )
        ttk.Entry(preview_frame, textvariable=self.path_p).grid(
            row=0, column=1, sticky="we", pady=4
        )
        ttk.Button(
            preview_frame,
            text="選択…",
            command=self._choose_preview,
        ).grid(row=0, column=2, padx=(8, 0), pady=4)
        ttk.Button(
            preview_frame,
            text="クリア",
            command=self._clear_preview,
        ).grid(row=0, column=3, padx=(8, 0), pady=4)
        self.preview_p = PreviewPane(
            preview_frame,
            "プレビュー",
            "DXF ファイルを選択するとプレビューを表示する。",
        )
        self.preview_p.grid(
            row=1, column=0, columnspan=4, sticky="nsew", pady=4
        )
        self.preview_info = scrolledtext.ScrolledText(
            preview_frame, wrap="none", height=8
        )
        self.preview_info.grid(
            row=2, column=0, columnspan=4, sticky="nsew", pady=4
        )
        self.preview_info.insert(
            "1.0", "ファイルを選択すると情報を表示する。"
        )
        self.previews["p"] = self.preview_p

        self._apply_theme()
        self.path_p.trace_add(
            "write", lambda *_args: self._schedule_previewer()
        )
        for side, variable in self.path_vars.items():
            variable.trace_add(
                "write",
                lambda *_args, side=side: self._schedule_preview(side),
            )

    def _apply_theme(self) -> None:
        dark = self.dark_mode.get()
        bg = "#000000" if dark else "#f4f6f8"
        card = "#0d0d0d" if dark else "#ffffff"
        text = "#f2f2f2" if dark else "#17202a"
        muted = "#b8b8b8" if dark else "#68707a"
        border = "#333333" if dark else "#d5dbe1"
        accent = "#4da3ff" if dark else "#1769aa"
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", background=bg, foreground=text)
        style.configure("TFrame", background=bg)
        style.configure("TLabel", background=bg, foreground=text)
        style.configure(
            "TButton",
            background=card,
            foreground=text,
            bordercolor=border,
            focusthickness=1,
            focuscolor=accent,
        )
        style.map(
            "TButton",
            background=[("active", "#1a1a1a" if dark else "#eaf4fb")],
        )
        style.configure(
            "TEntry",
            fieldbackground=card,
            foreground=text,
            bordercolor=border,
            insertcolor=text,
        )
        style.configure("TCheckbutton", background=bg, foreground=text)
        style.configure("TRadiobutton", background=bg, foreground=text)
        style.configure(
            "TLabelframe", background=bg, foreground=text, bordercolor=border
        )
        style.configure(
            "TLabelframe.Label", background=bg, foreground=text
        )
        style.configure("TNotebook", background=bg, bordercolor=border)
        style.configure(
            "TNotebook.Tab",
            background=card,
            foreground=muted,
            padding=(18, 6),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", accent)],
            foreground=[("selected", "#ffffff")],
        )
        self.configure(background=bg)
        self.measure_hint.config(foreground=muted)
        verdict_text = self.verdict.cget("text")
        if verdict_text.startswith("等しい"):
            verdict_fg = "#4ade80" if dark else "#0a7d28"
        elif verdict_text.startswith(("等しくない", "エラー")):
            verdict_fg = "#ff6b6b" if dark else "#b00020"
        else:
            verdict_fg = text
        self.verdict.config(background=bg, fg=verdict_fg)
        self.output.config(
            background=card,
            foreground=text,
            insertbackground=text,
            highlightbackground=border,
            highlightcolor=accent,
        )
        self.preview_info.config(
            background=card,
            foreground=text,
            insertbackground=text,
            highlightbackground=border,
            highlightcolor=accent,
        )
        for pane in self.previews.values():
            pane.set_theme(dark)

    def _on_escape(self, _event=None) -> None:
        if self.measure_mode.get() != "move":
            self.measure_mode.set("move")
            self._on_measure_mode_changed()

    def _toggle_measure(self) -> None:
        expanded = not self.measure_expanded.get()
        self.measure_expanded.set(expanded)
        if expanded:
            self.measure_bar.grid()
        else:
            self.measure_bar.grid_remove()
        self._update_measure_toggle()

    def _update_measure_toggle(self) -> None:
        label = dict(MEASURE_MODES)[self.measure_mode.get()]
        arrow = "▾" if self.measure_expanded.get() else "▸"
        self.measure_toggle.config(text=f"{arrow} 計測（{label}）")

    def _on_measure_mode_changed(self) -> None:
        mode = self.measure_mode.get()
        self.measure_hint.config(text=MEASURE_HINTS[mode])
        self._update_measure_toggle()
        for pane in self.previews.values():
            pane.set_mode(mode)

    def _clear_measurements(self) -> None:
        for pane in self.previews.values():
            pane.clear_measurement()

    def _file_row(self, frame, row, label, variable, side) -> None:
        ttk.Label(frame, text=label).grid(
            row=row, column=0, sticky="e", padx=(0, 8), pady=4
        )
        ttk.Entry(frame, textvariable=variable).grid(
            row=row, column=1, sticky="we", pady=4
        )
        ttk.Button(
            frame,
            text="選択…",
            command=lambda: self._choose(variable, side),
        ).grid(row=row, column=2, padx=(8, 0), pady=4)
        ttk.Button(
            frame,
            text="クリア",
            command=lambda: self._clear_file(side),
        ).grid(row=row, column=3, padx=(8, 0), pady=4)

    def _clear_file(self, side: str) -> None:
        after_id = self._preview_after[side]
        if after_id is not None:
            self.after_cancel(after_id)
            self._preview_after[side] = None
        self.path_vars[side].set("")
        # set("") の trace で予約されたプレビュー更新も取り消す
        after_id = self._preview_after[side]
        if after_id is not None:
            self.after_cancel(after_id)
            self._preview_after[side] = None
        self.previews[side].clear()
        self.preview_a.set_diff(())
        self.preview_b.set_diff(())
        self.verdict.config(
            text="ファイルを選択して「判定する」を押すこと。",
            fg="#f2f2f2" if self.dark_mode.get() else "#212529",
        )
        self.output.delete("1.0", "end")

    def _clear_files(self) -> None:
        self._clear_file("a")
        self._clear_file("b")

    def _choose(self, variable: tk.StringVar, side: str) -> None:
        path = filedialog.askopenfilename(
            title="DXF ファイルを選択",
            filetypes=[("DXF ファイル", "*.dxf"), ("すべてのファイル", "*.*")],
        )
        if path:
            variable.set(path)
            self._update_preview(side)

    def _schedule_preview(self, side: str) -> None:
        after_id = self._preview_after[side]
        if after_id is not None:
            self.after_cancel(after_id)
        self._preview_after[side] = self.after(
            250, lambda: self._update_preview(side)
        )

    def _update_preview(self, side: str) -> None:
        after_id = self._preview_after[side]
        if after_id is not None:
            self.after_cancel(after_id)
            self._preview_after[side] = None
        path = self.path_vars[side].get().strip()
        pane = self.previews[side]
        if not path:
            pane.clear()
            return
        try:
            doc = parse_document(read_bytes(path))
        except (OSError, DxfError) as exc:
            pane.set_error(Path(path).name or path, exc)
            return
        pane.set_preview(build_preview(doc), Path(path).name or path)

    def _choose_preview(self) -> None:
        path = filedialog.askopenfilename(
            title="DXF ファイルを選択",
            filetypes=[("DXF ファイル", "*.dxf"), ("すべてのファイル", "*.*")],
        )
        if path:
            self.path_p.set(path)
            self._update_previewer()

    def _clear_preview(self) -> None:
        after_id = self._preview_after["p"]
        if after_id is not None:
            self.after_cancel(after_id)
            self._preview_after["p"] = None
        self.path_p.set("")
        after_id = self._preview_after["p"]
        if after_id is not None:
            self.after_cancel(after_id)
            self._preview_after["p"] = None
        self.preview_p.clear()
        self.preview_info.delete("1.0", "end")
        self.preview_info.insert(
            "1.0", "ファイルを選択すると情報を表示する。"
        )

    def _schedule_previewer(self) -> None:
        after_id = self._preview_after["p"]
        if after_id is not None:
            self.after_cancel(after_id)
        self._preview_after["p"] = self.after(250, self._update_previewer)

    def _update_previewer(self) -> None:
        after_id = self._preview_after["p"]
        if after_id is not None:
            self.after_cancel(after_id)
            self._preview_after["p"] = None
        path = self.path_p.get().strip()
        if not path:
            self.preview_p.clear()
            return
        name = Path(path).name or path
        try:
            doc = parse_document(read_bytes(path))
        except (OSError, DxfError) as exc:
            self.preview_p.set_error(name, exc)
            self.preview_info.delete("1.0", "end")
            self.preview_info.insert("1.0", f"読込エラー: {exc}")
            return
        self.preview_p.set_preview(build_preview(doc), name)
        by_type: Counter = Counter()
        by_layer: Counter = Counter()
        for entity in doc.entities:
            if entity.context != "":
                continue
            by_type[entity.type] += 1
            by_layer[entity.layer()] += 1
        lines = [
            f"ファイル: {name}",
            f"形式: $ACADVER={doc.acadver} $INSUNITS={doc.insunits}",
            f"モデル空間実体数: {sum(by_type.values())} 件",
            "種類別実体数:",
            *(f"  {kind}: {by_type[kind]}" for kind in sorted(by_type)),
            "レイヤ別実体数:",
            *(f"  {layer}: {by_layer[layer]}" for layer in sorted(by_layer)),
        ]
        self.preview_info.delete("1.0", "end")
        self.preview_info.insert("1.0", "\n".join(lines))

    def _judge(self) -> None:
        path_a = self.path_a.get().strip()
        path_b = self.path_b.get().strip()
        if not path_a or not path_b:
            messagebox.showwarning(
                "DXF Checker", "DXF A と DXF B の両方を指定すること。"
            )
            return
        try:
            tol = float(self.tol.get())
            if tol <= 0:
                raise ValueError
        except ValueError:
            messagebox.showwarning(
                "DXF Checker", "許容差は正の数値で入力すること。"
            )
            return
        opts = Options(
            tol=tol,
            ignore_layer=self.ignore_layer.get(),
            ignore_text=self.ignore_text.get(),
            ignore_attrs=self.ignore_attrs.get(),
        )
        loaded = {}
        errors = []
        for side, label, path in (
            ("a", "DXF A", path_a),
            ("b", "DXF B", path_b),
        ):
            try:
                data = read_bytes(path)
                doc = parse_document(data)
            except (OSError, DxfError) as exc:
                self.previews[side].set_error(Path(path).name or path, exc)
                errors.append(f"{label}: {exc}")
            else:
                self.previews[side].set_preview(
                    build_preview(doc), Path(path).name or path
                )
                loaded[side] = (data, doc)
        if errors:
            self.verdict.config(text="エラー", fg="#b00020")
            self._show("\n".join(f"エラー: {error}" for error in errors))
            return
        data_a, doc_a = loaded["a"]
        data_b, doc_b = loaded["b"]
        comp = compare(data_a, data_b, doc_a, doc_b, opts)
        self.preview_a.set_diff(
            diff_entity_indices(doc_a, comp.result.only_a)
        )
        self.preview_b.set_diff(
            diff_entity_indices(doc_b, comp.result.only_b)
        )
        if comp.equal:
            self.verdict.config(
                text=f"等しい（レベル{comp.level}）", fg="#0a7d28"
            )
        else:
            self.verdict.config(
                text=(
                    "等しくない（赤色・太線が差分実体："
                    f"A {len(comp.result.only_a)} 件／"
                    f"B {len(comp.result.only_b)} 件）"
                ),
                fg="#b00020",
            )
        self._show(format_report(comp, path_a, path_b, opts, doc_a, doc_b))

    def _show(self, text: str) -> None:
        self.output.delete("1.0", "end")
        self.output.insert("1.0", text)


def main(argv: list[str] | None = None) -> None:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["--self-test"]:
        if len(args) != 2:
            raise SystemExit("使い方: --self-test <結果JSONのパス>")
        receipt = run_self_test(args[1])
        raise SystemExit(0 if receipt["ok"] else 1)
    App().mainloop()


if __name__ == "__main__":
    main()
