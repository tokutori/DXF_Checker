"use strict";

const PYODIDE_INDEX_URL = "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/";
const PYTHON_MODULES = [
  "__init__.py",
  "dxf.py",
  "compare.py",
  "preview.py",
  "web_api.py",
];
const LAYER_PALETTE = [
  "#1971c2", "#e03131", "#2f9e44", "#e8a100", "#1098ad", "#c2255c",
  "#7048e8", "#f76707", "#0ca678", "#862e9c", "#3b5bdb", "#a61e4d",
];

function isDarkTheme() {
  return document.documentElement.dataset.theme === "dark";
}

function themeColor(color) {
  // プレビューは両テーマとも濃紺（ブループリント）背景である
  if (color === "#212529") return "#f1f3f5";
  if (color === "#868e96") return "#adb5bd";
  return color;
}

function canvasBackground() {
  return isDarkTheme() ? "#000000" : "#103966";
}

const elements = {
  runtimeStatus: document.getElementById("runtimeStatus"),
  tol: document.getElementById("tol"),
  ignoreLayer: document.getElementById("ignoreLayer"),
  ignoreText: document.getElementById("ignoreText"),
  ignoreAttrs: document.getElementById("ignoreAttrs"),
  judgeBtn: document.getElementById("judgeBtn"),
  sampleBtn: document.getElementById("sampleBtn"),
  sampleDiffBtn: document.getElementById("sampleDiffBtn"),
  diffLegend: document.getElementById("diffLegend"),
  resultSection: document.getElementById("resultSection"),
  verdict: document.getElementById("verdict"),
  report: document.getElementById("report"),
};

let pyodide = null;
let previewJson = null;
let analyzeJson = null;
let runtimeReady = false;

const files = {
  a: { name: "", bytes: null },
  b: { name: "", bytes: null },
  p: { name: "", bytes: null },
};

function fitTransform(bounds, width, height, padding = 18) {
  const [minX, minY, maxX, maxY] = bounds;
  let spanX = maxX - minX;
  let spanY = maxY - minY;
  const floor = Math.max(spanX, spanY) * 0.05 || 1;
  spanX = Math.max(spanX, floor);
  spanY = Math.max(spanY, floor);
  const scale = Math.min(
    Math.max(width - padding * 2, 1) / spanX,
    Math.max(height - padding * 2, 1) / spanY,
  );
  const centerX = (minX + maxX) / 2;
  const centerY = (minY + maxY) / 2;
  return {
    scale,
    offsetX: width / 2 - centerX * scale,
    offsetY: height / 2 + centerY * scale,
  };
}

const MEASURE_HINTS = {
  move: "ドラッグで移動、ホイールで拡大縮小する。",
  distance: "距離：プレビュー上で2点をクリックする。頂点・中心・中点・線分上へスナップする。",
  angle: "角度：始点、頂点、終点の順に3点をクリックする。",
  shape: "形状：線分・輪郭・円・円弧・楕円などの実体をクリックする。",
};
const SNAP_LABELS = {
  vertex: "頂点",
  center: "中心",
  midpoint: "中点",
  segment: "線分上",
  free: "自由点",
};
const SHAPE_LABELS = {
  line: "線分",
  polyline: "ポリライン",
  circle: "円",
  arc: "円弧",
  ellipse: "楕円",
  spline: "スプライン",
  polygon: "閉じた輪郭",
  point: "点",
  text: "文字",
};

function pointDistance(p1, p2) {
  return Math.hypot(p2[0] - p1[0], p2[1] - p1[1]);
}

function fmt(value) {
  return Number(value).toFixed(3);
}

function pointText(point) {
  return `(${fmt(point[0])}, ${fmt(point[1])})`;
}

function primitiveSegments(primitive) {
  if (primitive.kind !== "polyline" || primitive.points.length < 2) return [];
  const segments = [];
  for (let i = 0; i < primitive.points.length - 1; i += 1) {
    segments.push([primitive.points[i], primitive.points[i + 1]]);
  }
  if (primitive.closed) {
    const first = primitive.points[0];
    const last = primitive.points[primitive.points.length - 1];
    if (first[0] !== last[0] || first[1] !== last[1]) segments.push([last, first]);
  }
  return segments;
}

function projection(point, start, end) {
  const dx = end[0] - start[0];
  const dy = end[1] - start[1];
  const lengthSq = dx * dx + dy * dy;
  if (lengthSq === 0) return { point: start, distance: pointDistance(point, start) };
  const ratio = Math.max(0, Math.min(1,
    ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / lengthSq));
  const projected = [start[0] + ratio * dx, start[1] + ratio * dy];
  return { point: projected, distance: pointDistance(point, projected) };
}

function snapPoint(preview, world, tolerance) {
  if (!preview) return { point: world, kind: "free" };
  const exact = [];
  preview.primitives.forEach((primitive, index) => {
    for (const vertex of primitive.vertices || []) {
      exact.push({ distance: pointDistance(world, vertex), point: vertex, kind: "vertex", primitiveIndex: index });
    }
    if (primitive.center) {
      exact.push({ distance: pointDistance(world, primitive.center), point: primitive.center, kind: "center", primitiveIndex: index });
    }
    if ((primitive.kind === "point" || primitive.kind === "text") && primitive.points.length) {
      exact.push({ distance: pointDistance(world, primitive.points[0]), point: primitive.points[0], kind: "vertex", primitiveIndex: index });
    }
  });
  const exactHit = exact.filter((item) => item.distance <= tolerance)
    .sort((a, b) => a.distance - b.distance)[0];
  if (exactHit) return exactHit;

  const midpoints = [];
  const projections = [];
  preview.primitives.forEach((primitive, index) => {
    const useMidpoints = ["line", "polyline", "polygon", ""].includes(primitive.shape || "");
    primitiveSegments(primitive).forEach(([start, end], segmentIndex) => {
      if (useMidpoints) {
        const midpoint = [(start[0] + end[0]) / 2, (start[1] + end[1]) / 2];
        midpoints.push({ distance: pointDistance(world, midpoint), point: midpoint, kind: "midpoint", primitiveIndex: index, segmentIndex });
      }
      const projected = projection(world, start, end);
      projections.push({ distance: projected.distance, point: projected.point, kind: "segment", primitiveIndex: index, segmentIndex });
    });
  });
  const midpointHit = midpoints.filter((item) => item.distance <= tolerance)
    .sort((a, b) => a.distance - b.distance)[0];
  if (midpointHit) return midpointHit;
  const projectionHit = projections.filter((item) => item.distance <= tolerance)
    .sort((a, b) => a.distance - b.distance)[0];
  if (projectionHit) return projectionHit;
  return { point: world, kind: "free" };
}

