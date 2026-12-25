import React, { useEffect, useMemo, useRef, useState } from "react";
import { Activity, Link2, RotateCcw, SlidersHorizontal } from "lucide-react";
import { apiRequest } from "../../api/client";

export function parseWallClockMs(raw) {
  if (raw === null || raw === undefined) return null;
  const s = String(raw).trim();
  if (!s) return null;
  const m = s.match(/^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?/);
  if (!m) return null;
  const year = Number(m[1]);
  const month = Number(m[2]);
  const day = Number(m[3]);
  const hour = Number(m[4] || 0);
  const min = Number(m[5] || 0);
  const sec = Number(m[6] || 0);
  const ms = Date.UTC(year, month - 1, day, hour, min, sec);
  return Number.isFinite(ms) ? ms : null;
}

export function parsePeriodTimestampMs(raw, dayStr) {
  if (raw === null || raw === undefined) return null;
  const s = String(raw).trim();
  if (!s) return null;
  if (/^\d{1,2}:\d{2}(?::\d{2})?$/.test(s)) {
    const cleanDay = String(dayStr || "").trim();
    if (!/^\d{4}-\d{2}-\d{2}$/.test(cleanDay)) return null;
    const hms = s.length === 5 ? `${s}:00` : s;
    return parseWallClockMs(`${cleanDay} ${hms}`);
  }
  return parseWallClockMs(s);
}

function pad2(n) {
  return String(n).padStart(2, "0");
}

export function formatWallClockDate(ms) {
  const d = new Date(Math.round(ms / 1000) * 1000);
  return `${d.getUTCFullYear()}-${pad2(d.getUTCMonth() + 1)}-${pad2(d.getUTCDate())}`;
}

export function formatWallClockHMS(ms) {
  const d = new Date(Math.round(ms / 1000) * 1000);
  return `${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())}:${pad2(d.getUTCSeconds())}`;
}

export function formatWallClockDateTime(ms) {
  return `${formatWallClockDate(ms)} ${formatWallClockHMS(ms)}`;
}

function formatDurationBadge(ms) {
  const sec = Math.max(0, Math.round(ms / 1000));
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return m > 0 ? `${m}m ${s}s` : `${s}s`;
}

export function buildIntervalConfigPatch(pipelineId, bands) {
  if (pipelineId === "pipeline_a_v5") {
    return {
      reference_start: formatWallClockDateTime(bands.ref[0]),
      reference_end: formatWallClockDateTime(bands.ref[1]),
      analyze_start: formatWallClockDateTime(bands.analyze[0]),
      analyze_end: formatWallClockDateTime(bands.analyze[1]),
    };
  }
  const day = formatWallClockDate(bands.ref[0]);
  const fmtB = (ms) => (formatWallClockDate(ms) === day ? formatWallClockHMS(ms) : formatWallClockDateTime(ms));
  return {
    day,
    ref_start: fmtB(bands.ref[0]),
    ref_end: fmtB(bands.ref[1]),
    empty_start: fmtB(bands.empty[0]),
    empty_end: fmtB(bands.empty[1]),
    person_start: fmtB(bands.person[0]),
    person_end: fmtB(bands.person[1]),
  };
}

