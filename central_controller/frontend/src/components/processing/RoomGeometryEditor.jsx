import React, { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Eye, Move, Plus, RotateCcw, Trash2 } from "lucide-react";
import {
  clampDraggedRoomCoord,
  computeGeometricCoveragePreview,
  countPointCoverage,
  hitTestDeviceMarker,
} from "./geometryPreview";

function isCompleteNumericDraft(raw) {
  const trimmed = String(raw ?? "").trim();
  if (!trimmed || trimmed.endsWith(".")) return false;
  return /^-?(?:\d+(?:\.\d+)?|\.\d+)$/.test(trimmed);
}

function SyncedCoordInput({ value, onCommit, ariaLabel }) {
  const [draft, setDraft] = useState(null);
  const lastPropRef = useRef(value);

  useEffect(() => {
    if (value !== lastPropRef.current) {
      lastPropRef.current = value;
      setDraft(null);
    }
  }, [value]);

  const displayValue = draft !== null ? draft : value === null || value === undefined ? "" : String(value);

  return (
    <input
      type="text"
      inputMode="decimal"
      dir="ltr"
      aria-label={ariaLabel}
      className="input mono"
      style={{ width: 82, padding: "4px 6px" }}
      value={displayValue}
      onChange={(e) => {
        const raw = e.target.value;
        setDraft(raw);
        if (isCompleteNumericDraft(raw)) {
          const parsed = parseFloat(raw.trim());
          if (Number.isFinite(parsed)) {
            lastPropRef.current = parsed;
            onCommit(parsed);
          }
        }
      }}
      onBlur={() => {
        if (draft === null) return;
        const trimmed = draft.trim();
        if (isCompleteNumericDraft(trimmed) || /^-?\d+\.$/.test(trimmed)) {
          const parsed = parseFloat(trimmed);
          if (Number.isFinite(parsed)) {
            lastPropRef.current = parsed;
            onCommit(parsed);
          }
        }
        setDraft(null);
      }}
    />
  );
}

function readGeometryCanvasTokens() {
  const defaults = {
    monoFont: '"JetBrains Mono", Consolas, monospace',
    sansFont: '"IBM Plex Sans Arabic", "Segoe UI", Tahoma, Arial, sans-serif',
    canvasBg: "#0a101d",
    gridStroke: "rgba(148,163,184,0.16)",
    axisFill: "#94a3b8",
    borderStroke: "#64748b",
    txColor: "#fb923c",
    rxColor: "#38bdf8",
    labelColor: "#e2e8f0",
    markerStroke: "#ffffff",
    linkStroke: "rgba(56, 189, 248, 0.35)",
    selectionRing: "#facc15",
  };
  if (typeof document === "undefined" || typeof getComputedStyle !== "function") {
    return defaults;
  }
  const root = document.documentElement;
  const theme = root?.getAttribute?.("data-theme") || "dark";
  const cs = getComputedStyle(root);
  const pick = (varName, fallback) => cs.getPropertyValue(varName).trim() || fallback;
  const isLight = theme === "light";
  return {
    monoFont: pick("--font-mono", defaults.monoFont),
    sansFont: pick("--font-sans", defaults.sansFont),
    canvasBg: pick("--viz-schematic-bg", isLight ? "#f8fafc" : "#0a101d"),
    gridStroke: pick("--viz-grid-schematic", isLight ? "rgba(15,23,42,0.11)" : "rgba(148,163,184,0.16)"),
    axisFill: pick("--viz-axis-schematic", isLight ? "#475569" : "#94a3b8"),
    borderStroke: pick("--viz-border-schematic", isLight ? "#94a3b8" : "#64748b"),
    txColor: pick("--viz-tx-schematic", isLight ? "#c2410c" : "#fb923c"),
    rxColor: pick("--viz-rx-schematic", isLight ? "#0369a1" : "#38bdf8"),
    labelColor: pick("--viz-label-schematic", isLight ? "#0f172a" : "#e2e8f0"),
    markerStroke: "#ffffff",
    linkStroke: isLight ? "rgba(2, 132, 199, 0.34)" : "rgba(56, 189, 248, 0.34)",
    selectionRing: isLight ? "#1d4ed8" : "#facc15",
  };
}