function nearestPrimitive(preview, world, tolerance) {
  if (!preview) return null;
  let best = null;
  preview.primitives.forEach((primitive, index) => {
    const distances = primitiveSegments(primitive)
      .map(([start, end]) => projection(world, start, end).distance);
    if ((primitive.kind === "point" || primitive.kind === "text") && primitive.points.length) {
      distances.push(pointDistance(world, primitive.points[0]));
    }
    if (primitive.center) distances.push(pointDistance(world, primitive.center));
    if (!distances.length) return;
    const dist = Math.min(...distances);
    if (!best || dist < best.distance) best = { index, primitive, distance: dist };
  });
  return best && best.distance <= tolerance ? best : null;
}

function polylineLength(points, closed = false) {
  let total = 0;
  for (let i = 0; i < points.length - 1; i += 1) {
    total += pointDistance(points[i], points[i + 1]);
  }
  if (closed && points.length > 1) {
    const first = points[0];
    const last = points[points.length - 1];
    if (first[0] !== last[0] || first[1] !== last[1]) total += pointDistance(last, first);
  }
  return total;
}

function boundsMetrics(points) {
  if (!points.length) return { width: 0, height: 0 };
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => p[1]);
  return {
    width: Math.max(...xs) - Math.min(...xs),
    height: Math.max(...ys) - Math.min(...ys),
  };
}

function primitiveMetrics(primitive) {
  const shape = primitive.shape || primitive.kind;
  const metrics = { shape, layer: primitive.layer, ...boundsMetrics(primitive.points) };
  if (shape === "circle" && primitive.radius > 0) {
    const radius = primitive.radius;
    Object.assign(metrics, {
      center: primitive.center,
      radius,
      diameter: radius * 2,
      circumference: 2 * Math.PI * radius,
      area: Math.PI * radius * radius,
    });
  } else if (shape === "arc" && primitive.radius > 0) {
    const radius = primitive.radius;
    const sweep = primitive.sweep_deg || 0;
    Object.assign(metrics, {
      center: primitive.center,
      radius,
      arcLength: radius * sweep * Math.PI / 180,
      chord: 2 * radius * Math.sin(sweep * Math.PI / 360),
      sweepDeg: sweep,
    });
  } else if (shape === "ellipse" && primitive.radii) {
    const [major, minor] = primitive.radii;
    const ratio = (primitive.sweep_deg || 360) / 360;
    const circumference = Math.PI * (
      3 * (major + minor)
      - Math.sqrt((3 * major + minor) * (major + 3 * minor))
    );
    Object.assign(metrics, {
      center: primitive.center,
      majorDiameter: major * 2,
      minorDiameter: minor * 2,
      circumference: circumference * ratio,
      area: Math.PI * major * minor * ratio,
    });
  } else if (primitive.closed && primitive.points.length >= 3) {
    const ring = [...primitive.points];
    const first = ring[0];
    const last = ring[ring.length - 1];
    if (first[0] !== last[0] || first[1] !== last[1]) ring.push(first);
    let twiceArea = 0;
    let centroidX = 0;
    let centroidY = 0;
    for (let i = 0; i < ring.length - 1; i += 1) {
      const [x1, y1] = ring[i];
      const [x2, y2] = ring[i + 1];
      const cross = x1 * y2 - x2 * y1;
      twiceArea += cross;
      centroidX += (x1 + x2) * cross;
      centroidY += (y1 + y2) * cross;
    }
    const centroid = Math.abs(twiceArea) > 1e-12
      ? [centroidX / (3 * twiceArea), centroidY / (3 * twiceArea)]
      : [
          primitive.points.reduce((sum, p) => sum + p[0], 0) / primitive.points.length,
          primitive.points.reduce((sum, p) => sum + p[1], 0) / primitive.points.length,
        ];
    Object.assign(metrics, {
      perimeter: polylineLength(primitive.points, true),
      area: Math.abs(twiceArea) / 2,
      centroid,
    });
  } else if (primitive.kind === "polyline") {
    const first = primitive.points[0];
    const last = primitive.points[primitive.points.length - 1];
    Object.assign(metrics, {
      length: polylineLength(primitive.points),
      endpointDistance: primitive.points.length >= 2 ? pointDistance(first, last) : 0,
      angleDeg: primitive.points.length >= 2
        ? Math.atan2(last[1] - first[1], last[0] - first[0]) * 180 / Math.PI
        : 0,
    });
  } else if (primitive.points.length) {
    metrics.point = primitive.points[0];
  }
  return metrics;
}

function formatShapeResult(metrics) {
  const parts = [SHAPE_LABELS[metrics.shape] || metrics.shape, `レイヤ ${metrics.layer}`];
  if (metrics.shape === "circle" && metrics.radius) {
    parts.push(`中心 ${pointText(metrics.center)}`, `半径 ${fmt(metrics.radius)}`,
      `直径 ${fmt(metrics.diameter)}`, `円周 ${fmt(metrics.circumference)}`,
      `面積 ${fmt(metrics.area)}`);
  } else if (metrics.shape === "arc" && metrics.radius) {
    parts.push(`中心 ${pointText(metrics.center)}`, `半径 ${fmt(metrics.radius)}`,
      `弧長 ${fmt(metrics.arcLength)}`, `弦長 ${fmt(metrics.chord)}`,
      `中心角 ${fmt(metrics.sweepDeg)}°`);
  } else if (metrics.shape === "ellipse" && metrics.majorDiameter) {
    parts.push(`中心 ${pointText(metrics.center)}`, `長径 ${fmt(metrics.majorDiameter)}`,
      `短径 ${fmt(metrics.minorDiameter)}`, `周長(近似) ${fmt(metrics.circumference)}`,
      `面積 ${fmt(metrics.area)}`);
  } else if (metrics.area !== undefined && metrics.perimeter !== undefined) {
    parts.push(`周長 ${fmt(metrics.perimeter)}`, `面積 ${fmt(metrics.area)}`,
      `重心 ${pointText(metrics.centroid)}`,
      `範囲 ${fmt(metrics.width)} × ${fmt(metrics.height)}`);
  } else if (metrics.length !== undefined) {
    parts.push(`長さ ${fmt(metrics.length)}`, `端点間 ${fmt(metrics.endpointDistance)}`,
      `角度 ${fmt(metrics.angleDeg)}°`,
      `範囲 ${fmt(metrics.width)} × ${fmt(metrics.height)}`);
  } else if (metrics.point) {
    parts.push(`座標 ${pointText(metrics.point)}`);
  }
  return parts.join("｜");
}