export function clampBandDrag({
  pipelineId,
  bands,
  bandKey,
  handle, // "start" | "end" | "move"
  targetMs,
  deltaMs = 0,
  initialBand = null,
  minMs,
  maxMs,
  minDurationMs = 1000,
  linkAdjacent = true,
}) {
  const snapSec = (ms) => Math.round(ms / 1000) * 1000;
  const next = structuredClone(bands);

  if (pipelineId === "pipeline_a_v5") {
    const cur = initialBand || next[bandKey];
    if (handle === "move") {
      const dur = cur[1] - cur[0];
      const lo = minMs;
      const hi = maxMs - dur;
      const s = Math.min(hi, Math.max(lo, snapSec(cur[0] + deltaMs)));
      next[bandKey] = [s, s + dur];
      return next;
    }
    if (handle === "start") {
      const s = Math.min(cur[1] - minDurationMs, Math.max(minMs, snapSec(targetMs)));
      next[bandKey] = [s, cur[1]];
      if (linkAdjacent && bandKey === "analyze" && Math.abs(bands.ref[1] - cur[0]) <= 1000) {
        if (s - next.ref[0] >= minDurationMs) next.ref = [next.ref[0], s];
      }
      return next;
    }
    const e = Math.max(cur[0] + minDurationMs, Math.min(maxMs, snapSec(targetMs)));
    next[bandKey] = [cur[0], e];
    if (linkAdjacent && bandKey === "ref" && Math.abs(bands.analyze[0] - cur[1]) <= 1000) {
      if (next.analyze[1] - e >= minDurationMs) next.analyze = [e, next.analyze[1]];
    }
    return next;
  }

  // Pipeline B: strictly ordered REF < EMPTY < PERSON
  const cur = initialBand || next[bandKey];
  if (handle === "move") {
    const dur = cur[1] - cur[0];
    let lo = minMs;
    let hi = maxMs - dur;
    if (bandKey === "ref") hi = Math.min(hi, next.empty[0] - dur);
    if (bandKey === "empty") {
      lo = Math.max(lo, next.ref[1]);
      hi = Math.min(hi, next.person[0] - dur);
    }
    if (bandKey === "person") lo = Math.max(lo, next.empty[1]);
    const s = Math.min(hi, Math.max(lo, snapSec(cur[0] + deltaMs)));
    next[bandKey] = [s, s + dur];
    return next;
  }

  if (bandKey === "ref") {
    if (handle === "start") {
      const s = Math.min(next.ref[1] - minDurationMs, Math.max(minMs, snapSec(targetMs)));
      next.ref = [s, next.ref[1]];
    } else {
      const maxEnd = linkAdjacent ? next.empty[1] - minDurationMs : next.empty[0];
      const e = Math.max(next.ref[0] + minDurationMs, Math.min(maxEnd, snapSec(targetMs)));
      const wasLinked = Math.abs(bands.ref[1] - bands.empty[0]) <= 1000;
      next.ref = [next.ref[0], e];
      if (linkAdjacent && (wasLinked || e > next.empty[0])) {
        next.empty = [e, Math.max(e + minDurationMs, next.empty[1])];
      }
    }
    return next;
  }

  if (bandKey === "empty") {
    if (handle === "start") {
      const minStart = linkAdjacent ? next.ref[0] + minDurationMs : next.ref[1];
      const s = Math.min(next.empty[1] - minDurationMs, Math.max(minStart, snapSec(targetMs)));
      const wasLinked = Math.abs(bands.ref[1] - bands.empty[0]) <= 1000;
      next.empty = [s, next.empty[1]];
      if (linkAdjacent && (wasLinked || s < next.ref[1])) {
        next.ref = [Math.min(next.ref[0], s - minDurationMs), s];
      }
    } else {
      const maxEnd = linkAdjacent ? next.person[1] - minDurationMs : next.person[0];
      const e = Math.max(next.empty[0] + minDurationMs, Math.min(maxEnd, snapSec(targetMs)));
      const wasLinked = Math.abs(bands.empty[1] - bands.person[0]) <= 1000;
      next.empty = [next.empty[0], e];
      if (linkAdjacent && (wasLinked || e > next.person[0])) {
        next.person = [e, Math.max(e + minDurationMs, next.person[1])];
      }
    }
    return next;
  }

  // bandKey === "person"
  if (handle === "start") {
    const minStart = linkAdjacent ? next.empty[0] + minDurationMs : next.empty[1];
    const s = Math.min(next.person[1] - minDurationMs, Math.max(minStart, snapSec(targetMs)));
    const wasLinked = Math.abs(bands.empty[1] - bands.person[0]) <= 1000;
    next.person = [s, next.person[1]];
    if (linkAdjacent && (wasLinked || s < next.empty[1])) {
      next.empty = [Math.min(next.empty[0], s - minDurationMs), s];
    }
  } else {
    const e = Math.max(next.person[0] + minDurationMs, Math.min(maxMs, snapSec(targetMs)));
    next.person = [next.person[0], e];
  }
  return next;
}

