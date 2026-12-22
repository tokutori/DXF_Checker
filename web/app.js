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

const elements = {
  runtimeStatus: document.getElementById("runtimeStatus"),
  tol: document.getElementById("tol"),
  ignoreLayer: document.getElementById("ignoreLayer"),
  ignoreText: document.getElementById("ignoreText"),
  ignoreAttrs: document.getElementById("ignoreAttrs"),
  judgeBtn: document.getElementById("judgeBtn"),
  sampleBtn: document.getElementById("sampleBtn"),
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

class PreviewPane {
  constructor(canvasId, statusId, emptyMessage) {
    this.canvas = document.getElementById(canvasId);
    this.ctx = this.canvas.getContext("2d");
    this.status = document.getElementById(statusId);
    this.emptyMessage = emptyMessage;
    this.message = emptyMessage;
    this.messageColor = "#868e96";
    this.preview = null;
    this.transform = null;
    this.autoFit = true;
    this.layerColors = new Map();
    this.dragStart = null;

    this.canvas.addEventListener("pointerdown", (event) => {
      this.dragStart = { x: event.offsetX, y: event.offsetY };
      this.canvas.setPointerCapture(event.pointerId);
      this.canvas.style.cursor = "grabbing";
    });
    this.canvas.addEventListener("pointermove", (event) => {
      if (!this.dragStart || !this.transform) return;
      this.transform.offsetX += event.offsetX - this.dragStart.x;
      this.transform.offsetY += event.offsetY - this.dragStart.y;
      this.dragStart = { x: event.offsetX, y: event.offsetY };
      this.autoFit = false;
      this.draw();
    });
    const endDrag = () => {
      this.dragStart = null;
      this.canvas.style.cursor = "crosshair";
    };
    this.canvas.addEventListener("pointerup", endDrag);
    this.canvas.addEventListener("pointercancel", endDrag);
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
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, width, height);

    if (!this.preview?.primitives?.length || !this.preview.bounds) {
      ctx.fillStyle = this.messageColor;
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
    for (const primitive of this.preview.primitives) {
      const color = primitive.color || this.layerColors.get(primitive.layer) || "#212529";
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
          ctx.lineWidth = 1.4;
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
      ctx.strokeStyle = axis ? "#adb5bd" : "#e9ecef";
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
      ctx.strokeStyle = axis ? "#adb5bd" : "#e9ecef";
      ctx.lineWidth = 1;
      ctx.setLineDash(axis ? [4, 4] : []);
      ctx.stroke();
    }
    ctx.setLineDash([]);
  }
}

const panes = {
  a: new PreviewPane("canvasA", "statusA", "DXF A を選択するとプレビューを表示する。"),
  b: new PreviewPane("canvasB", "statusB", "DXF B を選択するとプレビューを表示する。"),
};

function errorMessage(error) {
  const text = String(error?.message || error || "不明なエラー");
  const lines = text.trim().split("\n").filter(Boolean);
  return lines[lines.length - 1] || text;
}

function setVerdict(text, className = "") {
  elements.verdict.textContent = text;
  elements.verdict.className = `verdict ${className}`.trim();
}

function updateJudgeButton() {
  elements.judgeBtn.disabled = !(runtimeReady && files.a.bytes && files.b.bytes);
  elements.sampleBtn.disabled = !runtimeReady;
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
    setVerdict(payload.verdict, payload.equal ? "equal" : "not-equal");
    elements.report.textContent = payload.report;
  } catch (error) {
    setVerdict("エラー", "error");
    elements.report.textContent = errorMessage(error);
  }
}

function sampleDxf(reverse) {
  const entities = [
    "  0\nLWPOLYLINE\n  5\n2B\n100\nAcDbEntity\n  8\nOUTLINE\n100\nAcDbPolyline\n 90\n4\n 70\n1\n 10\n0.0\n 20\n0.0\n 42\n0.2\n 10\n120.0\n 20\n0.0\n 10\n120.0\n 20\n35.0\n 10\n0.0\n 20\n35.0\n",
    "  0\nCIRCLE\n  5\n3C\n  8\n0\n 10\n30.0\n 20\n17.5\n 30\n0.0\n 40\n8.0\n",
    "  0\nLINE\n  5\n1A\n  8\nGUIDE\n 10\n0.0\n 20\n0.0\n 30\n0.0\n 11\n120.0\n 21\n35.0\n 31\n0.0\n",
    "  0\nTEXT\n  5\n4D\n  8\nTEXT\n 10\n45.0\n 20\n40.0\n 30\n0.0\n 40\n2.5\n  1\nDXF Checker\n",
  ];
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

panes.a.clear();
panes.b.clear();
updateJudgeButton();
initRuntime();