class PreviewPane {
  constructor(canvasId, statusId, measureId, emptyMessage) {
    this.canvas = document.getElementById(canvasId);
    this.ctx = this.canvas.getContext("2d");
    this.status = document.getElementById(statusId);
    this.measureResult = document.getElementById(measureId);
    this.emptyMessage = emptyMessage;
    this.message = emptyMessage;
    this.messageColor = "#868e96";
    this.preview = null;
    this.transform = null;
    this.autoFit = true;
    this.layerColors = new Map();
    this.dragStart = null;
    this.downPosition = null;
    this.mode = "move";
    this.measurePoints = [];
    this.hoverSnap = null;
    this.selectedPrimitiveIndex = null;
    this.diffIndices = new Set();

    this.canvas.addEventListener("pointerdown", (event) => {
      this.dragStart = { x: event.offsetX, y: event.offsetY };
      this.downPosition = { x: event.offsetX, y: event.offsetY };
      this.canvas.setPointerCapture(event.pointerId);
      this.canvas.style.cursor = "grabbing";
    });
    this.canvas.addEventListener("pointermove", (event) => {
      if (!this.dragStart) {
        this.updateHover(event);
        return;
      }
      if (!this.transform) return;
      const moved = Math.hypot(
        event.offsetX - this.downPosition.x,
        event.offsetY - this.downPosition.y,
      );
      if (this.mode !== "move" && moved <= 5) return;
      this.transform.offsetX += event.offsetX - this.dragStart.x;
      this.transform.offsetY += event.offsetY - this.dragStart.y;
      this.dragStart = { x: event.offsetX, y: event.offsetY };
      this.autoFit = false;
      this.draw();
    });
    const endDrag = (event) => {
      const wasClick = this.downPosition
        && Math.hypot(
          event.offsetX - this.downPosition.x,
          event.offsetY - this.downPosition.y,
        ) <= 5;
      this.dragStart = null;
      this.downPosition = null;
      this.canvas.style.cursor = "crosshair";
      if (wasClick && this.mode !== "move") this.handleMeasureClick(event);
    };
    this.canvas.addEventListener("pointerup", endDrag);
    this.canvas.addEventListener("pointercancel", () => {
      this.dragStart = null;
      this.downPosition = null;
      this.canvas.style.cursor = "crosshair";
    });
    this.canvas.addEventListener("pointerleave", () => {
      this.hoverSnap = null;
      this.draw();
    });
    this.canvas.addEventListener("contextmenu", (event) => {
      event.preventDefault();
      this.clearMeasurement();
    });
    this.canvas.addEventListener("wheel", (event) => {
      event.preventDefault();
      if (!this.transform) return;
      const factor = Math.exp(-event.deltaY * 0.0015);
      this.zoom(event.offsetX, event.offsetY, factor);
    }, { passive: false });
    this.canvas.addEventListener("dblclick", () => this.fit());

    new ResizeObserver(() => {
      if (this.autoFit) this.fit();
      else this.draw();
    }).observe(this.canvas);
  }

  clear() {
    this.preview = null;
    this.transform = null;
    this.autoFit = true;
    this.layerColors.clear();
    this.message = this.emptyMessage;
    this.messageColor = "#868e96";
    this.status.textContent = "";
    this.status.classList.remove("error");
    this.measurePoints = [];
    this.selectedPrimitiveIndex = null;
    this.diffIndices = new Set();
    this.hoverSnap = null;
    this.measureResult.textContent = "";
    this.draw();
  }

  setDiff(indices) {
    this.diffIndices = new Set(indices || []);
    this.draw();
  }

  setPreview(preview, filename) {
    this.preview = preview;
    this.transform = null;
    this.autoFit = true;
    const layers = [...new Set(preview.primitives.map((p) => p.layer))].sort();
    this.layerColors = new Map([["0", "#212529"]]);
    layers.filter((layer) => layer !== "0").forEach((layer, index) => {
      this.layerColors.set(layer, LAYER_PALETTE[index % LAYER_PALETTE.length]);
    });
    this.message = "描画できる実体が無い。";
    this.messageColor = "#868e96";

    const parts = [
      filename,
      `表示 ${preview.drawn_count}/${preview.entity_count} 実体`,
    ];
    if (preview.bounds) {
      const [minX, minY, maxX, maxY] = preview.bounds;
      parts.push(`範囲 ${(maxX - minX).toFixed(3)} × ${(maxY - minY).toFixed(3)}`);
    }
    if (preview.unsupported_count) parts.push(`未対応 ${preview.unsupported_count} 件`);
    if (preview.hidden_count) parts.push(`非表示 ${preview.hidden_count} 件`);
    if (preview.truncated_count) parts.push(`描画上限超過 ${preview.truncated_count} 件`);
    this.status.textContent = parts.join("｜");
    this.status.classList.remove("error");
    this.measurePoints = [];
    this.selectedPrimitiveIndex = null;
    this.hoverSnap = null;
    this.updateMeasureInstruction();
    this.fit();
  }

  setError(filename, error) {
    this.preview = null;
    this.transform = null;
    this.autoFit = true;
    this.layerColors.clear();
    this.message = `プレビューできない。\n${errorMessage(error)}`;
    this.messageColor = "#b00020";
    this.status.textContent = `${filename}｜読込エラー`;
    this.status.classList.add("error");
    this.measurePoints = [];
    this.selectedPrimitiveIndex = null;
    this.hoverSnap = null;
    this.measureResult.textContent = "";
    this.draw();
  }