function buildDefaultBandsFromRange(pipelineId, t0, t1) {
  const span = Math.max(3000, t1 - t0);
  const snap = (ms) => Math.round(ms / 1000) * 1000;
  if (pipelineId === "pipeline_a_v5") {
    const split = snap(t0 + span * 0.5);
    return {
      ref: [t0, Math.max(t0 + 1000, split)],
      analyze: [Math.max(t0 + 1000, split), Math.max(t0 + 2000, t1)],
    };
  }
  const rEnd = Math.max(t0 + 1000, snap(t0 + span * 0.4));
  const eEnd = Math.max(rEnd + 1000, snap(t0 + span * 0.55));
  const pEnd = Math.max(eEnd + 1000, snap(t1));
  return {
    ref: [t0, rEnd],
    empty: [rEnd, eEnd],
    person: [eEnd, pEnd],
  };
}

function readConfigBands(pipelineId, config) {
  if (pipelineId === "pipeline_a_v5") {
    const rs = parseWallClockMs(config?.reference_start);
    const re = parseWallClockMs(config?.reference_end);
    const as = parseWallClockMs(config?.analyze_start);
    const ae = parseWallClockMs(config?.analyze_end);
    if (rs !== null && re !== null && as !== null && ae !== null && rs < re && as < ae) {
      return { ref: [rs, re], analyze: [as, ae] };
    }
    return null;
  }
  const day = config?.day;
  const rs = parsePeriodTimestampMs(config?.ref_start, day);
  const re = parsePeriodTimestampMs(config?.ref_end, day);
  const es = parsePeriodTimestampMs(config?.empty_start, day);
  const ee = parsePeriodTimestampMs(config?.empty_end, day);
  const ps = parsePeriodTimestampMs(config?.person_start, day);
  const pe = parsePeriodTimestampMs(config?.person_end, day);
  if (
    rs !== null && re !== null && es !== null && ee !== null && ps !== null && pe !== null &&
    rs < re && re <= es && es < ee && ee <= ps && ps < pe
  ) {
    return { ref: [rs, re], empty: [es, ee], person: [ps, pe] };
  }
  return null;
}

const BAND_META = {
  ref: { label: "REF · المرجع", short: "REF", color: "#0284c7", fill: "rgba(2, 132, 199, 0.20)" },
  empty: { label: "EMPTY · الفراغ", short: "EMPTY", color: "#d97706", fill: "rgba(217, 119, 6, 0.22)" },
  person: { label: "PERSON · الأشخاص", short: "PERSON", color: "#16a34a", fill: "rgba(22, 163, 74, 0.20)" },
  analyze: { label: "ANALYZE · التحليل", short: "ANALYZE", color: "#16a34a", fill: "rgba(22, 163, 74, 0.20)" },
};

