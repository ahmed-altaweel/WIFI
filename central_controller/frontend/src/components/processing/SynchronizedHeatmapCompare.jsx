import React, { useEffect, useMemo, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Pause, Play, RotateCcw } from "lucide-react";
import { apiRequest } from "../../api/client";
import { translateMethodName } from "../../utils/arTranslator";
import { AlertBanner } from "../AlertBanner";
import { LoadingState } from "../LoadingState";
import { HeatmapCanvas } from "./HeatmapCanvas";

export function extractHighlightLinks(winSources = [], linkNames = []) {
  const out = [];
  for (const s of winSources) {
    const ids = Array.isArray(s.Links) ? s.Links : [];
    for (const id of ids) {
      const nm = linkNames[id];
      if (!nm) continue;
      const [rx, tx] = nm.split("-");
      out.push({ rx, tx });
    }
  }
  return out;
}

export function useSettledPlayback({ playing, loadingPair, visibleIndices, setWinIdx, playDelayMs }) {
  useEffect(() => {
    if (!playing || loadingPair || !visibleIndices || visibleIndices.length <= 1) return;
    const timer = setTimeout(() => {
      setWinIdx((cur) => {
        const pos = visibleIndices.indexOf(cur);
        if (pos < 0 || pos >= visibleIndices.length - 1) return visibleIndices[0];
        return visibleIndices[pos + 1];
      });
    }, playDelayMs);
    return () => clearTimeout(timer);
  }, [playing, loadingPair, visibleIndices, setWinIdx, playDelayMs]);
}

export function useSynchronizedHeatmapPair({
  activeIdx,
  totalFrames,
  sideA,
  sideB,
  resetKey,
}) {
  const [heatmapA, setHeatmapA] = useState(null);
  const [heatmapB, setHeatmapB] = useState(null);
  const [errorA, setErrorA] = useState("");
  const [errorB, setErrorB] = useState("");
  const [loadingPair, setLoadingPair] = useState(false);
  const fetchSeqRef = useRef(0);

  useEffect(() => {
    fetchSeqRef.current += 1;
    setHeatmapA(null);
    setHeatmapB(null);
    setErrorA("");
    setErrorB("");
    setLoadingPair(false);
  }, [resetKey]);

  const aEnabled = Boolean(sideA?.enabled && sideA?.url);
  const bEnabled = Boolean(sideB?.enabled && sideB?.url);
  const aUrl = sideA?.url || "";
  const bUrl = sideB?.url || "";
  const aLabel = sideA?.label || "A";
  const bLabel = sideB?.label || "B";

  useEffect(() => {
    if (totalFrames === 0) return;
    if (!aEnabled && !bEnabled) {
      setLoadingPair(false);
      if (!aEnabled) setHeatmapA(null);
      if (!bEnabled) setHeatmapB(null);
      return;
    }

    const reqSeq = ++fetchSeqRef.current;
    const controller = new AbortController();
    setLoadingPair(true);
    setErrorA("");
    setErrorB("");
    if (!aEnabled) setHeatmapA(null);
    if (!bEnabled) setHeatmapB(null);

    const fetchSide = async (enabled, url, label, setMap, setErr) => {
      if (!enabled || !url) return;
      try {
        const res = await apiRequest(url, { signal: controller.signal });
        if (controller.signal.aborted || fetchSeqRef.current !== reqSeq) return;
        setMap(res);
      } catch (err) {
        if (controller.signal.aborted || err?.name === "AbortError" || fetchSeqRef.current !== reqSeq) return;
        setMap(null);
        setErr(err?.message || `تعذّر تحميل خريطة ${label} لهذه النافذة.`);
      }
    };

    Promise.allSettled([
      fetchSide(aEnabled, aUrl, aLabel, setHeatmapA, setErrorA),
      fetchSide(bEnabled, bUrl, bLabel, setHeatmapB, setErrorB),
    ]).finally(() => {
      if (!controller.signal.aborted && fetchSeqRef.current === reqSeq) {
        setLoadingPair(false);
      }
    });

    return () => controller.abort();
  }, [activeIdx, totalFrames, aEnabled, bEnabled, aUrl, bUrl, aLabel, bLabel, resetKey]);

  return { heatmapA, heatmapB, errorA, errorB, loadingPair };
}