  setMode(mode) {
    this.mode = mode;
    this.clearMeasurement();
  }

  clearMeasurement() {
    this.measurePoints = [];
    this.selectedPrimitiveIndex = null;
    this.hoverSnap = null;
    this.updateMeasureInstruction();
    this.draw();
  }

  updateMeasureInstruction() {
    if (!this.preview) {
      this.measureResult.textContent = "";
    } else if (this.mode === "distance") {
      this.measureResult.textContent = this.measurePoints.length === 1
        ? `距離：2点目をクリック（P1 ${pointText(this.measurePoints[0].point)}、${SNAP_LABELS[this.measurePoints[0].kind]}）`
        : "距離：1点目をクリック";
    } else if (this.mode === "angle") {
      const labels = ["始点をクリック", "頂点をクリック", "終点をクリック"];
      this.measureResult.textContent = `角度：${labels[this.measurePoints.length] || labels[0]}`;
    } else if (this.mode === "shape") {
      this.measureResult.textContent = "形状：計測する実体をクリック";
    } else {
      this.measureResult.textContent = "";
    }
  }

  snapAt(event) {
    if (!this.preview || !this.transform) return null;
    const world = this.inverse(event.offsetX, event.offsetY);
    return snapPoint(this.preview, world, 12 / this.transform.scale);
  }

  updateHover(event) {
    if (this.mode === "move" || !this.preview) {
      if (this.hoverSnap) {
        this.hoverSnap = null;
        this.draw();
      }
      return;
    }
    this.hoverSnap = this.snapAt(event);
    this.draw();
  }

  handleMeasureClick(event) {
    if (!this.preview || !this.transform) return;
    const world = this.inverse(event.offsetX, event.offsetY);
    const tolerance = 12 / this.transform.scale;
    if (this.mode === "shape") {
      const hit = nearestPrimitive(this.preview, world, tolerance);
      if (!hit) {
        this.selectedPrimitiveIndex = null;
        this.measureResult.textContent = "形状：近くに実体が無い。拡大してクリックすること。";
        this.draw();
        return;
      }
      this.selectedPrimitiveIndex = hit.index;
      this.measurePoints = [];
      this.measureResult.textContent = formatShapeResult(primitiveMetrics(hit.primitive));
      this.draw();
      return;
    }

    const snap = snapPoint(this.preview, world, tolerance);
    const required = this.mode === "distance" ? 2 : 3;
    if (this.measurePoints.length >= required) this.measurePoints = [];
    this.measurePoints.push(snap);
    this.selectedPrimitiveIndex = null;
    if (this.measurePoints.length < required) {
      this.updateMeasureInstruction();
      this.draw();
      return;
    }
    if (this.mode === "distance") {
      const [p1, p2] = this.measurePoints.map((item) => item.point);
      const dx = p2[0] - p1[0];
      const dy = p2[1] - p1[1];
      const angle = Math.atan2(dy, dx) * 180 / Math.PI;
      this.measureResult.textContent =
        `距離 ${fmt(Math.hypot(dx, dy))}｜ΔX ${fmt(dx)}｜ΔY ${fmt(dy)}｜`
        + `角度 ${fmt(angle)}°｜P1 ${pointText(p1)} → P2 ${pointText(p2)}`;
    } else if (this.mode === "angle") {
      const [p1, vertex, p3] = this.measurePoints.map((item) => item.point);
      const v1 = [p1[0] - vertex[0], p1[1] - vertex[1]];
      const v2 = [p3[0] - vertex[0], p3[1] - vertex[1]];
      const length1 = Math.hypot(...v1);
      const length2 = Math.hypot(...v2);
      const cosine = length1 && length2
        ? Math.max(-1, Math.min(1, (v1[0] * v2[0] + v1[1] * v2[1]) / (length1 * length2)))
        : 1;
      const angle = Math.acos(cosine) * 180 / Math.PI;
      this.measureResult.textContent =
        `角度 ${fmt(angle)}°｜腕1 ${fmt(length1)}｜腕2 ${fmt(length2)}｜`
        + `頂点 ${pointText(vertex)}`;
    }
    this.draw();
  }

  fit() {
    this.autoFit = true;
    const { width, height } = this.canvasSize();
    if (this.preview?.bounds && width > 1 && height > 1) {
      this.transform = fitTransform(this.preview.bounds, width, height);
    }
    this.draw();
  }

  zoom(x, y, factor) {
    const world = this.inverse(x, y);
    const scale = Math.max(1e-9, Math.min(1e9, this.transform.scale * factor));
    this.transform = {
      scale,
      offsetX: x - world[0] * scale,
      offsetY: y + world[1] * scale,
    };
    this.autoFit = false;
    this.draw();
  }

  apply(point) {
    return [
      point[0] * this.transform.scale + this.transform.offsetX,
      -point[1] * this.transform.scale + this.transform.offsetY,
    ];
  }

  inverse(x, y) {
    return [
      (x - this.transform.offsetX) / this.transform.scale,
      -(y - this.transform.offsetY) / this.transform.scale,
    ];
  }

  canvasSize() {
    const rect = this.canvas.getBoundingClientRect();
    const ratio = window.devicePixelRatio || 1;
    const width = Math.max(1, Math.round(rect.width));
    const height = Math.max(1, Math.round(rect.height));
    const pixelWidth = Math.round(width * ratio);
    const pixelHeight = Math.round(height * ratio);
    if (this.canvas.width !== pixelWidth || this.canvas.height !== pixelHeight) {
      this.canvas.width = pixelWidth;
      this.canvas.height = pixelHeight;
    }
    this.ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    return { width, height };
  }

