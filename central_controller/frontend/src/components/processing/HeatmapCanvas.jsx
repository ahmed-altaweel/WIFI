import React, { useEffect, useMemo, useRef, useState } from "react";

const TRACK_COLORS = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22", "#17becf"];
const EMPTY_OBJ = {};
const EMPTY_ARR = [];

export function clientPointToRoomCoords(
  clientX,
  clientY,
  rect,
  { canvasW, canvasH, margin, plotW, plotH, roomLength, roomWidth, edgeTolerancePx = 6 }
) {
  if (!rect || rect.width <= 0 || rect.height <= 0 || plotW <= 0 || plotH <= 0) {
    return null;
  }
  const scaleX = canvasW / rect.width;
  const scaleY = canvasH / rect.height;
  const px = (clientX - rect.left) * scaleX;
  const py = (clientY - rect.top) * scaleY;

  if (
    px < margin.left - edgeTolerancePx ||
    px > margin.left + plotW + edgeTolerancePx ||
    py < margin.top - edgeTolerancePx ||
    py > margin.top + plotH + edgeTolerancePx
  ) {
    return null;
  }

  const rawX = ((px - margin.left) / plotW) * roomLength;
  const rawY = (1 - (py - margin.top) / plotH) * roomWidth;
  const x = Math.min(roomLength, Math.max(0, rawX));
  const y = Math.min(roomWidth, Math.max(0, rawY));
  return {
    x: Number(x.toFixed(2)),
    y: Number(y.toFixed(2)),
  };
}

function formatScaleTick(val) {
  if (!Number.isFinite(val)) return "0";
  if (Math.abs(val) < 1e-9) return "0";
  return Number(val).toFixed(3).replace(/\.?0+$/, "");
}

function readVizTokens(hasHeatmap, themeOverride = null) {
  const defaults = {
    theme: themeOverride || "dark",
    monoFont: '"JetBrains Mono", Consolas, monospace',
    sansFont: '"IBM Plex Sans Arabic", "Segoe UI", Tahoma, Arial, sans-serif',
    canvasBg: hasHeatmap ? "#090d16" : "#0a101d",
    gridStroke: hasHeatmap ? "rgba(255,255,255,0.16)" : "rgba(148,163,184,0.16)",
    axisFill: hasHeatmap ? "#cbd5e1" : "#94a3b8",
    borderStroke: "#64748b",
    txColor: hasHeatmap ? "#ff9757" : "#fb923c",
    rxColor: hasHeatmap ? "#38bdf8" : "#38bdf8",
    labelColor: "#e2e8f0",
    markerStroke: "#ffffff",
    linkStroke: "#38bdf8",
    sourceColor: "#4ade80",
  };
  if (typeof document === "undefined" || typeof getComputedStyle !== "function") {
    if (themeOverride === "light" && !hasHeatmap) {
      return {
        ...defaults,
        theme: "light",
        canvasBg: "#f8fafc",
        gridStroke: "rgba(15,23,42,0.11)",
        axisFill: "#475569",
        borderStroke: "#94a3b8",
        txColor: "#c2410c",
        rxColor: "#0369a1",
        labelColor: "#0f172a",
        linkStroke: "#0284c7",
        sourceColor: "#16a34a",
      };
    }
    return defaults;
  }
  const root = document.documentElement;
  const theme = themeOverride || root?.getAttribute?.("data-theme") || "dark";
  const cs = getComputedStyle(root);
  const pick = (varName, fallback) => cs.getPropertyValue(varName).trim() || fallback;
  const isLightSchematic = !hasHeatmap && theme === "light";
  if (themeOverride === "light" && isLightSchematic) {
    return {
      theme: "light",
      monoFont: pick("--font-mono", defaults.monoFont),
      sansFont: pick("--font-sans", defaults.sansFont),
      canvasBg: "#f8fafc",
      gridStroke: "rgba(15,23,42,0.11)",
      axisFill: "#475569",
      borderStroke: "#94a3b8",
      txColor: "#c2410c",
      rxColor: "#0369a1",
      labelColor: "#0f172a",
      markerStroke: "#ffffff",
      linkStroke: "#0284c7",
      sourceColor: "#16a34a",
    };
  }
  return {
    theme,
    monoFont: pick("--font-mono", defaults.monoFont),
    sansFont: pick("--font-sans", defaults.sansFont),
    canvasBg: hasHeatmap
      ? pick("--viz-heatmap-bg", "#090d16")
      : pick("--viz-schematic-bg", isLightSchematic ? "#f8fafc" : "#0a101d"),
    gridStroke: hasHeatmap
      ? pick("--viz-grid-heatmap", "rgba(255,255,255,0.16)")
      : pick("--viz-grid-schematic", isLightSchematic ? "rgba(15,23,42,0.11)" : "rgba(148,163,184,0.16)"),
    axisFill: hasHeatmap
      ? pick("--viz-axis-heatmap", "#cbd5e1")
      : pick("--viz-axis-schematic", isLightSchematic ? "#475569" : "#94a3b8"),
    borderStroke: hasHeatmap
      ? pick("--viz-border-heatmap", "#64748b")
      : pick("--viz-border-schematic", isLightSchematic ? "#94a3b8" : "#64748b"),
    txColor: hasHeatmap
      ? pick("--viz-tx-heatmap", "#ff9757")
      : pick("--viz-tx-schematic", isLightSchematic ? "#c2410c" : "#fb923c"),
    rxColor: hasHeatmap
      ? pick("--viz-rx-heatmap", "#38bdf8")
      : pick("--viz-rx-schematic", isLightSchematic ? "#0369a1" : "#38bdf8"),
    labelColor: hasHeatmap
      ? pick("--viz-label-heatmap", "#e2e8f0")
      : pick("--viz-label-schematic", isLightSchematic ? "#0f172a" : "#e2e8f0"),
    markerStroke: "#ffffff",
    linkStroke: pick("--viz-link-stroke", isLightSchematic ? "#0284c7" : "#38bdf8"),
    sourceColor: pick("--viz-source-stroke", isLightSchematic ? "#22c55e" : "#4ade80"),
  };
}