export function SignalTimelineSelector({
  experiment = null,
  selectedFiles = [],
  pipelineId = "pipeline_b_comprehensive",
  config = {},
  onCommitIntervals,
}) {
  const [preview, setPreview] = useState(null);
  const [loading, setLoading] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const [linkAdjacent, setLinkAdjacent] = useState(true);
  const [dragState, setDragState] = useState(null);
  const [hoverInfo, setHoverInfo] = useState(null);

  const svgRef = useRef(null);
  const fetchSeqRef = useRef(0);
  const dragBandsRef = useRef(null);

  const expId = experiment?.experiment_id || "";
  const tz = config?.tz || "Etc/GMT-3";
  const selectedFilesKey = useMemo(() => (selectedFiles || []).join("|"), [selectedFiles]);

  useEffect(() => {
    if (!expId) {
      setPreview(null);
      setPreviewError("");
      return undefined;
    }
    const seq = ++fetchSeqRef.current;
    const controller = new AbortController();
    setLoading(true);
    setPreviewError("");

    const params = new URLSearchParams();
    params.set("tz", tz);
    params.set("max_points", "220");
    for (const fp of selectedFiles || []) {
      if (fp) params.append("file_path", fp);
    }

    apiRequest(`/api/processing/experiments/${encodeURIComponent(expId)}/signal-preview?${params.toString()}`, {
      signal: controller.signal,
    })
      .then((res) => {
        if (controller.signal.aborted || fetchSeqRef.current !== seq) return;
        if (res && Array.isArray(res.points)) {
          setPreview(res);
        } else {
          setPreview(null);
        }
      })
      .catch((err) => {
        if (controller.signal.aborted || err?.name === "AbortError" || fetchSeqRef.current !== seq) return;
        setPreview(null);
        setPreviewError(err?.message || "تعذّر تحميل معاينة منحنى الإشارة.");
      })
      .finally(() => {
        if (!controller.signal.aborted && fetchSeqRef.current === seq) {
          setLoading(false);
        }
      });

    return () => controller.abort();
  }, [expId, tz, selectedFilesKey]);

  const parsedPoints = useMemo(() => {
    const rawPts = preview?.points || [];
    return rawPts
      .map((pt) => {
        const ms = parseWallClockMs(pt.t) ?? pt.epoch_ms;
        return ms !== null ? { ...pt, wallMs: ms } : null;
      })
      .filter(Boolean);
  }, [preview]);

  const dataBounds = useMemo(() => {
    const pMin = parseWallClockMs(preview?.time_min_local) ?? parseWallClockMs(experiment?.time_min_local);
    const pMax = parseWallClockMs(preview?.time_max_local) ?? parseWallClockMs(experiment?.time_max_local);
    if (pMin !== null && pMax !== null && pMax > pMin) {
      return { minMs: pMin, maxMs: pMax + 1000 };
    }
    if (parsedPoints.length >= 2) {
      const first = parsedPoints[0].wallMs;
      const last = parsedPoints[parsedPoints.length - 1].wallMs;
      if (last > first) return { minMs: first, maxMs: last + 1000 };
    }
    return null;
  }, [preview, experiment, parsedPoints]);

  const configBands = useMemo(() => readConfigBands(pipelineId, config), [pipelineId, config]);

  const viewBounds = useMemo(() => {
    const allTimes = [];
    if (dataBounds) {
      allTimes.push(dataBounds.minMs, dataBounds.maxMs);
    }
    if (configBands) {
      for (const pair of Object.values(configBands)) {
        allTimes.push(pair[0], pair[1]);
      }
    }
    if (allTimes.length < 2) return null;
    const lo = Math.min(...allTimes);
    const hi = Math.max(...allTimes);
    return { minMs: lo, maxMs: Math.max(lo + 3000, hi) };
  }, [dataBounds, configBands]);

  const effectiveBands = useMemo(() => {
    if (dragState?.bands) return dragState.bands;
    if (configBands) return configBands;
    if (dataBounds) return buildDefaultBandsFromRange(pipelineId, dataBounds.minMs, dataBounds.maxMs);
    return null;
  }, [dragState, configBands, dataBounds, pipelineId]);

  const rssiBounds = useMemo(() => {
    const vals = [];
    for (const pt of parsedPoints) {
      if (typeof pt.mean_rssi === "number" && Number.isFinite(pt.mean_rssi)) vals.push(pt.mean_rssi);
      if (typeof pt.min_rssi === "number" && Number.isFinite(pt.min_rssi)) vals.push(pt.min_rssi);
      if (typeof pt.max_rssi === "number" && Number.isFinite(pt.max_rssi)) vals.push(pt.max_rssi);
    }
    if (vals.length === 0) return { lo: -95, hi: -30 };
    let lo = Math.min(...vals);
    let hi = Math.max(...vals);
    if (hi - lo < 4) {
      lo -= 3;
      hi += 3;
    }
    const padSpan = (hi - lo) * 0.1;
    return { lo: lo - padSpan, hi: hi + padSpan };
  }, [parsedPoints]);

  const width = 760;
  const height = 225;
  const pad = { top: 26, right: 18, bottom: 32, left: 52 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const clientXToWallMs = (clientX) => {
    const svg = svgRef.current;
    if (!svg || !viewBounds) return null;
    const rect = svg.getBoundingClientRect();
    if (!rect || rect.width <= 0) return null;
    const svgX = ((clientX - rect.left) / rect.width) * width;
    const frac = Math.min(1, Math.max(0, (svgX - pad.left) / plotW));
    return viewBounds.minMs + frac * (viewBounds.maxMs - viewBounds.minMs);
  };

  useEffect(() => {
    if (!dragState || !viewBounds) return undefined;
    const onMove = (e) => {
      const pointerMs = clientXToWallMs(e.clientX);
      if (pointerMs === null) return;
      const nextBands = clampBandDrag({
        pipelineId,
        bands: dragState.initialBands,
        bandKey: dragState.bandKey,
        handle: dragState.handle,
        targetMs: pointerMs,
        deltaMs: pointerMs - dragState.startPointerMs,
        initialBand: dragState.initialBands[dragState.bandKey],
        minMs: viewBounds.minMs,
        maxMs: viewBounds.maxMs,
        minDurationMs: 1000,
        linkAdjacent,
      });
      dragBandsRef.current = nextBands;
      setDragState((prev) => (prev ? { ...prev, bands: nextBands } : null));
    };
    const onUp = () => {
      const finalBands = dragBandsRef.current || dragState.bands;
      setDragState(null);
      dragBandsRef.current = null;
      if (finalBands && typeof onCommitIntervals === "function") {
        onCommitIntervals(buildIntervalConfigPatch(pipelineId, finalBands));
      }
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
  }, [dragState?.bandKey, dragState?.handle, dragState?.startPointerMs, pipelineId, viewBounds, linkAdjacent, onCommitIntervals]);

  if (!experiment) {
    return null;
  }

  if (!viewBounds || !effectiveBands) {
    return (
      <div className="section-block" style={{ gap: 6 }}>
        <div className="section-title">
          <Activity size={14} /> المحدد البصري للفترات الزمنية على منحنى RSSI
        </div>
        <div className="field-hint">
          {loading
            ? "جاري قراءة الطوابع الزمنية وإشارة RSSI للتجربة..."
            : previewError || "لا تتوفر طوابع زمنية كافية لعرض المحدد البصري على منحنى RSSI."}
        </div>
      </div>
    );
  }

  const timeSpan = Math.max(1000, viewBounds.maxMs - viewBounds.minMs);
  const xForMs = (ms) => pad.left + ((ms - viewBounds.minMs) / timeSpan) * plotW;
  const yForRssi = (val) => pad.top + ((rssiBounds.hi - val) / Math.max(1e-6, rssiBounds.hi - rssiBounds.lo)) * plotH;

  const meanSegments = [];
  let curSeg = [];
  for (const pt of parsedPoints) {
    if (typeof pt.mean_rssi === "number" && Number.isFinite(pt.mean_rssi)) {
      curSeg.push(`${xForMs(pt.wallMs).toFixed(1)},${yForRssi(pt.mean_rssi).toFixed(1)}`);
    } else if (curSeg.length > 0) {
      meanSegments.push(curSeg);
      curSeg = [];
    }
  }
  if (curSeg.length > 0) meanSegments.push(curSeg);

  const envelopePolygon = (() => {
    const valid = parsedPoints.filter(
      (pt) => typeof pt.min_rssi === "number" && typeof pt.max_rssi === "number" && Number.isFinite(pt.min_rssi) && Number.isFinite(pt.max_rssi)
    );
    if (valid.length < 2) return "";
    const topPts = valid.map((pt) => `${xForMs(pt.wallMs).toFixed(1)},${yForRssi(pt.max_rssi).toFixed(1)}`);
    const botPts = [...valid].reverse().map((pt) => `${xForMs(pt.wallMs).toFixed(1)},${yForRssi(pt.min_rssi).toFixed(1)}`);
    return [...topPts, ...botPts].join(" ");
  })();

  const bandOrder = pipelineId === "pipeline_a_v5" ? ["ref", "analyze"] : ["ref", "empty", "person"];
  const minWindowSec = pipelineId === "pipeline_b_comprehensive" ? Number(config?.window_seconds || 0) : 0;

  const startBandDrag = (e, bandKey, handle) => {
    e.preventDefault?.();
    e.stopPropagation?.();
    const pointerMs = clientXToWallMs(e.clientX);
    if (pointerMs === null) return;
    dragBandsRef.current = effectiveBands;
    setDragState({
      bandKey,
      handle,
      startPointerMs: pointerMs,
      initialBands: structuredClone(effectiveBands),
      bands: structuredClone(effectiveBands),
    });
  };

  const handleEvenSplit = () => {
    if (!dataBounds || typeof onCommitIntervals !== "function") return;
    const autoBands = buildDefaultBandsFromRange(pipelineId, dataBounds.minMs, dataBounds.maxMs);
    onCommitIntervals(buildIntervalConfigPatch(pipelineId, autoBands));
  };

  return (
    <div className="viz-stage" style={{ alignItems: "stretch", gap: 10 }}>
      <div className="viz-stage-header">
        <div>
          <div className="viz-stage-title" style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <SlidersHorizontal size={14} /> المحدد البصري للفترات الزمنية على منحنى RSSI
          </div>
          <div className="field-hint">
            اسحب النطاقات الملونة أو مقابضها الجانبية لتحديد الفترات بدقة دون تعديل ملفات البيانات الأصلية
          </div>
        </div>
        <div className="row-actions">
          <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12, cursor: "pointer" }}>
            <input
              type="checkbox"
              checked={linkAdjacent}
              onChange={(e) => setLinkAdjacent(e.target.checked)}
            />
            <Link2 size={13} />
            <span>ربط الحدود المتصلة</span>
          </label>
          {dataBounds && (
            <button type="button" className="btn btn-sm" onClick={handleEvenSplit}>
              <RotateCcw size={12} /> توزيع على النطاق الفعلي
            </button>
          )}
        </div>
      </div>

      {previewError && <div className="alert alert-warning">{previewError}</div>}

      <div dir="ltr" style={{ position: "relative", width: "100%", overflowX: "auto" }}>
        <svg
          ref={svgRef}
          role="img"
          aria-label="منحنى RSSI التفاعلي لتحديد الفترات"
          viewBox={`0 0 ${width} ${height}`}
          style={{
            width: "100%",
            height: "auto",
            minWidth: 500,
            display: "block",
            background: "var(--viz-schematic-bg)",
            borderRadius: 8,
            border: "1px solid var(--border-color)",
            fontFamily: "var(--font-mono)",
            userSelect: "none",
            touchAction: "none",
          }}
          onPointerMove={(e) => {
            const ms = clientXToWallMs(e.clientX);
            if (ms === null || parsedPoints.length === 0) return;
            let closest = parsedPoints[0];
            let bestDist = Math.abs(parsedPoints[0].wallMs - ms);
            for (const pt of parsedPoints) {
              const dist = Math.abs(pt.wallMs - ms);
              if (dist < bestDist) {
                bestDist = dist;
                closest = pt;
              }
            }
            setHoverInfo(closest);
          }}
          onPointerLeave={() => setHoverInfo(null)}
        >
          {/* Horizontal grid & Y axis ticks */}
          {[0, 0.25, 0.5, 0.75, 1].map((f) => {
            const val = rssiBounds.lo + f * (rssiBounds.hi - rssiBounds.lo);
            const y = yForRssi(val);
            return (
              <g key={f}>
                <line x1={pad.left} x2={width - pad.right} y1={y} y2={y} stroke="var(--border-color)" strokeDasharray="3 3" />
                <text x={pad.left - 6} y={y + 4} textAnchor="end" fontSize="10" fill="var(--text-muted)">
                  {val.toFixed(0)}
                </text>
              </g>
            );
          })}

          {/* RSSI min..max envelope & downsampled mean RSSI polyline */}
          {envelopePolygon && (
            <polygon points={envelopePolygon} fill="rgba(37, 99, 235, 0.12)" stroke="none" />
          )}
          {meanSegments.map((pts, idx) => (
            <polyline
              key={idx}
              fill="none"
              stroke="var(--accent)"
              strokeWidth="1.9"
              points={pts.join(" ")}
            />
          ))}

          {/* Interactive draggable / resizable interval bands */}
          {bandOrder.map((key) => {
            const meta = BAND_META[key];
            const pair = effectiveBands[key];
            if (!pair) return null;
            const x1 = xForMs(pair[0]);
            const x2 = xForMs(pair[1]);
            const bw = Math.max(4, x2 - x1);
            return (
              <g key={key} data-band={key}>
                <rect
                  x={x1}
                  y={pad.top}
                  width={bw}
                  height={plotH}
                  fill={meta.fill}
                  stroke={meta.color}
                  strokeWidth="1.4"
                  style={{ cursor: "grab" }}
                  onPointerDown={(e) => startBandDrag(e, key, "move")}
                />
                <text
                  x={x1 + bw / 2}
                  y={pad.top - 7}
                  textAnchor="middle"
                  fontSize="10.5"
                  fontWeight="700"
                  fill={meta.color}
                >
                  {meta.short}
                </text>
                {/* Start handle */}
                <rect
                  data-handle={`${key}-start`}
                  x={x1 - 4}
                  y={pad.top}
                  width={8}
                  height={plotH}
                  rx={2}
                  fill={meta.color}
                  fillOpacity="0.85"
                  style={{ cursor: "ew-resize" }}
                  onPointerDown={(e) => startBandDrag(e, key, "start")}
                />
                {/* End handle */}
                <rect
                  data-handle={`${key}-end`}
                  x={x2 - 4}
                  y={pad.top}
                  width={8}
                  height={plotH}
                  rx={2}
                  fill={meta.color}
                  fillOpacity="0.85"
                  style={{ cursor: "ew-resize" }}
                  onPointerDown={(e) => startBandDrag(e, key, "end")}
                />
              </g>
            );
          })}

          {/* X-axis timestamps */}
          {[0, 0.25, 0.5, 0.75, 1].map((f) => {
            const ms = viewBounds.minMs + f * timeSpan;
            const x = xForMs(ms);
            return (
              <text key={f} x={x} y={height - 10} textAnchor="middle" fontSize="10" fill="var(--text-muted)">
                {formatWallClockHMS(ms)}
              </text>
            );
          })}

          <text x={14} y={pad.top + plotH / 2} transform={`rotate(-90 14 ${pad.top + plotH / 2})`} textAnchor="middle" fontSize="10" fill="var(--text-muted)">
            RSSI (dBm)
          </text>
        </svg>
      </div>

      {/* Live interval summary & window duration guard */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", justifyContent: "space-between" }}>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
          {bandOrder.map((key) => {
            const meta = BAND_META[key];
            const pair = effectiveBands[key];
            const durS = (pair[1] - pair[0]) / 1000;
            const tooShort = minWindowSec > 0 && durS < minWindowSec;
            return (
              <div
                key={key}
                className="badge badge-neutral"
                style={{
                  borderColor: tooShort ? "var(--danger)" : meta.color,
                  gap: 6,
                }}
              >
                <span style={{ width: 8, height: 8, borderRadius: 2, background: meta.color, display: "inline-block" }} />
                <span>{meta.short}:</span>
                <span className="mono" dir="ltr">
                  {formatWallClockHMS(pair[0])} → {formatWallClockHMS(pair[1])}
                </span>
                <span className="mono field-hint" dir="ltr">({formatDurationBadge(pair[1] - pair[0])})</span>
                {tooShort && <span style={{ color: "var(--danger)" }}>أقصر من النافذة {minWindowSec}s</span>}
              </div>
            );
          })}
        </div>
        <div className="mono field-hint" dir="ltr" style={{ fontSize: 11.5 }}>
          {hoverInfo
            ? `${hoverInfo.hms} · mean=${hoverInfo.mean_rssi ?? "—"} dBm · n=${hoverInfo.count}`
            : preview?.total_rows
              ? `${preview.total_rows} rows · step=${preview.bucket_seconds}s`
              : loading
                ? "جاري تحميل إشارة RSSI..."
                : "نطاق الوقت الجاهز"}
        </div>
      </div>
    </div>
  );
}