  draw() {
    const { width, height } = this.canvasSize();
    const ctx = this.ctx;
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = canvasBackground();
    ctx.fillRect(0, 0, width, height);

    if (!this.preview?.primitives?.length || !this.preview.bounds) {
      ctx.fillStyle = themeColor(this.messageColor);
      ctx.font = "14px sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      this.message.split("\n").forEach((line, index, lines) => {
        ctx.fillText(line, width / 2, height / 2 + (index - (lines.length - 1) / 2) * 20, width - 32);
      });
      return;
    }
    if (!this.transform) {
      this.transform = fitTransform(this.preview.bounds, width, height);
    }

    this.drawGrid(width, height);
    const ordered = [
      ...this.preview.primitives.filter((p) => !this.diffIndices.has(p.entity_index)),
      ...this.preview.primitives.filter((p) => this.diffIndices.has(p.entity_index)),
    ];
    for (const primitive of ordered) {
      const isDiff = this.diffIndices.has(primitive.entity_index);
      const color = isDiff
        ? "#e03131"
        : themeColor(primitive.color || this.layerColors.get(primitive.layer) || "#212529");
      if (primitive.kind === "polyline") {
        const points = [...primitive.points];
        if (primitive.closed && points.length > 1) points.push(points[0]);
        if (points.length === 1) {
          const [x, y] = this.apply(points[0]);
          this.drawPoint(x, y, color);
        } else if (points.length > 1) {
          ctx.beginPath();
          points.forEach((point, index) => {
            const [x, y] = this.apply(point);
            if (index === 0) ctx.moveTo(x, y);
            else ctx.lineTo(x, y);
          });
          ctx.strokeStyle = color;
          ctx.lineWidth = isDiff ? 3 : 1.4;
          ctx.setLineDash(primitive.dashed ? [4, 3] : []);
          ctx.stroke();
          ctx.setLineDash([]);
        }
      } else if (primitive.kind === "point" && primitive.points.length) {
        const [x, y] = this.apply(primitive.points[0]);
        this.drawPoint(x, y, color);
      } else if (primitive.kind === "text" && primitive.points.length) {
        const [x, y] = this.apply(primitive.points[0]);
        const size = primitive.height > 0
          ? Math.max(6, Math.min(64, Math.round(primitive.height * this.transform.scale)))
          : 10;
        ctx.save();
        ctx.translate(x, y);
        ctx.rotate(-primitive.rotation * Math.PI / 180);
        ctx.fillStyle = color;
        ctx.font = `${size}px sans-serif`;
        ctx.textAlign = "left";
        ctx.textBaseline = "bottom";
        const lines = primitive.text.split("\n");
        lines.forEach((line, index) => {
          ctx.fillText(line, 0, (index - lines.length + 1) * size * 1.2);
        });
        ctx.restore();
      }
    }
    this.drawMeasurementOverlay();
  }

  drawMeasurementOverlay() {
    const ctx = this.ctx;
    const color = "#d6336c";
    if (this.selectedPrimitiveIndex !== null && this.preview) {
      const primitive = this.preview.primitives[this.selectedPrimitiveIndex];
      if (primitive?.kind === "polyline") {
        const points = [...primitive.points];
        if (primitive.closed && points.length > 1) points.push(points[0]);
        ctx.beginPath();
        points.forEach((point, index) => {
          const [x, y] = this.apply(point);
          if (index === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        });
        ctx.strokeStyle = color;
        ctx.lineWidth = 3;
        ctx.stroke();
      } else if (primitive?.points?.length) {
        const [x, y] = this.apply(primitive.points[0]);
        this.drawMeasureMarker(x, y, color, 7);
      }
      if (primitive?.center) {
        const [x, y] = this.apply(primitive.center);
        this.drawMeasureMarker(x, y, color, 6);
      }
    }

    const points = this.measurePoints.map((item) => item.point);
    if (points.length >= 2) {
      ctx.beginPath();
      if (this.mode === "angle" && points.length >= 3) {
        const [p1, vertex, p3] = points.map((point) => this.apply(point));
        ctx.moveTo(p1[0], p1[1]);
        ctx.lineTo(vertex[0], vertex[1]);
        ctx.lineTo(p3[0], p3[1]);
      } else {
        points.forEach((point, index) => {
          const [x, y] = this.apply(point);
          if (index === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        });
      }
      ctx.strokeStyle = color;
      ctx.lineWidth = 2.2;
      ctx.setLineDash([6, 4]);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    points.forEach((point, index) => {
      const [x, y] = this.apply(point);
      this.drawMeasureMarker(x, y, color, 6);
      this.drawMeasureLabel(`P${index + 1}`, x + 9, y - 9, color);
    });
    if (this.mode === "distance" && points.length === 2) {
      const midpoint = [(points[0][0] + points[1][0]) / 2,
        (points[0][1] + points[1][1]) / 2];
      const [x, y] = this.apply(midpoint);
      this.drawMeasureLabel(fmt(pointDistance(points[0], points[1])), x, y - 12, color, true);
    }
    if (this.mode === "angle" && points.length === 3) {
      const [p1, vertex, p3] = points;
      const v1 = [p1[0] - vertex[0], p1[1] - vertex[1]];
      const v2 = [p3[0] - vertex[0], p3[1] - vertex[1]];
      const length1 = Math.hypot(...v1);
      const length2 = Math.hypot(...v2);
      if (length1 && length2) {
        const cosine = Math.max(-1, Math.min(1,
          (v1[0] * v2[0] + v1[1] * v2[1]) / (length1 * length2)));
        const angle = Math.acos(cosine) * 180 / Math.PI;
        const [vx, vy] = this.apply(vertex);
        const [x1, y1] = this.apply(p1);
        const [x3, y3] = this.apply(p3);
        ctx.beginPath();
        ctx.arc(vx, vy, 30, Math.atan2(y1 - vy, x1 - vx),
          Math.atan2(y3 - vy, x3 - vx));
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.8;
        ctx.stroke();
        this.drawMeasureLabel(`${fmt(angle)}°`, vx, vy - 42, color, true);
      }
    }
    if (this.hoverSnap && this.mode !== "move") {
      const [x, y] = this.apply(this.hoverSnap.point);
      this.drawMeasureMarker(x, y, "#7048e8", 7);
      this.drawMeasureLabel(
        `${SNAP_LABELS[this.hoverSnap.kind]} ${pointText(this.hoverSnap.point)}`,
        x + 10, y + 16, "#7048e8",
      );
    }
  }

  drawMeasureMarker(x, y, color, radius) {
    const ctx = this.ctx;
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, Math.PI * 2);
    ctx.fillStyle = canvasBackground();
    ctx.fill();
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(x - radius, y);
    ctx.lineTo(x + radius, y);
    ctx.moveTo(x, y - radius);
    ctx.lineTo(x, y + radius);
    ctx.stroke();
  }

  drawMeasureLabel(text, x, y, color, centered = false) {
    const ctx = this.ctx;
    ctx.font = "bold 13px sans-serif";
    const width = ctx.measureText(text).width + 10;
    const canvasWidth = this.canvas.clientWidth || width;
    const canvasHeight = this.canvas.clientHeight || 22;
    const left = Math.max(
      2,
      Math.min(centered ? x - width / 2 : x, canvasWidth - width - 2),
    );
    const centerY = Math.max(13, Math.min(y, canvasHeight - 13));
    ctx.fillStyle = isDarkTheme() ? "rgb(0 0 0 / 0.92)" : "rgb(16 57 102 / 0.92)";
    ctx.fillRect(left, centerY - 11, width, 20);
    ctx.strokeStyle = color;
    ctx.lineWidth = 1;
    ctx.strokeRect(left, centerY - 11, width, 20);
    ctx.fillStyle = color;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(text, left + 5, centerY);
  }

  drawPoint(x, y, color) {
    const ctx = this.ctx;
    const radius = 3.5;
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, Math.PI * 2);
    ctx.moveTo(x - radius, y);
    ctx.lineTo(x + radius, y);
    ctx.moveTo(x, y - radius);
    ctx.lineTo(x, y + radius);
    ctx.stroke();
  }

  drawGrid(width, height) {
    const ctx = this.ctx;
    const [minX, minY] = this.inverse(0, height);
    const [maxX, maxY] = this.inverse(width, 0);
    const rawSpacing = 80 / this.transform.scale;
    const exponent = Math.floor(Math.log10(rawSpacing));
    let spacing = 10 ** exponent;
    for (const candidate of [1, 2, 5, 10]) {
      if (candidate * 10 ** exponent >= rawSpacing) {
        spacing = candidate * 10 ** exponent;
        break;
      }
    }
    const values = (start, end) => {
      const result = [];
      let value = Math.ceil(start / spacing) * spacing;
      while (value <= end && result.length < 200) {
        result.push(value);
        value += spacing;
      }
      return result;
    };
    for (const worldX of values(minX, maxX)) {
      const [x] = this.apply([worldX, 0]);
      const axis = Math.abs(worldX) < spacing * 1e-9;
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, height);
      ctx.strokeStyle = axis
        ? (isDarkTheme() ? "#666666" : "#4a7ab5")
        : (isDarkTheme() ? "#222222" : "#1d4e89");
      ctx.lineWidth = 1;
      ctx.setLineDash(axis ? [4, 4] : []);
      ctx.stroke();
    }
    for (const worldY of values(minY, maxY)) {
      const [, y] = this.apply([0, worldY]);
      const axis = Math.abs(worldY) < spacing * 1e-9;
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(width, y);
      ctx.strokeStyle = axis
        ? (isDarkTheme() ? "#666666" : "#4a7ab5")
        : (isDarkTheme() ? "#222222" : "#1d4e89");
      ctx.lineWidth = 1;
      ctx.setLineDash(axis ? [4, 4] : []);
      ctx.stroke();
    }
    ctx.setLineDash([]);
  }
}

