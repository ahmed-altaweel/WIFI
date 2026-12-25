import React, { useEffect, useMemo, useRef, useState } from "react";

const TRACK_COLORS = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22", "#17becf"];
const EMPTY_OBJ = {};
const EMPTY_ARR = [];

function formatScaleTick(val) {
  if (!Number.isFinite(val)) return "0";
  if (Math.abs(val) < 1e-9) return "0";
  return Number(val).toFixed(3).replace(/\.?0+$/, "");
}

function computeScaleBounds(heatmap, vmin, vmax) {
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
  title = "",
  height = 430,
}) {
  const canvasRef = useRef(null);
  const [hoverInfo, setHoverInfo] = useState(null);

  const scaleBounds = useMemo(
    () => computeScaleBounds(heatmap, vmin, vmax),
    [heatmap, vmin, vmax]
  );

  const margin = { top: 26, right: 24, bottom: 38, left: 44 };
  const aspect = roomLength / Math.max(roomWidth, 0.1);
  const canvasH = height;
  const plotH = canvasH - margin.top - margin.bottom;
  const plotW = Math.max(220, Math.min(620, Math.round(plotH * aspect)));
  const canvasW = plotW + margin.left + margin.right;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvasW, canvasH);

    // Background
    ctx.fillStyle = "#0b1120";
    ctx.fillRect(0, 0, canvasW, canvasH);

    const toPxX = (x) => margin.left + (x / roomLength) * plotW;
    const toPxY = (y) => margin.top + (1 - y / roomWidth) * plotH;

    // Draw heatmap matrix (origin="lower": row 0 = bottom)
    if (heatmap && heatmap.length > 0 && heatmap[0]?.length > 0) {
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
    ctx.strokeStyle = "rgba(255,255,255,0.16)";
    ctx.lineWidth = 1;
    for (let gx = 0; gx <= roomLength + 1e-6; gx += cellSize) {
      const px = toPxX(gx);
      ctx.beginPath();
      ctx.moveTo(px, margin.top);
      ctx.lineTo(px, margin.top + plotH);
      ctx.stroke();
      ctx.fillStyle = "#94a3b8";
      ctx.font = "10px monospace";
      ctx.textAlign = "center";
      ctx.fillText(gx.toFixed(1).replace(/\.0$/, ""), px, margin.top + plotH + 14);
    }
    for (let gy = 0; gy <= roomWidth + 1e-6; gy += cellSize) {
      const py = toPxY(gy);
      ctx.beginPath();
      ctx.moveTo(margin.left, py);
      ctx.lineTo(margin.left + plotW, py);
      ctx.stroke();
      ctx.fillStyle = "#94a3b8";
      ctx.font = "10px monospace";
      ctx.textAlign = "right";
      ctx.fillText(gy.toFixed(1).replace(/\.0$/, ""), margin.left - 6, py + 3);
    }
    ctx.strokeStyle = "#94a3b8";
    ctx.lineWidth = 1.5;
    ctx.strokeRect(margin.left, margin.top, plotW, plotH);

    // Highlight links
    if (highlightLinks.length > 0) {
      ctx.save();
      ctx.setLineDash([5, 4]);
      highlightLinks.forEach((lk, idx) => {
        const p1 = devices[lk.rx];
        const p2 = devices[lk.tx];
        if (!p1 || !p2) return;
        ctx.strokeStyle = lk.color || TRACK_COLORS[idx % TRACK_COLORS.length];
        ctx.lineWidth = lk.width || 1.8;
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
        ctx.strokeStyle = "#fff";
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
    Object.entries(trails).forEach(([pid, pts]) => {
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
    people.forEach((p) => {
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
      ctx.fillStyle = "#ffffff";
      ctx.font = "bold 11px sans-serif";
      ctx.textAlign = "left";
      ctx.fillText(`P${p.person}`, cx + 11, cy + 4);
    });

    // Detected sources (stars / diamonds)
    sources.forEach((s, idx) => {
      const cx = toPxX(s.x ?? s.X);
      const cy = toPxY(s.y ?? s.Y);
      const col = s.color || "#4ade80";
      ctx.fillStyle = col;
      ctx.strokeStyle = "#ffffff";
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
        ctx.fillStyle = "#ffffff";
        ctx.font = "bold 11px monospace";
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
      ctx.fillStyle = isTx ? "#ff9757" : "#44bdff";
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 1.3;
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
      ctx.fillStyle = "#e2e8f0";
      ctx.font = "bold 10px monospace";
      ctx.textAlign = coords[0] >= roomLength - 0.3 ? "right" : "left";
      ctx.fillText(name, coords[0] >= roomLength - 0.3 ? cx - 8 : cx + 8, isTx ? cy - 6 : cy + 12);
    });

    // Axis titles
    ctx.fillStyle = "#cbd5e1";
    ctx.font = "11px sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("X (m)", margin.left + plotW / 2, canvasH - 4);
  }, [roomLength, roomWidth, cellSize, devices, txDevices, heatmap, scaleBounds, sources, people, trails, tracks, highlightLinks, canvasW, canvasH, plotW, plotH]);

  const handleMouseMove = (e) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const scaleX = canvasW / rect.width;
    const scaleY = canvasH / rect.height;
    const px = (e.clientX - rect.left) * scaleX;
    const py = (e.clientY - rect.top) * scaleY;
    const x = ((px - margin.left) / plotW) * roomLength;
    const y = (1 - (py - margin.top) / plotH) * roomWidth;
    if (x < 0 || x > roomLength || y < 0 || y > roomWidth) {
      setHoverInfo(null);
      return;
    }
    let val = null;
    if (heatmap && heatmap.length > 0 && heatmap[0]?.length > 0) {
      const r = Math.min(heatmap.length - 1, Math.max(0, Math.floor((y / roomWidth) * heatmap.length)));
      const c = Math.min(heatmap[0].length - 1, Math.max(0, Math.floor((x / roomLength) * heatmap[0].length)));
      val = heatmap[r][c];
    }
    setHoverInfo({ x: x.toFixed(2), y: y.toFixed(2), val });
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6, alignItems: "center", width: "100%" }}>
      <div style={{ width: "100%", display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 6 }}>
        <span style={{ fontWeight: 600, fontSize: 13 }}>{title}</span>
        <span className="mono field-hint" dir="ltr">
          {hoverInfo ? `X=${hoverInfo.x}m, Y=${hoverInfo.y}m${hoverInfo.val !== null ? ` | Score=${Number(hoverInfo.val).toFixed(3)}` : ""}` : "مرّر المؤشر لقراءة الإحداثيات"}
        </span>
      </div>
      <canvas
        ref={canvasRef}
        width={canvasW}
        height={canvasH}
        onMouseMove={handleMouseMove}
        onMouseLeave={() => setHoverInfo(null)}
        style={{ maxWidth: "100%", height: "auto", borderRadius: 10, border: "1px solid var(--border-color)" }}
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
      <div style={{ display: "flex", gap: 14, fontSize: 11.5, color: "var(--text-muted)", flexWrap: "wrap" }}>
        <span>▲ TX (مرسل)</span>
        <span>■ RX (مستقبل)</span>
        {people.length > 0 && <span>● مرصود الآن | ○ محفوظ (HOLD)</span>}
        {sources.length > 0 && <span>◆ مصدر مكتشف</span>}
      </div>
    </div>
  );
}
