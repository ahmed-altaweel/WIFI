import React, { useMemo, useState } from "react";

const SERIES_COLORS = ["#2563eb", "#dc2626", "#16a34a", "#d97706", "#7c3aed", "#0891b2", "#db2777"];

export function LineChartSvg({
  series = [],
  xLabels = [],
  title = "",
  yLabel = "",
  thresholdLines = [],
  height = 240,
}) {
  const [hoverIdx, setHoverIdx] = useState(null);
  const width = 760;
  const pad = { top: 22, right: 18, bottom: 36, left: 54 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const { minY, maxY, maxLen } = useMemo(() => {
    const vals = [];
    let mLen = 0;
    for (const s of series) {
      const arr = s.data || [];
      mLen = Math.max(mLen, arr.length);
      for (const v of arr) {
        if (typeof v === "number" && Number.isFinite(v)) vals.push(v);
      }
    }
    for (const t of thresholdLines) {
      if (typeof t.value === "number" && Number.isFinite(t.value)) vals.push(t.value);
    }
    if (!vals.length) return { minY: 0, maxY: 1, maxLen: mLen };
    let lo = Math.min(...vals);
    let hi = Math.max(...vals);
    if (lo === hi) {
      lo -= 1;
      hi += 1;
    }
    const span = hi - lo;
    return { minY: lo - span * 0.08, maxY: hi + span * 0.08, maxLen: mLen };
  }, [series, thresholdLines]);

  if (!series.length || maxLen === 0) {
    return <div className="field-hint">لا توجد بيانات زمنية للرسم.</div>;
  }

  const xPos = (i) => pad.left + (maxLen <= 1 ? plotW / 2 : (i / (maxLen - 1)) * plotW);
  const yPos = (v) => pad.top + ((maxY - v) / (maxY - minY)) * plotH;

  return (
    <div className="viz-stage" style={{ alignItems: "stretch" }}>
      {title && <div className="viz-stage-title">{title}</div>}
      <div style={{ position: "relative", width: "100%", overflowX: "auto" }}>
        <svg
          viewBox={`0 0 ${width} ${height}`}
          style={{
            width: "100%",
            height: "auto",
            minWidth: 460,
            display: "block",
            background: "var(--bg-surface-2)",
            borderRadius: 8,
            border: "1px solid var(--border-color)",
            fontFamily: "var(--font-mono)",
          }}
          onMouseLeave={() => setHoverIdx(null)}
          onMouseMove={(e) => {
            const rect = e.currentTarget.getBoundingClientRect();
            const relX = ((e.clientX - rect.left) / rect.width) * width - pad.left;
            if (relX >= 0 && relX <= plotW && maxLen > 0) {
              const idx = Math.round((relX / plotW) * (maxLen - 1));
              setHoverIdx(Math.max(0, Math.min(maxLen - 1, idx)));
            }
          }}
        >
          {/* Y ticks */}
          {[0, 0.25, 0.5, 0.75, 1].map((f) => {
            const val = minY + f * (maxY - minY);
            const y = yPos(val);
            return (
              <g key={f}>
                <line x1={pad.left} x2={width - pad.right} y1={y} y2={y} stroke="var(--border-color)" strokeDasharray="3 3" />
                <text x={pad.left - 6} y={y + 4} textAnchor="end" fontSize="10" fill="var(--text-muted)">
                  {val.toFixed(2).replace(/\.?0+$/, "")}
                </text>
              </g>
            );
          })}
          {/* Threshold lines */}
          {thresholdLines.map((t, idx) => (
            <g key={idx}>
              <line
                x1={pad.left}
                x2={width - pad.right}
                y1={yPos(t.value)}
                y2={yPos(t.value)}
                stroke={t.color || "#ef4444"}
                strokeDasharray="5 4"
                strokeWidth="1.4"
              />
              {t.label && (
                <text x={width - pad.right - 4} y={yPos(t.value) - 4} textAnchor="end" fontSize="10" fill={t.color || "#ef4444"}>
                  {t.label}
                </text>
              )}
            </g>
          ))}
          {/* Series polylines */}
          {series.map((s, sIdx) => {
            const col = s.color || SERIES_COLORS[sIdx % SERIES_COLORS.length];
            const segments = [];
            let cur = [];
            (s.data || []).forEach((v, i) => {
              if (typeof v === "number" && Number.isFinite(v)) {
                cur.push(`${xPos(i).toFixed(1)},${yPos(v).toFixed(1)}`);
              } else if (cur.length) {
                segments.push(cur);
                cur = [];
              }
            });
            if (cur.length) segments.push(cur);
            return segments.map((pts, segIdx) => (
              <polyline
                key={`${sIdx}-${segIdx}`}
                fill="none"
                stroke={col}
                strokeWidth={s.width || 1.8}
                strokeDasharray={s.dashed ? "5 3" : undefined}
                points={pts.join(" ")}
              />
            ));
          })}
          {/* X labels */}
          {xLabels.length > 0 &&
            [0, 0.25, 0.5, 0.75, 1].map((f) => {
              const i = Math.min(xLabels.length - 1, Math.round(f * (xLabels.length - 1)));
              return (
                <text key={f} x={xPos(i)} y={height - 10} textAnchor="middle" fontSize="10" fill="var(--text-muted)">
                  {xLabels[i]}
                </text>
              );
            })}
          {/* Hover vertical cursor */}
          {hoverIdx !== null && (
            <line
              x1={xPos(hoverIdx)}
              x2={xPos(hoverIdx)}
              y1={pad.top}
              y2={height - pad.bottom}
              stroke="var(--text-muted)"
              strokeDasharray="2 2"
            />
          )}
          {yLabel && (
            <text x={12} y={pad.top + plotH / 2} transform={`rotate(-90 12 ${pad.top + plotH / 2})`} textAnchor="middle" fontSize="10" fill="var(--text-muted)">
              {yLabel}
            </text>
          )}
        </svg>
        <div style={{ display: "flex", gap: 12, flexWrap: "wrap", marginTop: 6, fontSize: 11.5, alignItems: "center" }}>
          {series.map((s, i) => (
            <span key={s.name} style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
              <span style={{ width: 12, height: 3, background: s.color || SERIES_COLORS[i % SERIES_COLORS.length], display: "inline-block" }} />
              <span>{s.name}</span>
              {hoverIdx !== null && s.data?.[hoverIdx] !== undefined && s.data?.[hoverIdx] !== null && (
                <strong className="mono">: {Number(s.data[hoverIdx]).toFixed(3)}</strong>
              )}
            </span>
          ))}
          {hoverIdx !== null && xLabels[hoverIdx] && (
            <span className="field-hint mono">[{xLabels[hoverIdx]}]</span>
          )}
        </div>
      </div>
    </div>
  );
}

export function MatrixHeatmapSvg({ matrix, title = "", minVal = null, maxVal = null, palette = "rdbu" }) {
  const [hover, setHover] = useState(null);
  const rows = matrix?.row_labels || [];
  const cols = matrix?.col_labels || [];
  const vals = matrix?.values || [];

  const { lo, hi } = useMemo(() => {
    const flat = vals.flat().filter((v) => typeof v === "number" && Number.isFinite(v));
    if (!flat.length) return { lo: -1, hi: 1 };
    return {
      lo: minVal !== null ? minVal : Math.min(...flat),
      hi: maxVal !== null ? maxVal : Math.max(...flat),
    };
  }, [vals, minVal, maxVal]);

  if (!rows.length || !cols.length) return <div className="field-hint">لا توجد مصفوفة للعرض.</div>;

  const colorFor = (v) => {
    if (v === null || v === undefined || !Number.isFinite(v)) return "var(--bg-surface-3)";
    const t = hi === lo ? 0.5 : Math.max(0, Math.min(1, (v - lo) / (hi - lo)));
    if (palette === "rdbu") {
      // Blue -> White -> Red
      if (t < 0.5) {
        const k = t * 2;
        return `rgb(${Math.round(35 + 210 * k)}, ${Math.round(90 + 155 * k)}, ${Math.round(210 + 35 * k)})`;
      }
      const k = (t - 0.5) * 2;
      return `rgb(${Math.round(245 - 25 * k)}, ${Math.round(245 - 180 * k)}, ${Math.round(245 - 190 * k)})`;
    }
    // Inferno-like
    return `rgb(${Math.round(20 + 235 * Math.pow(t, 0.7))}, ${Math.round(15 + 190 * Math.pow(t, 1.5))}, ${Math.round(60 + 120 * Math.sin(t * Math.PI))})`;
  };

  const compact = rows.length > 10 || cols.length > 12;

  return (
    <div className="viz-stage" style={{ alignItems: "stretch" }}>
      <div className="viz-stage-header">
        {title && <span className="viz-stage-title">{title}</span>}
        {hover && (
          <span className="mono field-hint" dir="ltr">
            {hover.r} × {hover.c}: {hover.v === null ? "NaN" : Number(hover.v).toFixed(3)}
          </span>
        )}
      </div>
      <div className="table-wrap" style={{ overflowX: "auto" }}>
        <table style={{ width: "auto", minWidth: "100%" }}>
          <thead>
            <tr>
              <th className="mono" style={{ fontSize: 11 }}>RX \ TX</th>
              {cols.map((c) => (
                <th key={c} className="mono" style={{ fontSize: compact ? 9.5 : 11, textAlign: "center", padding: compact ? "4px" : "7px 8px" }}>
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, ri) => (
              <tr key={r}>
                <th className="mono" style={{ fontSize: compact ? 9.5 : 11, padding: compact ? "4px 6px" : "7px 10px" }}>{r}</th>
                {cols.map((c, ci) => {
                  const v = vals[ri]?.[ci];
                  return (
                    <td
                      key={c}
                      onMouseEnter={() => setHover({ r, c, v })}
                      className="mono"
                      style={{
                        background: colorFor(v),
                        color: v === null ? "var(--text-muted)" : "#0f172a",
                        textAlign: "center",
                        fontSize: compact ? 9.5 : 11.5,
                        padding: compact ? "3px 4px" : "7px 8px",
                        fontWeight: 600,
                      }}
                    >
                      {v === null || v === undefined ? "—" : compact ? Number(v).toFixed(1) : Number(v).toFixed(2)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