const panes = {
  a: new PreviewPane("canvasA", "statusA", "measureA", "DXF A を選択するとプレビューを表示する。"),
  b: new PreviewPane("canvasB", "statusB", "measureB", "DXF B を選択するとプレビューを表示する。"),
  p: new PreviewPane("canvasP", "statusP", "measureP", "DXF ファイルを選択するとプレビューを表示する。"),
};

function errorMessage(error) {
  const text = String(error?.message || error || "不明なエラー");
  const lines = text.trim().split("\n").filter(Boolean);
  return lines[lines.length - 1] || text;
}

function setVerdict(text, className = "") {
  elements.verdict.textContent = text;
  elements.verdict.className = `verdict ${className}`.trim();
  elements.resultSection.hidden = !text;
}

function updateJudgeButton() {
  elements.judgeBtn.disabled = !(runtimeReady && files.a.bytes && files.b.bytes);
  elements.sampleBtn.disabled = !runtimeReady;
  elements.sampleDiffBtn.disabled = !runtimeReady;
  document.getElementById("samplePreviewBtn").disabled = !runtimeReady;
  document.getElementById("clearPreview").disabled = !files.p.bytes;
  const themeButtons = {
  light: document.getElementById("themeLight"),
  dark: document.getElementById("themeDark"),
};
function updateThemeButtons() {
  const theme = isDarkTheme() ? "dark" : "light";
  for (const [name, button] of Object.entries(themeButtons)) {
    const active = name === theme;
    button.classList.toggle("active", active);
    button.setAttribute("aria-checked", String(active));
  }
}
function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  try {
    localStorage.setItem("dxf-checker-theme", theme);
  } catch (e) { /* storage unavailable: switching still applies */ }
  updateThemeButtons();
  panes.a.draw();
  panes.b.draw();
  panes.p.draw();
}
themeButtons.light.addEventListener("click", () => setTheme("light"));
themeButtons.dark.addEventListener("click", () => setTheme("dark"));
updateThemeButtons();
document.getElementById("clearA").disabled = !files.a.bytes;
  document.getElementById("clearB").disabled = !files.b.bytes;
  document.getElementById("clearFiles").disabled = !(files.a.bytes || files.b.bytes);
}

function resetResult() {
  setVerdict("");
  elements.report.textContent = "";
  elements.diffLegend.hidden = true;
  panes.a.setDiff([]);
  panes.b.setDiff([]);
}

function clearFile(side) {
  files[side] = { name: "", bytes: null };
  document.getElementById(side === "a" ? "fileA" : "fileB").value = "";
  document.getElementById(side === "a" ? "nameA" : "nameB").textContent =
    "ファイルを選択、またはここへドロップ";
  panes[side].clear();
  resetResult();
  updateJudgeButton();
}