export function computeScaleBounds(heatmap, vmin, vmax) {
  const hasExplicitMin = vmin !== null && vmin !== undefined && Number.isFinite(Number(vmin));
  const hasExplicitMax = vmax !== null && vmax !== undefined && Number.isFinite(Number(vmax));
  let dataMin = null;
  let dataMax = null;
  if (heatmap && heatmap.length > 0 && heatmap[0]?.length > 0) {
    for (let r = 0; r < heatmap.length; r++) {
      for (let c = 0; c < heatmap[r].length; c++) {
        const v = heatmap[r][c];
        if (typeof v === "number" && Number.isFinite(v)) {
          if (dataMin === null || v < dataMin) dataMin = v;
          if (dataMax === null || v > dataMax) dataMax = v;
        }
      }
    }
  }
  const lo = hasExplicitMin ? Number(vmin) : dataMin !== null && dataMin < 0 ? dataMin : 0;
  const displayHi = hasExplicitMax ? Number(vmax) : dataMax !== null ? dataMax : lo;
  const hi = displayHi > lo ? displayHi : lo + 1e-8;
  return {
    lo,
    hi,
    displayLo: lo,
    displayHi,
    span: Math.max(hi - lo, 1e-8),
    hasData: dataMax !== null,
  };
}

function infernoColor(t) {
  const x = Math.max(0, Math.min(1, t));
  // Smooth inferno approximation matching matplotlib inferno stops
  const stops = [
    [0, 0, 4],
    [40, 11, 84],
    [101, 21, 110],
    [159, 42, 99],
    [212, 72, 66],
    [245, 125, 21],
    [250, 193, 39],
    [252, 255, 164],
  ];
  const scaled = x * (stops.length - 1);
  const idx = Math.min(stops.length - 2, Math.floor(scaled));
  const frac = scaled - idx;
  const a = stops[idx];
  const b = stops[idx + 1];
  return [
    Math.round(a[0] + (b[0] - a[0]) * frac),
    Math.round(a[1] + (b[1] - a[1]) * frac),
    Math.round(a[2] + (b[2] - a[2]) * frac),
  ];
}