export function SynchronizedPlaybackControls({
  visibleIndices = [],
  activeIdx = 0,
  maxLen = 0,
  playing = false,
  playDelayMs = 500,
  onTogglePlay,
  onReset,
  onSelectIndex,
  onChangeSpeed,
  showFilterSources = false,
  onlyWithSources = false,
  onToggleOnlyWithSources = null,
  sliderAriaLabel = "مؤشر النافذة الزمنية المتزامن",
  speedAriaLabel = "سرعة التشغيل المتزامن",
}) {
  if (maxLen <= 0) return null;
  const posInVisible = visibleIndices.indexOf(activeIdx);

  return (
    <>
      <div className="viz-controls" style={{ justifyContent: "space-between" }}>
        <div className="row-actions">
          <button
            type="button"
            className="btn btn-sm btn-primary"
            disabled={visibleIndices.length <= 1}
            onClick={onTogglePlay}
          >
            {playing ? <Pause size={13} /> : <Play size={13} />}
            {playing ? "إيقاف التشغيل" : "تشغيل متزامن"}
          </button>
          <button
            type="button"
            className="btn btn-sm"
            title="العودة للنافذة الأولى"
            aria-label="العودة للنافذة الأولى"
            disabled={visibleIndices.length === 0}
            onClick={onReset}
          >
            <RotateCcw size={13} />
          </button>
          <button
            type="button"
            className="btn btn-sm"
            disabled={!visibleIndices.length || posInVisible <= 0}
            onClick={() => {
              if (posInVisible > 0) onSelectIndex(visibleIndices[posInVisible - 1]);
            }}
          >
            <ChevronRight size={13} /> السابقة
          </button>
          <button
            type="button"
            className="btn btn-sm"
            disabled={!visibleIndices.length || posInVisible < 0 || posInVisible >= visibleIndices.length - 1}
            onClick={() => {
              if (posInVisible >= 0 && posInVisible < visibleIndices.length - 1) {
                onSelectIndex(visibleIndices[posInVisible + 1]);
              }
            }}
          >
            التالية <ChevronLeft size={13} />
          </button>
        </div>

        <div className="row-actions">
          {showFilterSources && typeof onToggleOnlyWithSources === "function" && (
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12, cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={onlyWithSources}
                onChange={(e) => onToggleOnlyWithSources(e.target.checked)}
              />
              <span>نوافذ بها مصادر فقط</span>
            </label>
          )}
          <select
            className="select"
            style={{ width: "auto", padding: "4px 8px", fontSize: 12 }}
            aria-label={speedAriaLabel}
            value={playDelayMs}
            onChange={(e) => onChangeSpeed(Number(e.target.value))}
          >
            <option value={900}>سرعة بطيئة</option>
            <option value={500}>سرعة متوسطة</option>
            <option value={280}>سرعة عالية</option>
          </select>
        </div>
      </div>

      {maxLen > 1 && (
        <input
          type="range"
          aria-label={sliderAriaLabel}
          min={0}
          max={maxLen - 1}
          value={activeIdx}
          onChange={(e) => onSelectIndex(Number(e.target.value))}
        />
      )}
    </>
  );
}