async function initRuntime() {
  try {
    pyodide = await loadPyodide({ indexURL: PYODIDE_INDEX_URL });
    pyodide.FS.mkdir("/dxf_checker");
    for (const moduleName of PYTHON_MODULES) {
      const response = await fetch(`./dxf_checker/${moduleName}`, { cache: "no-cache" });
      if (!response.ok) throw new Error(`${moduleName} を読み込めない（HTTP ${response.status}）`);
      pyodide.FS.writeFile(`/dxf_checker/${moduleName}`, await response.text());
    }
    pyodide.runPython(`
import sys
sys.path.insert(0, "/")
from dxf_checker import __version__
from dxf_checker.web_api import preview_json, analyze_json
`);
    previewJson = pyodide.globals.get("preview_json");
    analyzeJson = pyodide.globals.get("analyze_json");
    const version = pyodide.globals.get("__version__");
    runtimeReady = true;
    elements.runtimeStatus.textContent = `準備完了（v${version}）`;
    elements.runtimeStatus.classList.add("ready");
    updateJudgeButton();
    for (const side of ["a", "b"]) {
      if (files[side].bytes) updatePreview(side);
    }
    if (files.p.bytes) updatePreviewer();
    if (files.a.bytes && files.b.bytes) judge();
  } catch (error) {
    elements.runtimeStatus.textContent = "ランタイム読込エラー";
    elements.runtimeStatus.classList.add("error");
    setVerdict("エラー", "error");
    elements.report.textContent = errorMessage(error);
  }
}

function updatePreview(side) {
  const file = files[side];
  if (!file.bytes) {
    panes[side].clear();
    return;
  }
  if (!runtimeReady) {
    panes[side].status.textContent = `${file.name}｜ランタイム読み込み待ち`;
    return;
  }
  try {
    const payload = JSON.parse(previewJson(file.bytes));
    panes[side].setPreview(payload.preview, file.name);
  } catch (error) {
    panes[side].setError(file.name, error);
  }
}

async function setFile(side, file) {
  if (!file) return;
  const bytes = new Uint8Array(await file.arrayBuffer());
  files[side] = { name: file.name, bytes };
  document.getElementById(side === "a" ? "nameA" : "nameB").textContent = file.name;
  updatePreview(side);
  updateJudgeButton();
  if (files.a.bytes && files.b.bytes) judge();
}

function judge() {
  if (!runtimeReady || !files.a.bytes || !files.b.bytes) return;
  const tol = Number(elements.tol.value);
  if (!Number.isFinite(tol) || tol <= 0) {
    setVerdict("許容差は正の数値で入力すること。", "error");
    return;
  }
  try {
    const payload = JSON.parse(analyzeJson(
      files.a.bytes,
      files.b.bytes,
      files.a.name,
      files.b.name,
      tol,
      elements.ignoreLayer.checked,
      elements.ignoreText.checked,
      elements.ignoreAttrs.checked,
    ));
    panes.a.setPreview(payload.preview_a, files.a.name);
    panes.b.setPreview(payload.preview_b, files.b.name);
    panes.a.setDiff(payload.diff_a);
    panes.b.setDiff(payload.diff_b);
    elements.diffLegend.hidden = payload.equal;
    if (!payload.equal) {
      elements.diffLegend.textContent =
        `赤色・太線が等しくない実体である（A ${payload.diff_count_a} 件／B ${payload.diff_count_b} 件）。`;
    }
    setVerdict(payload.verdict, payload.equal ? "equal" : "not-equal");
    elements.report.textContent = payload.report;
  } catch (error) {
    setVerdict("エラー", "error");
    elements.report.textContent = errorMessage(error);
  }
}

function sampleDxf(reverse, diff = false) {
  const entities = [
    "  0\nLWPOLYLINE\n  5\n2B\n100\nAcDbEntity\n  8\nOUTLINE\n100\nAcDbPolyline\n 90\n4\n 70\n1\n 10\n0.0\n 20\n0.0\n 42\n0.2\n 10\n120.0\n 20\n0.0\n 10\n120.0\n 20\n35.0\n 10\n0.0\n 20\n35.0\n",
    "  0\nCIRCLE\n  5\n3C\n  8\n0\n 10\n30.0\n 20\n17.5\n 30\n0.0\n 40\n8.0\n",
    "  0\nLINE\n  5\n1A\n  8\nGUIDE\n 10\n0.0\n 20\n0.0\n 30\n0.0\n 11\n120.0\n 21\n35.0\n 31\n0.0\n",
    "  0\nTEXT\n  5\n4D\n  8\nTEXT\n 10\n45.0\n 20\n40.0\n 30\n0.0\n 40\n2.5\n  1\nDXF Checker\n",
  ];
  if (diff) {
    entities[1] = entities[1].replace("30.0", "38.0").replace(" 40\n8.0", " 40\n11.0");
    entities.push("  0\nLINE\n  5\n5E\n  8\nGUIDE\n 10\n0.0\n 20\n35.0\n 30\n0.0\n 11\n120.0\n 21\n0.0\n 31\n0.0\n");
  }
  if (reverse) entities.reverse();
  const text = [
    "  0\nSECTION\n  2\nHEADER\n",
    "  9\n$ACADVER\n  1\nAC1032\n  9\n$INSUNITS\n 70\n     4\n",
    "  0\nENDSEC\n",
    "  0\nSECTION\n  2\nENTITIES\n",
    ...entities,
    "  0\nENDSEC\n  0\nEOF\n",
  ].join("");
  return new TextEncoder().encode(text);
}

for (const side of ["a", "b"]) {
  const input = document.getElementById(side === "a" ? "fileA" : "fileB");
  const drop = document.getElementById(side === "a" ? "dropA" : "dropB");
  input.addEventListener("change", () => setFile(side, input.files[0]));
  for (const eventName of ["dragenter", "dragover"]) {
    drop.addEventListener(eventName, (event) => {
      event.preventDefault();
      drop.classList.add("dragging");
    });
  }
  for (const eventName of ["dragleave", "drop"]) {
    drop.addEventListener(eventName, (event) => {
      event.preventDefault();
      drop.classList.remove("dragging");
    });
  }
  drop.addEventListener("drop", (event) => {
    setFile(side, event.dataTransfer.files[0]);
  });
}