export function RoomGeometryEditor({
  devices = {},
  roomLength = 5,
  roomWidth = 8,
  cellSize = 1,
  detectedTransmitters = [],
  detectedReceivers = [],
  corridorWidthDefault = 0.45,
  frequencyGhzDefault = 2.4,
  onSyncFromData = null,
  onChange,
}) {
  const [newName, setNewName] = useState("");
  const [selectedDevice, setSelectedDevice] = useState("");
  const [draggingDevice, setDraggingDevice] = useState("");
  const [hoverDevice, setHoverDevice] = useState("");
  const [hoverPoint, setHoverPoint] = useState(null);
  const [showCoverage, setShowCoverage] = useState(true);
  const [showLinks, setShowLinks] = useState(true);
  const [corridorMode, setCorridorMode] = useState("excess");
  const [snapStep, setSnapStep] = useState(0.05);
  const [renderTick, setRenderTick] = useState(0);

  const canvasRef = useRef(null);
  const safeDevices = devices || {};
  const entries = Object.entries(safeDevices);
  const L = Math.max(0.5, Number(roomLength) || 5);
  const W = Math.max(0.5, Number(roomWidth) || 8);
  const stepGrid = Math.max(0.1, Number(cellSize) || 1);

  const height = 350;
  const margin = { top: 24, right: 22, bottom: 36, left: 42 };
  const aspect = L / Math.max(W, 0.1);
  const plotH = height - margin.top - margin.bottom;
  const plotW = Math.max(220, Math.min(580, Math.round(plotH * aspect)));
  const canvasW = plotW + margin.left + margin.right;
  const canvasH = height;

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

  const coveragePreview = useMemo(
    () =>
      computeGeometricCoveragePreview({
        roomLength: L,
        roomWidth: W,
        devices: safeDevices,
        detectedTransmitters,
        detectedReceivers,
        corridorMode,
        corridorWidthM: corridorWidthDefault,
        frequencyGhz: frequencyGhzDefault,
      }),
    [L, W, safeDevices, detectedTransmitters, detectedReceivers, corridorMode, corridorWidthDefault, frequencyGhzDefault]
  );

  const isTxDevice = (name) =>
    (detectedTransmitters || []).includes(name) ||
    (!(detectedReceivers || []).includes(name) && /^tx/i.test(name));

  const updateCoord = (name, axisIdx, numVal) => {
    const clamped =
      axisIdx === 0 ? Math.min(L, Math.max(0, Number(numVal))) : Math.min(W, Math.max(0, Number(numVal)));
    const next = structuredClone(safeDevices);
    const cur = Array.isArray(next[name]) ? [...next[name]] : [0, 0];
    cur[axisIdx] = Number(clamped.toFixed(2));
    next[name] = cur;
    onChange(next);
  };

  const setDeviceCoords = (name, x, y) => {
    const next = structuredClone(safeDevices);
    next[name] = [Math.min(L, Math.max(0, x)), Math.min(W, Math.max(0, y))];
    onChange(next);
  };

  const removeDev = (name) => {
    const next = structuredClone(safeDevices);
    delete next[name];
    if (selectedDevice === name) setSelectedDevice("");
    onChange(next);
  };

  const addDev = () => {
    const clean = newName.trim().toUpperCase();
    if (!clean || safeDevices[clean]) return;
    const initX = Number((L * 0.5).toFixed(2));
    const initY = Number((W * 0.5).toFixed(2));
    onChange({ ...safeDevices, [clean]: [initX, initY] });
    setSelectedDevice(clean);
    setNewName("");
  };

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr =
      typeof ctx.setTransform === "function" && typeof window !== "undefined"
        ? Math.min(2, window.devicePixelRatio || 1)
        : 1;
    if (dpr > 1) {
      canvas.width = Math.round(canvasW * dpr);
      canvas.height = Math.round(canvasH * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    const viz = readGeometryCanvasTokens();
    ctx.clearRect(0, 0, canvasW, canvasH);
    ctx.fillStyle = viz.canvasBg;
    ctx.fillRect(0, 0, canvasW, canvasH);

    const toPxX = (x) => margin.left + (x / L) * plotW;
    const toPxY = (y) => margin.top + (1 - y / W) * plotH;

    // 1. Estimated uncovered / low-link-density coverage overlay
    if (showCoverage && coveragePreview.links.length > 0) {
      const { grid, rows, cols } = coveragePreview;
      const cellW = plotW / cols;
      const cellH = plotH / rows;
      for (let r = 0; r < rows; r++) {
        for (let c = 0; c < cols; c++) {
          const cnt = grid[r][c];
          if (cnt === 0) ctx.fillStyle = "rgba(239, 68, 68, 0.24)";
          else if (cnt === 1) ctx.fillStyle = "rgba(245, 158, 11, 0.19)";
          else ctx.fillStyle = "rgba(34, 197, 94, 0.08)";
          const x0 = margin.left + c * cellW;
          const y0 = margin.top + (rows - 1 - r) * cellH;
          ctx.fillRect(x0, y0, Math.ceil(cellW), Math.ceil(cellH));
        }
      }
    }

    // 2. Room grid & axes
    ctx.strokeStyle = viz.gridStroke;
    ctx.lineWidth = 1;
    for (let gx = 0; gx <= L + 1e-6; gx += stepGrid) {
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
    for (let gy = 0; gy <= W + 1e-6; gy += stepGrid) {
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

    // 3. Candidate link lines
    if (showLinks && coveragePreview.links.length > 0) {
      ctx.save();
      ctx.setLineDash([4, 4]);
      ctx.strokeStyle = viz.linkStroke;
      ctx.lineWidth = 1.3;
      for (const lk of coveragePreview.links) {
        ctx.beginPath();
        ctx.moveTo(toPxX(lk.ax), toPxY(lk.ay));
        ctx.lineTo(toPxX(lk.bx), toPxY(lk.by));
        ctx.stroke();
      }
      ctx.restore();
    }

    // 4. TX & RX markers (interactive handles)
    for (const [name, coords] of entries) {
      if (!Array.isArray(coords) || coords.length < 2) continue;
      const cx = toPxX(Number(coords[0]) || 0);
      const cy = toPxY(Number(coords[1]) || 0);
      const isTx = isTxDevice(name);
      const isSelected = name === selectedDevice || name === draggingDevice || name === hoverDevice;

      if (isSelected) {
        ctx.beginPath();
        ctx.arc(cx, cy, 12, 0, Math.PI * 2);
        ctx.strokeStyle = viz.selectionRing;
        ctx.lineWidth = 2;
        ctx.stroke();
      }

      ctx.fillStyle = isTx ? viz.txColor : viz.rxColor;
      ctx.strokeStyle = viz.markerStroke;
      ctx.lineWidth = 1.5;
      if (isTx) {
        ctx.beginPath();
        ctx.moveTo(cx, cy - 7);
        ctx.lineTo(cx + 7, cy + 6);
        ctx.lineTo(cx - 7, cy + 6);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
      } else {
        ctx.fillRect(cx - 6, cy - 6, 12, 12);
        ctx.strokeRect(cx - 6, cy - 6, 12, 12);
      }

      ctx.fillStyle = viz.labelColor;
      ctx.font = `bold 10.5px ${viz.monoFont}`;
      ctx.textAlign = Number(coords[0]) >= L - 0.35 ? "right" : "left";
      ctx.fillText(name, Number(coords[0]) >= L - 0.35 ? cx - 10 : cx + 10, isTx ? cy - 7 : cy + 13);
    }

    ctx.fillStyle = viz.axisFill;
    ctx.font = `11px ${viz.sansFont}`;
    ctx.textAlign = "center";
    ctx.fillText("X (m)", margin.left + plotW / 2, canvasH - 5);
  }, [L, W, stepGrid, entries, selectedDevice, draggingDevice, hoverDevice, showCoverage, showLinks, coveragePreview, canvasW, canvasH, plotW, plotH, renderTick]);

  const handlePointerDown = (e) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const hit = hitTestDeviceMarker(e.clientX, e.clientY, rect, {
      canvasW,
      canvasH,
      margin,
      plotW,
      plotH,
      roomLength: L,
      roomWidth: W,
      devices: safeDevices,
    });
    if (hit) {
      setSelectedDevice(hit);
      setDraggingDevice(hit);
      canvas.setPointerCapture?.(e.pointerId);
    }
  };

  const handlePointerMove = (e) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    if (draggingDevice) {
      const pt = clampDraggedRoomCoord(e.clientX, e.clientY, rect, {
        canvasW,
        canvasH,
        margin,
        plotW,
        plotH,
        roomLength: L,
        roomWidth: W,
        snapStep,
      });
      if (pt) {
        setDeviceCoords(draggingDevice, pt.x, pt.y);
        const cov = countPointCoverage(pt.x, pt.y, coveragePreview.links, {
          corridorMode,
          corridorWidthM: corridorWidthDefault,
          frequencyGhz: frequencyGhzDefault,
        });
        setHoverPoint({ x: pt.x.toFixed(2), y: pt.y.toFixed(2), cov, dev: draggingDevice });
      }
      return;
    }

    const hit = hitTestDeviceMarker(e.clientX, e.clientY, rect, {
      canvasW,
      canvasH,
      margin,
      plotW,
      plotH,
      roomLength: L,
      roomWidth: W,
      devices: safeDevices,
    });
    setHoverDevice(hit || "");
    const pt = clampDraggedRoomCoord(e.clientX, e.clientY, rect, {
      canvasW,
      canvasH,
      margin,
      plotW,
      plotH,
      roomLength: L,
      roomWidth: W,
      snapStep: 0.01,
    });
    if (pt) {
      const cov = countPointCoverage(pt.x, pt.y, coveragePreview.links, {
        corridorMode,
        corridorWidthM: corridorWidthDefault,
        frequencyGhz: frequencyGhzDefault,
      });
      setHoverPoint({ x: pt.x.toFixed(2), y: pt.y.toFixed(2), cov, dev: hit || "" });
    }
  };

  const stopDrag = (e) => {
    if (draggingDevice) {
      canvasRef.current?.releasePointerCapture?.(e?.pointerId);
      setDraggingDevice("");
    }
  };

  const handleCanvasKeyDown = (e) => {
    if (!selectedDevice || !Array.isArray(safeDevices[selectedDevice])) return;
    const delta = e.shiftKey ? 0.5 : snapStep || 0.1;
    const [cx, cy] = safeDevices[selectedDevice].map(Number);
    if (e.key === "ArrowRight") {
      e.preventDefault();
      setDeviceCoords(selectedDevice, Number((cx + delta).toFixed(2)), cy);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      setDeviceCoords(selectedDevice, Number((cx - delta).toFixed(2)), cy);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setDeviceCoords(selectedDevice, cx, Number((cy + delta).toFixed(2)));
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      setDeviceCoords(selectedDevice, cx, Number((cy - delta).toFixed(2)));
    }
  };

  const zeroOriginCount = entries.filter(([, c]) => Array.isArray(c) && Number(c[0]) === 0 && Number(c[1]) === 0).length;

  return (
    <div className="grid-2" style={{ alignItems: "start" }}>
      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        <div className="table-wrap" style={{ maxHeight: 350, overflowY: "auto" }}>
          <table>
            <thead>
              <tr>
                <th>الجهاز</th>
                <th>النوع</th>
                <th>X (م)</th>
                <th>Y (م)</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {entries.length === 0 ? (
                <tr>
                  <td colSpan={5} className="field-hint" style={{ textAlign: "center", padding: 14 }}>
                    لا توجد أجهزة مستخلصة من البيانات المحددة حالياً. اختر تجربة أو حدد ملفات قياس أو أضف جهازاً يدوياً.
                  </td>
                </tr>
              ) : (
                entries.map(([name, coords]) => {
                  const tx = isTxDevice(name);
                  const active = name === selectedDevice;
                  return (
                    <tr
                      key={name}
                      className={active ? "row-selected" : undefined}
                      onClick={() => setSelectedDevice(name)}
                      style={{ cursor: "pointer" }}
                    >
                      <td className="mono" dir="ltr" style={{ fontWeight: 700 }}>{name}</td>
                      <td>
                        <span className={`badge ${tx ? "badge-warning" : "badge-info"}`}>
                          {tx ? "مرسل TX" : "مستقبل RX"}
                        </span>
                      </td>
                      <td>
                        <SyncedCoordInput
                          ariaLabel={`إحداثي X للجهاز ${name}`}
                          value={coords?.[0] ?? 0}
                          onCommit={(v) => updateCoord(name, 0, v)}
                        />
                      </td>
                      <td>
                        <SyncedCoordInput
                          ariaLabel={`إحداثي Y للجهاز ${name}`}
                          value={coords?.[1] ?? 0}
                          onCommit={(v) => updateCoord(name, 1, v)}
                        />
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-sm btn-ghost"
                          onClick={(e) => {
                            e.stopPropagation();
                            removeDev(name);
                          }}
                          title="حذف"
                          aria-label={`حذف ${name}`}
                        >
                          <Trash2 size={13} />
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          <input
            className="input mono"
            dir="ltr"
            style={{ flex: "1 1 150px" }}
            placeholder="مثلاً TX1 أو RX1"
            aria-label="اسم الجهاز الجديد"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
          />
          <button type="button" className="btn btn-sm" onClick={addDev}>
            <Plus size={13} /> إضافة جهاز
          </button>
          {onSyncFromData && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={onSyncFromData}
              title="استعادة قائمة الأجهزة المستخلصة من البيانات المرفوعة أو ملفات الاستقبال المحددة"
            >
              <RotateCcw size={13} /> مزامنة من البيانات
            </button>
          )}
        </div>
      </div>

      <div className="viz-stage">
        <div className="viz-stage-header">
          <div>
            <span className="viz-stage-title" style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
              <Move size={14} /> محرر هندسة الغرفة التفاعلي (سحب وإفلات)
            </span>
          </div>
          <span className="mono field-hint" dir="ltr">
            {hoverPoint
              ? `${hoverPoint.dev ? `${hoverPoint.dev}: ` : ""}X=${hoverPoint.x}m, Y=${hoverPoint.y}m · Links=${hoverPoint.cov}`
              : "اسحب أي مرسل TX أو مستقبل RX على الخريطة"}
          </span>
        </div>

        <div className="viz-controls" style={{ justifyContent: "space-between" }}>
          <div className="row-actions">
            <label style={{ display: "inline-flex", alignItems: "center", gap: 5, fontSize: 12, cursor: "pointer" }}>
              <input type="checkbox" checked={showCoverage} onChange={(e) => setShowCoverage(e.target.checked)} />
              <span>مناطق التغطية</span>
            </label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 5, fontSize: 12, cursor: "pointer" }}>
              <input type="checkbox" checked={showLinks} onChange={(e) => setShowLinks(e.target.checked)} />
              <span>خطوط الروابط</span>
            </label>
          </div>
          <div className="row-actions">
            <select
              className="select"
              style={{ width: "auto", padding: "3px 8px", fontSize: 12 }}
              aria-label="نموذج معاينة التغطية"
              value={corridorMode}
              onChange={(e) => setCorridorMode(e.target.value)}
            >
              <option value="excess">معاينة: ممر المسار الزائد</option>
              <option value="fresnel">معاينة: نطاق فرينل التقديري</option>
            </select>
            <select
              className="select mono"
              style={{ width: "auto", padding: "3px 8px", fontSize: 12 }}
              aria-label="دقة التقريب أثناء السحب"
              value={snapStep}
              onChange={(e) => setSnapStep(Number(e.target.value))}
            >
              <option value={0.05}>0.05m</option>
              <option value={0.1}>0.10m</option>
              <option value={0.25}>0.25m</option>
              <option value={0.5}>0.50m</option>
            </select>
          </div>
        </div>

        <canvas
          ref={canvasRef}
          width={canvasW}
          height={canvasH}
          tabIndex={0}
          aria-label="لوحة هندسة الغرفة التفاعلية — اسحب الأجهزة أو استخدم الأسهم بعد التحديد"
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={stopDrag}
          onPointerCancel={stopDrag}
          onPointerLeave={() => {
            if (!draggingDevice) {
              setHoverDevice("");
              setHoverPoint(null);
            }
          }}
          onKeyDown={handleCanvasKeyDown}
          className="viz-canvas"
          style={{
            cursor: draggingDevice ? "grabbing" : hoverDevice ? "grab" : "default",
            touchAction: "none",
          }}
        />

        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", width: "100%", justifyContent: "center" }}>
          <span className="badge badge-neutral mono">روابط هندسية: {coveragePreview.stats.linkCount}</span>
          <span className={`badge ${coveragePreview.stats.uncoveredPct > 40 ? "badge-danger" : "badge-neutral"} mono`}>
            غير مغطاة (0 روابط): {coveragePreview.stats.uncoveredPct}%
          </span>
          <span className="badge badge-warning mono">تغطية منخفضة (رابط 1): {coveragePreview.stats.lowDensityPct}%</span>
          <span className="badge badge-success mono">تغطية ≥ 2 رابط: {coveragePreview.stats.multiLinkPct}%</span>
        </div>

        {zeroOriginCount > 1 && (
          <div className="alert alert-warning" style={{ width: "100%", fontSize: 12 }}>
            <AlertTriangle size={14} style={{ flexShrink: 0 }} />
            <span>
              يوجد {zeroOriginCount} أجهزة عند [0, 0]؛ اسحبها على الخريطة إلى مواقعها الفعلية للحصول على توزيع روابط سليم.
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
          <span className="viz-legend-item">
            <span style={{ width: 10, height: 10, borderRadius: 2, background: "rgba(239, 68, 68, 0.45)", display: "inline-block" }} />
            <span>منطقة غير مغطاة</span>
          </span>
          <span className="viz-legend-item">
            <span style={{ width: 10, height: 10, borderRadius: 2, background: "rgba(245, 158, 11, 0.45)", display: "inline-block" }} />
            <span>رابط واحد فقط</span>
          </span>
          <span className="viz-legend-item">
            <Eye size={12} /> <span>معاينة هندسية تقديرية قبل التشغيل</span>
          </span>
        </div>
      </div>
    </div>
  );
}