export function SynchronizedHeatmapCard({
  title,
  subtitle = "",
  methodLabel = "",
  threshold = null,
  room = null,
  devices = null,
  heatmap = null,
  vmax = null,
  activeIdx = 0,
  totalFrames = 0,
  countsRow = null,
  sourcesRows = [],
  linkNames = [],
  people = null,
  trails = null,
  rawCandidates = null,
  frameStamp = "",
  loading = false,
  loadingLabel = "جاري تحميل بيانات...",
  frameError = "",
  stageError = "",
  outOfBoundsMessage = "",
  emptySourcesMessage = "",
  headerExtra = null,
  height = 360,
}) {
  const outOfBounds = totalFrames > 0 && activeIdx >= totalFrames;

  const winSources = useMemo(() => {
    if (Array.isArray(rawCandidates)) {
      return rawCandidates.map((c, idx) => ({
        x: c[0],
        y: c[1],
        label: `c${idx + 1}`,
        color: "rgba(255,255,255,0.45)",
      }));
    }
    if (!countsRow) return [];
    return (sourcesRows || []).filter((s) => s.Start === countsRow.Start);
  }, [rawCandidates, sourcesRows, countsRow]);

  const highlightLinks = useMemo(
    () => (Array.isArray(rawCandidates) ? [] : extractHighlightLinks(winSources, linkNames)),
    [rawCandidates, winSources, linkNames]
  );

  const resolvedDevices = devices || room?.devices || {};
  const resolvedStamp = frameStamp || String(countsRow?.Start || "").slice(0, 19);
  const displayMethod = methodLabel ? translateMethodName(methodLabel) : "";

  return (
    <div className="section-block" style={{ minWidth: 0 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <h4 className="section-title">{title || displayMethod}</h4>
          {subtitle && <span className="badge badge-neutral mono" dir="ltr">{subtitle}</span>}
          {threshold !== null && threshold !== undefined && (
            <span className="badge badge-neutral mono" dir="ltr">
              thr={Number(threshold).toFixed(4)}
            </span>
          )}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
          {headerExtra}
          {countsRow && (
            <span className="badge badge-info mono" dir="ltr">
              مصادر: {countsRow.Sources ?? 0}
            </span>
          )}
          {Array.isArray(people) && (
            <span className="badge badge-info mono" dir="ltr">
              أشخاص: {people.length}
            </span>
          )}
          {heatmap?.max_val !== undefined && heatmap?.max_val !== null && (
            <span className="badge badge-neutral mono" dir="ltr">
              max={Number(heatmap.max_val).toFixed(3)}
            </span>
          )}
        </div>
      </div>

      {stageError ? (
        <AlertBanner type="warning">{stageError}</AlertBanner>
      ) : totalFrames === 0 && !room ? (
        <LoadingState compact label={loadingLabel} />
      ) : outOfBounds ? (
        <AlertBanner type="warning">
          {outOfBoundsMessage ||
            `النافذة #${activeIdx + 1} غير متاحة لطريقة ${methodLabel || title} (إجمالي النوافذ: ${totalFrames}).`}
        </AlertBanner>
      ) : (
        <>
          {frameError && <AlertBanner type="warning">{frameError}</AlertBanner>}
          {loading && !heatmap && <LoadingState compact label="جاري تحميل الإطار..." />}
          <HeatmapCanvas
            roomLength={room?.length}
            roomWidth={room?.width}
            cellSize={room?.cell_size || 1}
            devices={resolvedDevices}
            heatmap={heatmap?.values}
            vmax={vmax !== null && vmax !== undefined ? vmax : heatmap?.max_val}
            showColorScale={true}
            colorScaleLabel={displayMethod ? `مقياس ${displayMethod}` : "مقياس الشدة"}
            sources={winSources}
            people={Array.isArray(people) ? people : undefined}
            trails={trails || undefined}
            highlightLinks={highlightLinks}
            title={`${title || displayMethod}${resolvedStamp ? ` — ${resolvedStamp}` : ""}`}
            height={height}
          />
          {Array.isArray(people) ? (
            people.length > 0 ? (
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                {people.map((p, idx) => (
                  <span key={idx} className="badge badge-neutral mono" dir="ltr">
                    P{p.person}: ({Number(p.x).toFixed(2)}, {Number(p.y).toFixed(2)}){p.held ? " · HOLD" : ""}
                  </span>
                ))}
              </div>
            ) : (
              <div className="field-hint">لا يوجد أشخاص مرصودون في هذا الإطار.</div>
            )
          ) : winSources.length > 0 ? (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
              {winSources.map((s, idx) => (
                <span key={idx} className="badge badge-neutral mono" dir="ltr">
                  S{s.Rank ?? idx + 1}: ({Number(s.X).toFixed(2)}, {Number(s.Y).toFixed(2)}) · {Number(s.Score).toFixed(3)}
                </span>
              ))}
            </div>
          ) : (
            <div className="field-hint">
              {emptySourcesMessage || `لا توجد مصادر مكتشفة في هذه النافذة لطريقة ${methodLabel || title}.`}
            </div>
          )}
        </>
      )}
    </div>
  );
}