const measureToggle = document.getElementById("measureToggle");
measureToggle.addEventListener("click", () => {
  const body = document.getElementById("measureBody");
  const expanded = body.hidden;
  body.hidden = !expanded;
  measureToggle.setAttribute("aria-expanded", String(expanded));
  document.getElementById("measureChevron").textContent = expanded ? "▾" : "▸";
});
const MODE_LABELS = { move: "移動", distance: "距離", angle: "角度", shape: "形状" };
function setMeasureMode(mode) {
  document.getElementById("measureModeLabel").textContent = MODE_LABELS[mode];
  for (const item of document.querySelectorAll(".mode-button")) {
    item.classList.toggle("active", item.dataset.mode === mode);
  }
  document.getElementById("measureHint").textContent = MEASURE_HINTS[mode];
  panes.a.setMode(mode);
  panes.b.setMode(mode);
  panes.p.setMode(mode);
}
for (const button of document.querySelectorAll(".mode-button")) {
  button.addEventListener("click", () => setMeasureMode(button.dataset.mode));
}
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") setMeasureMode("move");
});
document.getElementById("clearMeasure").addEventListener("click", () => {
  panes.a.clearMeasurement();
  panes.b.clearMeasurement();
  panes.p.clearMeasurement();
});
document.getElementById("clearA").addEventListener("click", () => clearFile("a"));
document.getElementById("clearB").addEventListener("click", () => clearFile("b"));
document.getElementById("clearFiles").addEventListener("click", () => {
  clearFile("a");
  clearFile("b");
});
document.getElementById("fitA").addEventListener("click", () => panes.a.fit());
document.getElementById("fitB").addEventListener("click", () => panes.b.fit());
elements.judgeBtn.addEventListener("click", judge);
elements.sampleBtn.addEventListener("click", () => {
  files.a = { name: "sample-a.dxf", bytes: sampleDxf(false) };
  files.b = { name: "sample-b.dxf", bytes: sampleDxf(true) };
  document.getElementById("nameA").textContent = files.a.name;
  document.getElementById("nameB").textContent = files.b.name;
  updatePreview("a");
  updatePreview("b");
  updateJudgeButton();
  judge();
});
for (const element of [elements.tol, elements.ignoreLayer, elements.ignoreText, elements.ignoreAttrs]) {
  element.addEventListener("change", () => {
    if (files.a.bytes && files.b.bytes) judge();
  });
}

function renderPreviewInfo(info, filename) {
  const typeLines = Object.entries(info.by_type).sort()
    .map(([kind, count]) => `  ${kind}: ${count}`).join("\n");
  const layerLines = Object.entries(info.by_layer).sort()
    .map(([layer, count]) => `  ${layer}: ${count}`).join("\n");
  document.getElementById("previewInfo").textContent = [
    `ファイル: ${filename}`,
    `形式: $ACADVER=${info.acadver} $INSUNITS=${info.insunits}`,
    `モデル空間実体数: ${info.entity_count} 件`,
    "種類別実体数:",
    typeLines || "  （なし）",
    "レイヤ別実体数:",
    layerLines || "  （なし）",
  ].join("\n");
}

function updatePreviewer() {
  const file = files.p;
  if (!file.bytes) {
    panes.p.clear();
    document.getElementById("previewInfo").textContent =
      "ファイルを選択すると情報を表示する。";
    return;
  }
  if (!runtimeReady) {
    panes.p.status.textContent = `${file.name}｜ランタイム読み込み待ち`;
    return;
  }
  try {
    const payload = JSON.parse(previewJson(file.bytes));
    panes.p.setPreview(payload.preview, file.name);
    renderPreviewInfo(payload.info, file.name);
  } catch (error) {
    panes.p.setError(file.name, error);
    document.getElementById("previewInfo").textContent =
      `読込エラー: ${errorMessage(error)}`;
  }
}

async function setPreviewFile(file) {
  if (!file) return;
  const bytes = new Uint8Array(await file.arrayBuffer());
  files.p = { name: file.name, bytes };
  document.getElementById("nameP").textContent = file.name;
  updatePreviewer();
  updateJudgeButton();
}

const previewInput = document.getElementById("fileP");
const previewDrop = document.getElementById("dropP");
previewInput.addEventListener("change", () => setPreviewFile(previewInput.files[0]));
for (const eventName of ["dragenter", "dragover"]) {
  previewDrop.addEventListener(eventName, (event) => {
    event.preventDefault();
    previewDrop.classList.add("dragging");
  });
}
for (const eventName of ["dragleave", "drop"]) {
  previewDrop.addEventListener(eventName, (event) => {
    event.preventDefault();
    previewDrop.classList.remove("dragging");
  });
}
previewDrop.addEventListener("drop", (event) => {
  setPreviewFile(event.dataTransfer.files[0]);
});
document.getElementById("fitP").addEventListener("click", () => panes.p.fit());
document.getElementById("samplePreviewBtn").addEventListener("click", () => {
  files.p = { name: "sample.dxf", bytes: sampleDxf(false) };
  document.getElementById("nameP").textContent = files.p.name;
  updatePreviewer();
  updateJudgeButton();
});
document.getElementById("clearPreview").addEventListener("click", () => {
  files.p = { name: "", bytes: null };
  previewInput.value = "";
  document.getElementById("nameP").textContent =
    "ファイルを選択、またはここへドロップ";
  updatePreviewer();
  updateJudgeButton();
});
elements.sampleDiffBtn.addEventListener("click", () => {
  files.a = { name: "sample-a.dxf", bytes: sampleDxf(false) };
  files.b = { name: "sample-b-diff.dxf", bytes: sampleDxf(false, true) };
  document.getElementById("nameA").textContent = files.a.name;
  document.getElementById("nameB").textContent = files.b.name;
  updatePreview("a");
  updatePreview("b");
  updateJudgeButton();
  judge();
});

function showTab(preview) {
  document.getElementById("compareSection").hidden = preview;
  document.getElementById("previewSection").hidden = !preview;
  const tabCompare = document.getElementById("tabCompare");
  const tabPreview = document.getElementById("tabPreview");
  tabCompare.classList.toggle("active", !preview);
  tabPreview.classList.toggle("active", preview);
  tabCompare.setAttribute("aria-selected", String(!preview));
  tabPreview.setAttribute("aria-selected", String(preview));
  if (preview) panes.p.fit();
  else { panes.a.fit(); panes.b.fit(); }
}
document.getElementById("tabCompare").addEventListener("click", () => showTab(false));
document.getElementById("tabPreview").addEventListener("click", () => showTab(true));

panes.a.clear();
panes.b.clear();
panes.p.clear();
updateJudgeButton();
initRuntime();