export function computeCanvasDimensions(roomLength = 5.0, roomWidth = 8.0, height = 430) {
  const L = Math.max(0.1, Number(roomLength) || 5.0);
  const W = Math.max(0.1, Number(roomWidth) || 8.0);
  const margin = { top: 26, right: 24, bottom: 38, left: 44 };
  const aspect = L / W;
  const canvasH = height;
  const plotH = canvasH - margin.top - margin.bottom;
  const plotW = Math.max(220, Math.min(620, Math.round(plotH * aspect)));
  const canvasW = plotW + margin.left + margin.right;
  return { margin, canvasW, canvasH, plotW, plotH, roomLength: L, roomWidth: W };
}

export function drawHeatmapScene(
  canvas,
  {
    roomLength = 5.0,
    roomWidth = 8.0,
    cellSize = 1.0,
    devices = EMPTY_OBJ,
    txDevices = null,
    heatmap = null,
    vmin = null,
    vmax = null,
    sources = EMPTY_ARR,
    people = EMPTY_ARR,
    trails = EMPTY_OBJ,
    tracks = EMPTY_ARR,
    highlightLinks = EMPTY_ARR,
    groundTruthMarkers = EMPTY_ARR,
    height = 430,
    dpr = 1,
    themeOverride = null,
  } = {}
) {
  if (!canvas) return null;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;

  const dims = computeCanvasDimensions(roomLength, roomWidth, height);
  const { margin, canvasW, canvasH, plotW, plotH, roomLength: L, roomWidth: W } = dims;
  const safeStep = Math.max(0.05, Number(cellSize) || 1.0);
  const scaleBounds = computeScaleBounds(heatmap, vmin, vmax);
  const hasHeatmap = Boolean(heatmap && heatmap.length > 0 && heatmap[0]?.length > 0);
  const viz = readVizTokens(hasHeatmap, themeOverride);

  const pixelRatio = Number.isFinite(dpr) && dpr > 1 ? dpr : 1;
  if (pixelRatio > 1 && typeof ctx.setTransform === "function") {
    canvas.width = Math.round(canvasW * pixelRatio);
    canvas.height = Math.round(canvasH * pixelRatio);
    ctx.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
  } else {
    canvas.width = canvasW;
    canvas.height = canvasH;
    if (typeof ctx.setTransform === "function") {
      ctx.setTransform(1, 0, 0, 1, 0, 0);
    }
  }

  ctx.clearRect(0, 0, canvasW, canvasH);

  // Background
  ctx.fillStyle = viz.canvasBg;
  ctx.fillRect(0, 0, canvasW, canvasH);

  const toPxX = (x) => margin.left + (x / L) * plotW;
  const toPxY = (y) => margin.top + (1 - y / W) * plotH;

  // Draw heatmap matrix (origin="lower": row 0 = bottom)
  if (hasHeatmap) {
    const rows = heatmap.length;
    const cols = heatmap[0].length;
    const cellW = plotW / cols;
    const cellH = plotH / rows;
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        const val = heatmap[r][c] ?? 0;
        const [cr, cg, cb] = infernoColor((val - scaleBounds.lo) / scaleBounds.span);
        ctx.fillStyle = `rgb(${cr},${cg},${cb})`;
        const x0 = margin.left + c * cellW;
        const y0 = margin.top + (rows - 1 - r) * cellH;
        ctx.fillRect(x0, y0, Math.ceil(cellW), Math.ceil(cellH));
      }
    }
  }

  // Room grid & border
  ctx.strokeStyle = viz.gridStroke;
  ctx.lineWidth = 1;
  for (let gx = 0; gx <= L + 1e-6; gx += safeStep) {
    const px = toPxX(gx);
    ctx.beginPath();
    ctx.moveTo(px, margin.top);
    ctx.lineTo(px, margin.top + plotH);
    ctx.stroke();
    ctx.fillStyle = viz.axisFill;
    ctx.font = `10px ${viz.monoFont}`;
    ctx.textAlign = "center";
    ctx.fillText(gx.toFixed(1).replace(/\.0$/, ""), px, margin.top + plotH + 14);
  }
  for (let gy = 0; gy <= W + 1e-6; gy += safeStep) {
    const py = toPxY(gy);
    ctx.beginPath();
    ctx.moveTo(margin.left, py);
    ctx.lineTo(margin.left + plotW, py);
    ctx.stroke();
    ctx.fillStyle = viz.axisFill;
    ctx.font = `10px ${viz.monoFont}`;
    ctx.textAlign = "right";
    ctx.fillText(gy.toFixed(1).replace(/\.0$/, ""), margin.left - 6, py + 3);
  }
  ctx.strokeStyle = viz.borderStroke;
  ctx.lineWidth = 1.6;
  ctx.strokeRect(margin.left, margin.top, plotW, plotH);

  // Highlight links
  if (highlightLinks.length > 0) {
    ctx.save();
    ctx.setLineDash([5, 4]);
    highlightLinks.forEach((lk, idx) => {
      const p1 = devices[lk.rx];
      const p2 = devices[lk.tx];
      if (!p1 || !p2) return;
      ctx.strokeStyle = lk.color || TRACK_COLORS[idx % TRACK_COLORS.length] || viz.linkStroke;
      ctx.lineWidth = lk.width || 2.0;
      ctx.beginPath();
      ctx.moveTo(toPxX(p1[0]), toPxY(p1[1]));
      ctx.lineTo(toPxX(p2[0]), toPxY(p2[1]));
      ctx.stroke();
    });
    ctx.restore();
  }

  // Offline/static tracks
  tracks.forEach((tr, idx) => {
    const col = tr.color || TRACK_COLORS[idx % TRACK_COLORS.length];
    const pts = tr.points || [];
    if (pts.length > 1) {
      ctx.strokeStyle = col;
      ctx.lineWidth = 2.2;
      ctx.beginPath();
      pts.forEach((p, i) => {
        if (i === 0) ctx.moveTo(toPxX(p.x), toPxY(p.y));
        else ctx.lineTo(toPxX(p.x), toPxY(p.y));
      });
      ctx.stroke();
    }
    if (pts.length > 0) {
      const first = pts[0];
      const last = pts[pts.length - 1];
      ctx.fillStyle = col;
      ctx.strokeStyle = viz.markerStroke;
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.arc(toPxX(first.x), toPxY(first.y), 5, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.fillRect(toPxX(last.x) - 5, toPxY(last.y) - 5, 10, 10);
      ctx.strokeRect(toPxX(last.x) - 5, toPxY(last.y) - 5, 10, 10);
    }
  });

  // V5 trails
  Object.entries(trails || {}).forEach(([pid, pts]) => {
    const col = TRACK_COLORS[(Number(pid) - 1) % TRACK_COLORS.length];
    if (!pts || pts.length < 2) return;
    ctx.strokeStyle = col;
    ctx.lineWidth = 2;
    ctx.beginPath();
    pts.forEach((p, i) => {
      if (i === 0) ctx.moveTo(toPxX(p.x), toPxY(p.y));
      else ctx.lineTo(toPxX(p.x), toPxY(p.y));
    });
    ctx.stroke();
  });

  // V5 people markers (solid = detected now, hollow = held)
  (people || []).forEach((p) => {
    const col = TRACK_COLORS[(p.person - 1) % TRACK_COLORS.length];
    const cx = toPxX(p.x);
    const cy = toPxY(p.y);
    ctx.beginPath();
    ctx.arc(cx, cy, 8, 0, Math.PI * 2);
    if (!p.held) {
      ctx.fillStyle = col;
      ctx.fill();
    }
    ctx.strokeStyle = col;
    ctx.lineWidth = 2.8;
    ctx.stroke();
    ctx.fillStyle = viz.labelColor;
    ctx.font = `bold 11px ${viz.monoFont}`;
    ctx.textAlign = "left";
    ctx.fillText(`P${p.person}`, cx + 11, cy + 4);
  });

  // Detected sources (stars / diamonds)
  (sources || []).forEach((s, idx) => {
    const cx = toPxX(s.x ?? s.X);
    const cy = toPxY(s.y ?? s.Y);
    const col = s.color || viz.sourceColor;
    ctx.fillStyle = col;
    ctx.strokeStyle = viz.markerStroke;
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.moveTo(cx, cy - 8);
    ctx.lineTo(cx + 7, cy);
    ctx.lineTo(cx, cy + 8);
    ctx.lineTo(cx - 7, cy);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
    if (s.label || s.Rank) {
      ctx.fillStyle = viz.labelColor;
      ctx.font = `bold 11px ${viz.monoFont}`;
      ctx.textAlign = "left";
      ctx.fillText(s.label || `S${s.Rank ?? idx + 1}`, cx + 9, cy - 4);
    }
  });

  // Devices (TX triangles, RX squares)
  Object.entries(devices || {}).forEach(([name, coords]) => {
    if (!Array.isArray(coords) || coords.length < 2) return;
    const cx = toPxX(coords[0]);
    const cy = toPxY(coords[1]);
    const isTx = /^tx/i.test(name) || (Array.isArray(txDevices) && txDevices.includes(name));
    ctx.fillStyle = isTx ? viz.txColor : viz.rxColor;
    ctx.strokeStyle = viz.markerStroke;
    ctx.lineWidth = 1.4;
    if (isTx) {
      ctx.beginPath();
      ctx.moveTo(cx, cy - 6);
      ctx.lineTo(cx + 6, cy + 5);
      ctx.lineTo(cx - 6, cy + 5);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
    } else {
      ctx.fillRect(cx - 5, cy - 5, 10, 10);
      ctx.strokeRect(cx - 5, cy - 5, 10, 10);
    }
    ctx.fillStyle = viz.labelColor;
    ctx.font = `bold 10.5px ${viz.monoFont}`;
    ctx.textAlign = coords[0] >= L - 0.3 ? "right" : "left";
    ctx.fillText(name, coords[0] >= L - 0.3 ? cx - 8 : cx + 8, isTx ? cy - 6 : cy + 12);
  });

  // Ground Truth logged markers & per-person trajectory lines
  if (Array.isArray(groundTruthMarkers) && groundTruthMarkers.length > 0) {
    const byPerson = new Map();
    groundTruthMarkers.forEach((m, idx) => {
      const key = String(m.person ?? "1");
      if (!byPerson.has(key)) byPerson.set(key, []);
      byPerson.get(key).push({ ...m, _seq: idx + 1 });
    });

    let pIdx = 0;
    byPerson.forEach((pts, personKey) => {
      const col = TRACK_COLORS[pIdx % TRACK_COLORS.length];
      pIdx += 1;
      if (pts.length > 1) {
        ctx.save();
        ctx.strokeStyle = col;
        ctx.lineWidth = 2.0;
        ctx.setLineDash([4, 3]);
        ctx.beginPath();
        pts.forEach((pt, i) => {
          if (i === 0) ctx.moveTo(toPxX(pt.x), toPxY(pt.y));
          else ctx.lineTo(toPxX(pt.x), toPxY(pt.y));
        });
        ctx.stroke();
        ctx.restore();
      }
      pts.forEach((pt, i) => {
        const cx = toPxX(pt.x);
        const cy = toPxY(pt.y);
        ctx.fillStyle = col;
        ctx.strokeStyle = viz.markerStroke;
        ctx.lineWidth = 1.8;
        ctx.beginPath();
        ctx.arc(cx, cy, 6.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
        ctx.beginPath();
        ctx.moveTo(cx - 9, cy);
        ctx.lineTo(cx + 9, cy);
        ctx.moveTo(cx, cy - 9);
        ctx.lineTo(cx, cy + 9);
        ctx.strokeStyle = col;
        ctx.lineWidth = 1.2;
        ctx.stroke();

        ctx.fillStyle = viz.labelColor;
        ctx.font = `bold 10px ${viz.monoFont}`;
        ctx.textAlign = pt.x >= L - 0.5 ? "right" : "left";
        ctx.fillText(`P${personKey}#${i + 1}`, pt.x >= L - 0.5 ? cx - 10 : cx + 10, cy - 6);
      });
    });
  }

  // Axis titles
  ctx.fillStyle = viz.axisFill;
  ctx.font = `11px ${viz.sansFont}`;
  ctx.textAlign = "center";
  ctx.fillText("X (m)", margin.left + plotW / 2, canvasH - 4);

  return { ...dims, scaleBounds, hasHeatmap };
}

export function renderHeatmapSnapshot(options = {}) {
  if (typeof document === "undefined") {
    return { dataUrl: "", scaleBounds: computeScaleBounds(options.heatmap, options.vmin, options.vmax), hasHeatmap: false };
  }
  const canvas = document.createElement("canvas");
  const result = drawHeatmapScene(canvas, {
    ...options,
    dpr: options.dpr ?? 2,
    themeOverride: options.themeOverride ?? "light",
  });
  const dataUrl = typeof canvas.toDataURL === "function" ? canvas.toDataURL("image/png") : "";
  return {
    dataUrl,
    scaleBounds: result?.scaleBounds || computeScaleBounds(options.heatmap, options.vmin, options.vmax),
    hasHeatmap: Boolean(result?.hasHeatmap),
    width: result?.canvasW || 0,
    height: result?.canvasH || 0,
  };
}

export function HeatmapCanvas({
  roomLength = 5.0,
  roomWidth = 8.0,
  cellSize = 1.0,
  devices = EMPTY_OBJ,
  txDevices = null,
  heatmap = null,
  vmin = null,
  vmax = null,
  showColorScale = false,
  colorScaleLabel = "",
  sources = EMPTY_ARR,
  people = EMPTY_ARR,
  trails = EMPTY_OBJ,
  tracks = EMPTY_ARR,
  highlightLinks = EMPTY_ARR,
  groundTruthMarkers = EMPTY_ARR,
  interactive = false,
  onMapClick = null,
  title = "",
  height = 430,
}) {
  const canvasRef = useRef(null);
  const [hoverInfo, setHoverInfo] = useState(null);
  const [renderTick, setRenderTick] = useState(0);

  // Redraw when [data-theme] toggles or bundled local fonts finish loading
  useEffect(() => {
    let active = true;
    let observer = null;
    if (typeof MutationObserver !== "undefined" && typeof document !== "undefined" && document.documentElement) {
      observer = new MutationObserver(() => {
        if (active) setRenderTick((t) => t + 1);
      });
      observer.observe(document.documentElement, {
        attributes: true,
        attributeFilter: ["data-theme"],
      });
    }
    if (typeof document !== "undefined" && document.fonts?.ready?.then) {
      document.fonts.ready.then(() => {
        if (active) setRenderTick((t) => t + 1);
      });
    }
    return () => {
      active = false;
      observer?.disconnect();
    };
  }, []);

  const scaleBounds = useMemo(
    () => computeScaleBounds(heatmap, vmin, vmax),
    [heatmap, vmin, vmax]
  );

  const { margin, canvasW, canvasH, plotW, plotH } = useMemo(
    () => computeCanvasDimensions(roomLength, roomWidth, height),
    [roomLength, roomWidth, height]
  );

  useEffect(() => {
    drawHeatmapScene(canvasRef.current, {
      roomLength,
      roomWidth,
      cellSize,
      devices,
      txDevices,
      heatmap,
      vmin,
      vmax,
      sources,
      people,
      trails,
      tracks,
      highlightLinks,
      groundTruthMarkers,
      height,
      dpr: 1,
    });
  }, [roomLength, roomWidth, cellSize, devices, txDevices, heatmap, vmin, vmax, sources, people, trails, tracks, highlightLinks, groundTruthMarkers, height, renderTick]);

  const handleMouseMove = (e) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const pt = clientPointToRoomCoords(e.clientX, e.clientY, rect, {
      canvasW,
      canvasH,
      margin,
      plotW,
      plotH,
      roomLength,
      roomWidth,
      edgeTolerancePx: 0,
    });
    if (!pt) {
      setHoverInfo(null);
      return;
    }
    let val = null;
    if (heatmap && heatmap.length > 0 && heatmap[0]?.length > 0) {
      const r = Math.min(heatmap.length - 1, Math.max(0, Math.floor((pt.y / roomWidth) * heatmap.length)));
      const c = Math.min(heatmap[0].length - 1, Math.max(0, Math.floor((pt.x / roomLength) * heatmap[0].length)));
      val = heatmap[r][c];
    }
    setHoverInfo({ x: pt.x.toFixed(2), y: pt.y.toFixed(2), val });
  };

  const handleCanvasClick = (e) => {
    if (!interactive || typeof onMapClick !== "function") return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const pt = clientPointToRoomCoords(e.clientX, e.clientY, rect, {
      canvasW,
      canvasH,
      margin,
      plotW,
      plotH,
      roomLength,
      roomWidth,
    });
    if (pt) {
      onMapClick(pt);
    }
  };

  return (
    <div className="viz-stage">
      <div className="viz-stage-header">
        <span className="viz-stage-title">{title}</span>
        <span className="mono field-hint" dir="ltr">
          {hoverInfo
            ? `X=${hoverInfo.x}m, Y=${hoverInfo.y}m${hoverInfo.val !== null ? ` | Score=${Number(hoverInfo.val).toFixed(3)}` : ""}`
            : "مرّر المؤشر لقراءة الإحداثيات"}
        </span>
      </div>
      <canvas
        ref={canvasRef}
        width={canvasW}
        height={canvasH}
        onMouseMove={handleMouseMove}
        onMouseLeave={() => setHoverInfo(null)}
        onClick={handleCanvasClick}
        style={interactive ? { cursor: "crosshair" } : undefined}
        className="viz-canvas"
      />
      {showColorScale && (
        <div className="heatmap-colorbar" aria-label={colorScaleLabel || "مقياس شدة الألوان"}>
          {colorScaleLabel && (
            <span className="field-hint" style={{ whiteSpace: "nowrap" }}>
              {colorScaleLabel}:
            </span>
          )}
          <span className="mono field-hint" dir="ltr">
            {formatScaleTick(scaleBounds.displayLo)}
          </span>
          <div className="heatmap-colorbar-track" aria-hidden="true" />
          <span className="mono field-hint" dir="ltr">
            {formatScaleTick((scaleBounds.displayLo + scaleBounds.displayHi) / 2)}
          </span>
          <span className="mono field-hint" dir="ltr">
            {formatScaleTick(scaleBounds.displayHi)}
          </span>
        </div>
      )}
      <div className="viz-legend">
        <span className="viz-legend-item">
          <span className="viz-legend-tx" aria-hidden="true">▲</span>
          <span><span className="mono" dir="ltr">TX</span> (مرسل)</span>
        </span>
        <span className="viz-legend-item">
          <span className="viz-legend-rx" aria-hidden="true">■</span>
          <span><span className="mono" dir="ltr">RX</span> (مستقبل)</span>
        </span>
        {people.length > 0 && (
          <span className="viz-legend-item">
            <span>● مرصود الآن | ○ محفوظ (<span className="mono" dir="ltr">HOLD</span>)</span>
          </span>
        )}
        {sources.length > 0 && (
          <span className="viz-legend-item">
            <span>◆ مصدر مكتشف</span>
          </span>
        )}
        {(interactive || groundTruthMarkers.length > 0) && (
          <span className="viz-legend-item">
            <span>⊕ علامة حقيقة مرجعية (<span className="mono" dir="ltr">GT</span>)</span>
          </span>
        )}
      </div>
    </div>
  );
}
