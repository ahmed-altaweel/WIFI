import React, { useEffect, useMemo, useState } from "react";
import { CheckCircle2, ChevronLeft, ChevronRight, Columns, Pause, Play, RotateCcw } from "lucide-react";
import { apiRequest } from "../../api/client";
import { translateBackendMessage, translateFactKey, translateMethodName, translateStageName } from "../../utils/arTranslator";
import { AuthorizedMedia } from "./AuthorizedMedia";
import { DataTable } from "./DataTable";
import { HeatmapCanvas } from "./HeatmapCanvas";
import { LineChartSvg, MatrixHeatmapSvg } from "./LineChartSvg";
import { SonarCanvas } from "./SonarCanvas";
import {
  extractHighlightLinks,
  SynchronizedHeatmapCard,
  SynchronizedPlaybackControls,
  useSettledPlayback,
  useSynchronizedHeatmapPair,
} from "./SynchronizedHeatmapCompare";

export const PIPELINE_B_STAGE_GROUPS = [
  {
    id: "data",
    label: "البيانات",
    stageIds: ["load_data", "raw_analysis", "preprocessing"],
  },
  {
    id: "analysis",
    label: "التحليل",
    stageIds: [
      "signal_analysis",
      "link_quality_analysis",
      "window_analysis",
      "reference_analysis",
      "detection_analysis",
      "diagnostics",
      "pca",
      "nmf",
    ],
  },
  {
    id: "localization",
    label: "التوطين",
    stageIds: [
      "original_localization",
      "improved_localization",
      "localization_comparison",
      "parameter_sweep",
      "spatial_analysis",
      "export_windows",
    ],
  },
  {
    id: "tracking",
    label: "التتبع",
    stageIds: ["offline_tracking", "live_tracking", "sonar_visualization"],
  },
  {
    id: "report",
    label: "التقرير",
    stageIds: ["final_report"],
  },
];

export function getStageGroupId(stageId) {
  for (const grp of PIPELINE_B_STAGE_GROUPS) {
    if (grp.stageIds.includes(stageId)) return grp.id;
  }
  return "report";
}

export function groupPipelineBStages(stages = []) {
  const byId = new Map();
  for (const grp of PIPELINE_B_STAGE_GROUPS) {
    byId.set(grp.id, { ...grp, stages: [] });
  }
  for (const st of stages || []) {
    const gid = getStageGroupId(st.stage_id);
    byId.get(gid).stages.push(st);
  }
  return PIPELINE_B_STAGE_GROUPS.map((g) => byId.get(g.id)).filter((g) => g.stages.length > 0);
}

export function PipelineBStageSelector({ stages = [], activeStageId = "", onSelectStage }) {
  const groups = useMemo(() => groupPipelineBStages(stages), [stages]);
  const activeGroupFromStage = useMemo(() => getStageGroupId(activeStageId), [activeStageId]);
  const [selectedGroupId, setSelectedGroupId] = useState(activeGroupFromStage);

  useEffect(() => {
    if (activeStageId) {
      setSelectedGroupId(getStageGroupId(activeStageId));
    }
  }, [activeStageId]);

  const activeGroup = groups.find((g) => g.id === selectedGroupId) || groups[0] || null;
  if (!activeGroup) return null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <div className="stage-group-tabs" role="tablist" aria-label="مجموعات مراحل المعالجة">
        {groups.map((grp) => {
          const isCurrentGroup = grp.id === activeGroup.id;
          const completedCnt = grp.stages.filter((s) => s.status === "Completed").length;
          const hasFailed = grp.stages.some((s) => s.status === "Failed");
          const hasRunning = grp.stages.some((s) => s.status === "Running");
          return (
            <button
              key={grp.id}
              type="button"
              role="tab"
              aria-selected={isCurrentGroup}
              className={`pill-tab ${isCurrentGroup ? "active" : ""}`}
              style={{
                borderColor: hasFailed && !isCurrentGroup ? "var(--danger)" : undefined,
              }}
              onClick={() => {
                setSelectedGroupId(grp.id);
                if (!grp.stages.some((s) => s.stage_id === activeStageId)) {
                  const target =
                    grp.stages.find((s) => s.status === "Completed") ||
                    grp.stages.find((s) => s.status !== "Pending") ||
                    grp.stages[0];
                  if (target && typeof onSelectStage === "function") {
                    onSelectStage(target.stage_id);
                  }
                }
              }}
            >
              {hasRunning && <span className="status-dot pulse" aria-hidden="true" />}
              <span>{grp.label}</span>
              <span
                className="mono"
                dir="ltr"
                style={{
                  fontSize: 10.5,
                  opacity: 0.9,
                  padding: "0 5px",
                  borderRadius: 999,
                  background: isCurrentGroup ? "rgba(255,255,255,0.22)" : "var(--bg-surface-2)",
                }}
              >
                {completedCnt}/{grp.stages.length}
              </span>
            </button>
          );
        })}
      </div>

      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        {activeGroup.stages.map((st) => {
          const active = st.stage_id === activeStageId;
          const stageLabel = translateStageName(st.stage_id, st.stage_name);
          return (
            <button
              key={st.stage_id}
              type="button"
              onClick={() => onSelectStage?.(st.stage_id)}
              className={`btn btn-sm ${active ? "btn-primary" : ""}`}
              style={{
                opacity: st.status === "Skipped" ? 0.65 : 1,
                borderColor:
                  st.status === "Failed"
                    ? "var(--danger)"
                    : st.status === "Completed" && !active
                      ? "var(--success)"
                      : undefined,
              }}
              title={st.reason ? translateBackendMessage(st.reason) : stageLabel}
            >
              <span className="mono" dir="ltr">{st.stage_order}.</span>
              <span>{stageLabel}</span>
              {st.status === "Completed" && <CheckCircle2 size={12} />}
            </button>
          );
        })}
      </div>
    </div>
  );
}

function SideBySideComparisonViewer({ runId, initialMethodData = null }) {
  const [origStage, setOrigStage] = useState(() =>
    initialMethodData?.method === "Original" ? { status: "Completed", data: initialMethodData } : null
  );
  const [imprStage, setImprStage] = useState(() =>
    initialMethodData?.method === "Improved" ? { status: "Completed", data: initialMethodData } : null
  );
  const [origStageError, setOrigStageError] = useState("");
  const [imprStageError, setImprStageError] = useState("");

  const [winIdx, setWinIdx] = useState(0);
  const [onlyWithSources, setOnlyWithSources] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [playDelayMs, setPlayDelayMs] = useState(500);

  useEffect(() => {
    setWinIdx(0);
    setPlaying(false);
  }, [runId]);

  useEffect(() => {
    if (!runId) return;
    const controller = new AbortController();
    setOrigStageError("");
    setImprStageError("");

    const needOrig = initialMethodData?.method !== "Original";
    const needImpr = initialMethodData?.method !== "Improved";

    if (!needOrig) setOrigStage({ status: "Completed", data: initialMethodData });
    if (!needImpr) setImprStage({ status: "Completed", data: initialMethodData });

    const tasks = [];
    if (needOrig) {
      tasks.push(
        apiRequest(`/api/processing/runs/${encodeURIComponent(runId)}/stages/original_localization`, {
          signal: controller.signal,
        })
          .then((res) => {
            if (!controller.signal.aborted) {
              if (res?.status && res.status !== "Completed") {
                setOrigStageError(res.reason || "لم تكتمل مرحلة التوطين الأصلي.");
                setOrigStage(null);
              } else {
                setOrigStage(res);
              }
            }
          })
          .catch((err) => {
            if (!controller.signal.aborted && err?.name !== "AbortError") {
              setOrigStageError(err?.message || "تعذّر تحميل نتائج Original.");
            }
          })
      );
    }
    if (needImpr) {
      tasks.push(
        apiRequest(`/api/processing/runs/${encodeURIComponent(runId)}/stages/improved_localization`, {
          signal: controller.signal,
        })
          .then((res) => {
            if (!controller.signal.aborted) {
              if (res?.status && res.status !== "Completed") {
                setImprStageError(res.reason || "لم تكتمل مرحلة التوطين المقترح.");
                setImprStage(null);
              } else {
                setImprStage(res);
              }
            }
          })
          .catch((err) => {
            if (!controller.signal.aborted && err?.name !== "AbortError") {
              setImprStageError(err?.message || "تعذّر تحميل نتائج Improved.");
            }
          })
      );
    }

    Promise.allSettled(tasks);
    return () => controller.abort();
  }, [runId, initialMethodData]);

  const origData = origStage?.data || null;
  const imprData = imprStage?.data || null;
  const origCounts = origData?.counts?.rows || [];
  const imprCounts = imprData?.counts?.rows || [];
  const maxLen = Math.max(origCounts.length, imprCounts.length);

  const visibleIndices = useMemo(() => {
    const out = [];
    for (let i = 0; i < maxLen; i++) {
      if (!onlyWithSources) {
        out.push(i);
      } else if ((origCounts[i]?.Sources || 0) > 0 || (imprCounts[i]?.Sources || 0) > 0) {
        out.push(i);
      }
    }
    return out;
  }, [maxLen, onlyWithSources, origCounts, imprCounts]);

  const activeIdx = visibleIndices.includes(winIdx) ? winIdx : (visibleIndices[0] ?? 0);
  const primaryRow = origCounts[activeIdx] || imprCounts[activeIdx] || null;

  const hasOrig = Boolean(runId && activeIdx < origCounts.length);
  const hasImpr = Boolean(runId && activeIdx < imprCounts.length);

  const {
    heatmapA: origHeatmap,
    heatmapB: imprHeatmap,
    errorA: origFrameError,
    errorB: imprFrameError,
    loadingPair,
  } = useSynchronizedHeatmapPair({
    activeIdx,
    totalFrames: maxLen,
    resetKey: runId,
    sideA: {
      enabled: hasOrig,
      label: "Original",
      url: runId ? `/api/processing/runs/${encodeURIComponent(runId)}/heatmap?method=Original&frame_index=${activeIdx}` : "",
    },
    sideB: {
      enabled: hasImpr,
      label: "Improved",
      url: runId ? `/api/processing/runs/${encodeURIComponent(runId)}/heatmap?method=Improved&frame_index=${activeIdx}` : "",
    },
  });

  useSettledPlayback({
    playing,
    loadingPair,
    visibleIndices,
    setWinIdx,
    playDelayMs,
  });

  return (
    <div className="section-block" style={{ gap: 14 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
        <div>
          <h3 className="section-title">
            <Columns size={15} /> المقارنة المتزامنة: Original مقابل Improved
          </h3>
          <div className="field-hint">
            مزامنة موحدة للنوافذ الزمنية عبر الخريطتين دون إعادة حساب أي قيم عددية
          </div>
        </div>
        {maxLen > 0 && (
          <span className="mono field-hint" dir="ltr">
            نافذة {activeIdx + 1}/{maxLen}
            {primaryRow?.Period ? ` · ${primaryRow.Period}` : ""}
            {primaryRow?.Start ? ` · ${String(primaryRow.Start).slice(0, 19)}` : ""}
          </span>
        )}
      </div>

      <SynchronizedPlaybackControls
        visibleIndices={visibleIndices}
        activeIdx={activeIdx}
        maxLen={maxLen}
        playing={playing}
        playDelayMs={playDelayMs}
        onTogglePlay={() => setPlaying((p) => !p)}
        onReset={() => {
          setPlaying(false);
          setWinIdx(visibleIndices[0] ?? 0);
        }}
        onSelectIndex={(nextIdx) => {
          setPlaying(false);
          setWinIdx(nextIdx);
        }}
        onChangeSpeed={(ms) => setPlayDelayMs(ms)}
        showFilterSources={true}
        onlyWithSources={onlyWithSources}
        onToggleOnlyWithSources={(checked) => {
          setPlaying(false);
          setOnlyWithSources(checked);
        }}
      />

      <div className="grid-2" style={{ alignItems: "start" }}>
        <SynchronizedHeatmapCard
          methodLabel="Original Localization"
          threshold={origData?.threshold}
          room={origData?.room}
          heatmap={origHeatmap}
          activeIdx={activeIdx}
          totalFrames={origCounts.length}
          countsRow={activeIdx < origCounts.length ? origCounts[activeIdx] : null}
          sourcesRows={origData?.sources?.rows || []}
          linkNames={origData?.link_names || []}
          loading={loadingPair}
          loadingLabel="جاري تحميل بيانات Original Localization..."
          frameError={origFrameError}
          stageError={origStageError}
        />
        <SynchronizedHeatmapCard
          methodLabel="Improved Localization"
          threshold={imprData?.threshold}
          room={imprData?.room}
          heatmap={imprHeatmap}
          activeIdx={activeIdx}
          totalFrames={imprCounts.length}
          countsRow={activeIdx < imprCounts.length ? imprCounts[activeIdx] : null}
          sourcesRows={imprData?.sources?.rows || []}
          linkNames={imprData?.link_names || []}
          loading={loadingPair}
          loadingLabel="جاري تحميل بيانات Improved Localization..."
          frameError={imprFrameError}
          stageError={imprStageError}
        />
      </div>
    </div>
  );
}

function LocalizationViewer({ runId, run, d }) {
  const countsRows = d.counts?.rows || [];
  const sourcesRows = d.sources?.rows || [];
  const [winIdx, setWinIdx] = useState(0);
  const [heatmap, setHeatmap] = useState(null);
  const [onlyWithSources, setOnlyWithSources] = useState(false);
  const [viewMode, setViewMode] = useState("single");

  const canCompare = useMemo(() => {
    const stages = run?.stages || [];
    const origOk = stages.some((s) => s.stage_id === "original_localization" && s.status === "Completed");
    const imprOk = stages.some((s) => s.stage_id === "improved_localization" && s.status === "Completed");
    return origOk && imprOk;
  }, [run?.stages]);

  useEffect(() => {
    setViewMode("single");
  }, [runId, d.method]);

  const visibleIndices = useMemo(() => {
    if (!onlyWithSources) return countsRows.map((_, i) => i);
    return countsRows.map((r, i) => (r.Sources > 0 ? i : -1)).filter((i) => i >= 0);
  }, [countsRows, onlyWithSources]);

  const activeIdx = visibleIndices.includes(winIdx) ? winIdx : (visibleIndices[0] ?? 0);
  const activeRow = countsRows[activeIdx];

  useEffect(() => {
    if (!runId || !countsRows.length || viewMode !== "single") return;
    const controller = new AbortController();
    apiRequest(
      `/api/processing/runs/${encodeURIComponent(runId)}/heatmap?method=${encodeURIComponent(d.method || "Original")}&frame_index=${activeIdx}`,
      { signal: controller.signal }
    )
      .then((res) => {
        if (!controller.signal.aborted) setHeatmap(res);
      })
      .catch(() => {});
    return () => controller.abort();
  }, [runId, d.method, activeIdx, countsRows.length, viewMode]);

  const winSources = useMemo(() => {
    if (!activeRow) return [];
    return sourcesRows.filter((s) => s.Start === activeRow.Start);
  }, [sourcesRows, activeRow]);

  const highlightLinks = useMemo(
    () => extractHighlightLinks(winSources, d.link_names || []),
    [winSources, d.link_names]
  );

  const m = d.metrics || {};

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {canCompare && (
        <div className="pill-tabs">
          <button
            type="button"
            className={`pill-tab ${viewMode === "single" ? "active" : ""}`}
            aria-pressed={viewMode === "single"}
            onClick={() => setViewMode("single")}
          >
            العرض الفردي ({translateMethodName(d.method)})
          </button>
          <button
            type="button"
            className={`pill-tab ${viewMode === "compare" ? "active" : ""}`}
            aria-pressed={viewMode === "compare"}
            onClick={() => setViewMode("compare")}
          >
            <Columns size={13} /> مقارنة متزامنة (Original ↔ Improved)
          </button>
        </div>
      )}

      {viewMode === "compare" && canCompare ? (
        <SideBySideComparisonViewer runId={runId} initialMethodData={d} />
      ) : (
        <>
          <div className="kv-grid">
            <div className="kv-item"><span className="kv-label">عتبة المصدر المعايرة</span><span className="kv-value mono" dir="ltr">{Number(d.threshold || 0).toFixed(4)}</span></div>
            <div className="kv-item"><span className="kv-label">مصادر PERSON</span><span className="kv-value mono" dir="ltr">{m["Number of Sources"] ?? 0}</span></div>
            <div className="kv-item"><span className="kv-label">إنذارات EMPTY الكاذبة</span><span className="kv-value mono" dir="ltr">{m["False Positives"] ?? 0}</span></div>
            <div className="kv-item"><span className="kv-label">معدل كشف PERSON</span><span className="kv-value mono" dir="ltr">{m["Person Detection Rate"] !== null && m["Person Detection Rate"] !== undefined ? `${(m["Person Detection Rate"] * 100).toFixed(1)}%` : "—"}</span></div>
            <div className="kv-item"><span className="kv-label">نوافذ متعددة القمم</span><span className="kv-value mono" dir="ltr">{m["Multi-peak windows"] ?? 0}</span></div>
            <div className="kv-item"><span className="kv-label">زمن الحساب</span><span className="kv-value mono" dir="ltr">{Number(d.runtime_s || 0).toFixed(3)} s</span></div>
          </div>

          {countsRows.length > 0 && (
            <div className="section-block">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={!visibleIndices.length}
                    onClick={() => {
                      const pos = visibleIndices.indexOf(activeIdx);
                      if (pos > 0) setWinIdx(visibleIndices[pos - 1]);
                    }}
                  >
                    <ChevronRight size={13} /> النافذة السابقة
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={!visibleIndices.length}
                    onClick={() => {
                      const pos = visibleIndices.indexOf(activeIdx);
                      if (pos >= 0 && pos < visibleIndices.length - 1) setWinIdx(visibleIndices[pos + 1]);
                    }}
                  >
                    النافذة التالية <ChevronLeft size={13} />
                  </button>
                  <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, cursor: "pointer" }}>
                    <input type="checkbox" checked={onlyWithSources} onChange={(e) => setOnlyWithSources(e.target.checked)} />
                    <span>نوافذ بها مصادر فقط</span>
                  </label>
                </div>
                <span className="mono field-hint" dir="ltr">
                  نافذة {activeIdx + 1}/{countsRows.length} · {activeRow?.Period} · {String(activeRow?.Start || "").slice(0, 19)} · مصادر: {activeRow?.Sources ?? 0}
                </span>
              </div>
              {countsRows.length > 1 && (
                <input
                  type="range"
                  aria-label="مؤشر النافذة الزمنية"
                  min={0}
                  max={countsRows.length - 1}
                  value={activeIdx}
                  onChange={(e) => setWinIdx(Number(e.target.value))}
                />
              )}
              <div className="grid-2" style={{ alignItems: "start" }}>
                <HeatmapCanvas
                  roomLength={d.room?.length}
                  roomWidth={d.room?.width}
                  cellSize={d.room?.cell_size || 1}
                  devices={d.room?.devices || {}}
                  heatmap={heatmap?.values}
                  vmax={heatmap?.max_val}
                  showColorScale={true}
                  colorScaleLabel={`مقياس ${translateMethodName(d.method)}`}
                  sources={winSources}
                  highlightLinks={highlightLinks}
                  title={`خريطة ${translateMethodName(d.method)} — ${String(activeRow?.Start || "").slice(0, 19)}`}
                  height={400}
                />
                <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                  <LineChartSvg
                    title="عدد المصادر المكتشفة في كل نافذة"
                    xLabels={countsRows.map((r) => String(r.Start || "").slice(11, 19))}
                    series={[
                      { name: "Sources", data: countsRows.map((r) => r.Sources), color: "#2563eb" },
                      { name: "Peak Score", data: countsRows.map((r) => r.Peak), color: "#dc2626" },
                    ]}
                    thresholdLines={[{ value: d.threshold, label: "Threshold", color: "#f59e0b" }]}
                    height={200}
                  />
                  <DataTable
                    data={{
                      columns: ["Rank", "X", "Y", "Score", "Support", "Independent", "Prominence", "LinkNames"],
                      rows: winSources,
                      total_rows: winSources.length,
                    }}
                    title="المصادر في هذه النافذة والروابط الداعمة"
                    searchable={false}
                    pageSize={8}
                  />
                </div>
              </div>
            </div>
          )}

          <DataTable data={d.sources} title={`جدول مصادر ${d.method} الكامل`} pageSize={12} />
          {d.reliability_summary && <DataTable data={d.reliability_summary} title="ملخص ثقة الروابط (Reliability)" pageSize={12} />}
          {d.audit_by_period && <DataTable data={d.audit_by_period} title="تدقيق أسباب رفض القمم (Improved Peak Audit)" pageSize={10} />}
        </>
      )}
    </div>
  );
}

export function PipelineBResults({ run, activeStageId, stageData }) {
  const [selectedLink, setSelectedLink] = useState("");
  const [selectedMethod, setSelectedMethod] = useState("Original");
  const [liveFrameIdx, setLiveFrameIdx] = useState(0);
  const [livePlaying, setLivePlaying] = useState(false);

  useEffect(() => {
    setLiveFrameIdx(0);
    setLivePlaying(false);
  }, [run?.run_id, activeStageId]);

  const liveMethodData = activeStageId === "live_tracking" ? stageData?.data?.methods?.[selectedMethod] : null;
  const liveTimes = liveMethodData?.times || [];

  useEffect(() => {
    if (!livePlaying || liveTimes.length <= 1) return;
    const t = setInterval(() => {
      setLiveFrameIdx((i) => (i + 1 >= liveTimes.length ? 0 : i + 1));
    }, 260);
    return () => clearInterval(t);
  }, [livePlaying, liveTimes.length]);

  const offlinePoints = useMemo(() => {
    if (
      activeStageId !== "offline_tracking" ||
      !stageData ||
      stageData.status === "Skipped" ||
      stageData.status === "Failed"
    ) {
      return [];
    }
    const methods = stageData.data?.methods || {};
    const availMethods = Object.keys(methods);
    const curM = availMethods.includes(selectedMethod) ? selectedMethod : (availMethods[0] || "Original");
    return methods[curM]?.points?.rows || [];
  }, [activeStageId, stageData, selectedMethod]);

  const groupedTracks = useMemo(() => {
    const map = {};
    for (const p of offlinePoints) {
      if (!map[p.Track]) map[p.Track] = [];
      map[p.Track].push({ x: p.Xs ?? p.X, y: p.Ys ?? p.Y });
    }
    return Object.entries(map).map(([label, points]) => ({ label, points }));
  }, [offlinePoints]);

  if (!stageData) return null;
  if (stageData.status === "Skipped") {
    return (
      <div className="alert alert-warning">
        تم تخطي هذه المرحلة: {stageData.reason ? translateBackendMessage(stageData.reason) : "غير مفعلة أو متطلب غير متاح."}
      </div>
    );
  }
  if (stageData.status === "Failed") {
    return <div className="alert alert-danger">فشلت المرحلة: {translateBackendMessage(stageData.reason)}</div>;
  }

  const d = stageData.data || {};
  const arts = stageData.artifacts || {};

  if (activeStageId === "load_data") {
    const s = d.summary || {};
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="kv-grid">
          <div className="kv-item"><span className="kv-label">الصفوف الخام</span><span className="kv-value mono">{s.rows}</span></div>
          <div className="kv-item"><span className="kv-label">الأعمدة</span><span className="kv-value mono">{s.columns_count}</span></div>
          <div className="kv-item"><span className="kv-label">ضمن نطاق التجربة</span><span className="kv-value mono">{s.rows_in_experiment_window}</span></div>
          <div className="kv-item"><span className="kv-label">وقت غير صالح</span><span className="kv-value mono">{s.invalid_time}</span></div>
          <div className="kv-item"><span className="kv-label">إشارة مفقودة</span><span className="kv-value mono">{s.missing_rssi}</span></div>
          <div className="kv-item"><span className="kv-label">أجهزة غير معرّفة</span><span className="kv-value mono">{s.unknown_devices}</span></div>
        </div>
        {d.loading_report?.adaptations?.length > 0 && (
          <div className="alert alert-info">مواءمات القراءة غير التدميرية: {d.loading_report.adaptations.join(" · ")}</div>
        )}
        <div className="grid-2">
          <DataTable data={d.dtypes} title="الأعمدة والأنواع والقيم المفقودة" pageSize={16} />
          <DataTable data={d.status_counts} title="توزيع قيم عمود Status" pageSize={10} />
        </div>
        <MatrixHeatmapSvg matrix={d.pair_counts_matrix} title="عدد القراءات الخام لكل زوج RX × TX" palette="inferno" />
        <DataTable data={d.sample_head} title="عينة من الصفوف الأولى" pageSize={10} />
      </div>
    );
  }

  if (activeStageId === "raw_analysis") {
    const s = d.summary || {};
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="kv-grid">
          <div className="kv-item"><span className="kv-label">روابط مرصودة</span><span className="kv-value mono">{s.total_links_observed}</span></div>
          <div className="kv-item"><span className="kv-label">نسبة التكرار العامة</span><span className="kv-value mono">{s.overall_repeat_ratio !== null ? `${(s.overall_repeat_ratio * 100).toFixed(2)}%` : "—"}</span></div>
          <div className="kv-item"><span className="kv-label">أجهزة استقبال شاذة</span><span className="kv-value mono">{(s.flagged_receivers || []).join(", ") || "لا يوجد"}</span></div>
          <div className="kv-item"><span className="kv-label">أجهزة غائبة</span><span className="kv-value mono">{(s.absent_receivers || []).join(", ") || "لا يوجد"}</span></div>
        </div>
        {arts.raw_overview_png && <AuthorizedMedia runId={run.run_id} relPath={arts.raw_overview_png} title="تشخيص البيانات الخام" />}
        <DataTable data={d.period_stats} title="إحصاءات RSSI عبر الفترات" pageSize={10} />
        <DataTable data={d.link_stats} title="إحصاءات وتكرار كل رابط" pageSize={12} />
        <div className="grid-2">
          <DataTable data={d.receiver_stats} title="إحصاءات أجهزة الاستقبال" pageSize={10} />
          <DataTable data={d.outlier_summary} title="ملخص اختبارات الشذوذ (IQR / Z / MAD / RecordingCheck)" pageSize={10} />
        </div>
        <DataTable data={d.outlier_events_sample} title="عينة من الملاحظات المعلمة بالشذوذ" pageSize={12} />
      </div>
    );
  }

  if (activeStageId === "signal_analysis") {
    const links = Object.keys(d.series || {});
    const curLink = links.includes(selectedLink) ? selectedLink : (links[0] || "");
    const ser = d.series?.[curLink];
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="kv-grid">
          <div className="kv-item"><span className="kv-label">الروابط المحللة</span><span className="kv-value mono">{d.summary?.links_analyzed}</span></div>
          <div className="kv-item"><span className="kv-label">إجمالي القفزات</span><span className="kv-value mono">{d.summary?.total_jumps}</span></div>
          <div className="kv-item"><span className="kv-label">خارج المدى</span><span className="kv-value mono">{d.summary?.out_of_range_rows}</span></div>
          <div className="kv-item"><span className="kv-label">صفوف بلا قيمة</span><span className="kv-value mono">{d.summary?.missing_value_rows}</span></div>
        </div>
        {curLink && ser && (
          <div className="section-block">
            <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
              <span className="field-label">استعراض السلسلة الزمنية للرابط:</span>
              <select className="select mono" style={{ width: 180 }} value={curLink} onChange={(e) => setSelectedLink(e.target.value)}>
                {links.map((lk) => <option key={lk} value={lk}>{lk}</option>)}
              </select>
            </div>
            <LineChartSvg
              title={`${curLink} — RSSI والمتوسط المتحرك ومتوسط المرجع`}
              xLabels={(ser.t || []).map((t) => t.slice(11, 19))}
              series={[
                { name: "RSSI (dBm)", data: ser.rssi, color: "#64748b" },
                { name: "Rolling Mean", data: ser.rolling_mean, color: "#2563eb" },
              ]}
              thresholdLines={ser.ref_mean !== null ? [{ value: ser.ref_mean, label: "REF Mean", color: "#0ea5e9" }] : []}
              yLabel="dBm"
            />
          </div>
        )}
        <DataTable data={d.report} title="تقرير تذبذب الإشارة وقفزاتها لكل رابط" pageSize={15} />
        <div className="grid-2">
          {Object.entries(arts).map(([k, p]) => (
            <AuthorizedMedia key={k} runId={run.run_id} relPath={p} title={k} />
          ))}
        </div>
      </div>
    );
  }

  if (activeStageId === "link_quality_analysis") {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="kv-grid">
          <div className="kv-item"><span className="kv-label">الروابط المصنفة</span><span className="kv-value mono">{d.summary?.ranked_links}</span></div>
          <div className="kv-item"><span className="kv-label">أفضل رابط</span><span className="kv-value mono">{d.summary?.top_link}</span></div>
          <div className="kv-item"><span className="kv-label">أعلى جودة</span><span className="kv-value mono">{d.summary?.top_quality}</span></div>
          <div className="kv-item"><span className="kv-label">متوسط الجودة</span><span className="kv-value mono">{d.summary?.mean_quality}</span></div>
        </div>
        {arts.link_quality_png && <AuthorizedMedia runId={run.run_id} relPath={arts.link_quality_png} title="ترتيب الروابط حسب الجودة والحساسية" />}
        <DataTable data={d.table} title="جدول جودة الروابط الكامل" pageSize={16} />
      </div>
    );
  }

  if (activeStageId === "preprocessing") {
    const s = d.summary || {};
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="kv-grid">
          <div className="kv-item"><span className="kv-label">الخام</span><span className="kv-value mono">{s.raw_rows}</span></div>
          <div className="kv-item"><span className="kv-label">بعد التنظيف</span><span className="kv-value mono">{s.clean_rows}</span></div>
          <div className="kv-item"><span className="kv-label">المستبعد</span><span className="kv-value mono">{s.removed_rows}</span></div>
          <div className="kv-item"><span className="kv-label">خارج الفترات الثلاث</span><span className="kv-value mono">{s.clean_outside_periods}</span></div>
        </div>
        <div className="grid-2">
          <DataTable data={d.audit} title="تسلسل التنظيف الأصلي" pageSize={10} searchable={false} />
          <MatrixHeatmapSvg matrix={d.ref_count_matrix} title="عدد القراءات النظيفة في REF" palette="inferno" />
        </div>
        <DataTable data={d.period_counts} title="عدد القراءات النظيفة لكل رابط عبر الفترات" pageSize={16} />
      </div>
    );
  }

  if (activeStageId === "window_analysis") {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="kv-grid">
          <div className="kv-item"><span className="kv-label">إجمالي النوافذ</span><span className="kv-value mono">{d.summary?.total_windows}</span></div>
          <div className="kv-item"><span className="kv-label">دون حد الروابط</span><span className="kv-value mono">{d.summary?.below_min_valid_links}</span></div>
          <div className="kv-item"><span className="kv-label">متوسط الروابط الصالحة</span><span className="kv-value mono">{d.summary?.mean_valid_links}</span></div>
          <div className="kv-item"><span className="kv-label">الفجوات</span><span className="kv-value mono">{d.summary?.gap_count}</span></div>
        </div>
        <LineChartSvg
          title="عدد الروابط الصالحة عبر النوافذ الزمنية"
          xLabels={(d.valid_series || []).map((x) => x.t.slice(11, 19))}
          series={[{ name: "Valid Links", data: (d.valid_series || []).map((x) => x.valid), color: "#16a34a" }]}
          height={200}
        />
        <DataTable data={d.link_summary} title="ملخص النوافذ لكل رابط" pageSize={16} />
        <div className="grid-2">
          {arts.mean_waterfall && <AuthorizedMedia runId={run.run_id} relPath={arts.mean_waterfall} title="Mean RSSI (EMA)" />}
          {arts.sd_waterfall && <AuthorizedMedia runId={run.run_id} relPath={arts.sd_waterfall} title="Within-window SD" />}
          {arts.count_waterfall && <AuthorizedMedia runId={run.run_id} relPath={arts.count_waterfall} title="Readings per window" />}
        </div>
      </div>
    );
  }

  if (activeStageId === "reference_analysis") {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="kv-grid">
          <div className="kv-item"><span className="kv-label">مراجع صالحة</span><span className="kv-value mono">{d.summary?.valid_reference_links}</span></div>
          <div className="kv-item"><span className="kv-label">روابط معوّضة الضوضاء</span><span className="kv-value mono">{d.summary?.noise_imputed_count}</span></div>
          <div className="kv-item"><span className="kv-label">وسيط الضوضاء الاحتياطي</span><span className="kv-value mono">{d.summary?.noise_median_fallback_dB} dB</span></div>
          <div className="kv-item"><span className="kv-label">نوافذ EMPTY / PERSON</span><span className="kv-value mono">{d.summary?.empty_windows} / {d.summary?.person_windows}</span></div>
        </div>
        <div className="grid-2">
          <MatrixHeatmapSvg matrix={d.ref_matrix} title="مصفوفة متوسط المرجع REF (dBm)" palette="rdbu" />
          <MatrixHeatmapSvg matrix={d.sigma_matrix} title="مصفوفة ضوضاء المرجع σ (dB)" palette="inferno" />
        </div>
      </div>
    );
  }

  if (activeStageId === "detection_analysis") {
    const winRows = d.windows?.rows || [];
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="kv-grid">
          <div className="kv-item"><span className="kv-label">إنذار كاذب EMPTY</span><span className="kv-value mono">{d.summary?.empty_false_alarm_rate !== null ? `${(d.summary.empty_false_alarm_rate * 100).toFixed(2)}%` : "—"}</span></div>
          <div className="kv-item"><span className="kv-label">كشف تغيّر PERSON</span><span className="kv-value mono">{d.summary?.person_detection_rate !== null ? `${(d.summary.person_detection_rate * 100).toFixed(2)}%` : "—"}</span></div>
          <div className="kv-item"><span className="kv-label">متوسط دليل EMPTY</span><span className="kv-value mono">{Number(d.summary?.empty_mean_evidence || 0).toFixed(3)}</span></div>
          <div className="kv-item"><span className="kv-label">متوسط دليل PERSON</span><span className="kv-value mono">{Number(d.summary?.person_mean_evidence || 0).toFixed(3)}</span></div>
        </div>
        <DataTable data={d.period_summary} title="مقارنة EMPTY مقابل PERSON" pageSize={5} searchable={false} />
        <LineChartSvg
          title="الإصابات والدليل عبر نوافذ EMPTY و PERSON"
          xLabels={winRows.map((r) => String(r.Start || "").slice(11, 19))}
          series={[
            { name: "Hits", data: winRows.map((r) => r.Hits), color: "#dc2626" },
            { name: "Evidence", data: winRows.map((r) => r.Evidence), color: "#2563eb" },
          ]}
        />
        <div className="grid-2">
          <MatrixHeatmapSvg matrix={d.empty_z_matrix} title="متوسط Z في EMPTY" minVal={-4} maxVal={4} palette="rdbu" />
          <MatrixHeatmapSvg matrix={d.person_z_matrix} title="متوسط Z في PERSON" minVal={-4} maxVal={4} palette="rdbu" />
        </div>
        <DataTable data={d.links_shift} title="انزياح الروابط (PERSON − EMPTY)" pageSize={14} />
        {arts.detection_png && <AuthorizedMedia runId={run.run_id} relPath={arts.detection_png} title="منحنيات الكشف" />}
      </div>
    );
  }

  if (activeStageId === "diagnostics") {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="kv-grid">
          <div className="kv-item"><span className="kv-label">مساحة بلا تغطية</span><span className="kv-value mono">{((d.summary?.blind_pct || 0) * 100).toFixed(1)}%</span></div>
          <div className="kv-item"><span className="kv-label">تغطية برابط واحد</span><span className="kv-value mono">{((d.summary?.single_link_pct || 0) * 100).toFixed(1)}%</span></div>
          <div className="kv-item"><span className="kv-label">أعلى رابط استجابة</span><span className="kv-value mono">{d.summary?.top_diagnostic_link}</span></div>
        </div>
        <div className="grid-2">
          <HeatmapCanvas
            roomLength={d.room?.length}
            roomWidth={d.room?.width}
            devices={d.room?.devices || {}}
            heatmap={d.coverage_grid?.values}
            title="التغطية الهندسية للروابط (W >= SUPPORT_WEIGHT)"
            height={360}
          />
          <HeatmapCanvas
            roomLength={d.room?.length}
            roomWidth={d.room?.width}
            devices={d.room?.devices || {}}
            heatmap={d.response_heatmaps?.["Shift Score"]}
            title="خريطة استجابة Shift Score"
            height={360}
          />
        </div>
        <MatrixHeatmapSvg matrix={d.correlation_matrix} title="مصفوفة ارتباط انزياحات الروابط في PERSON" minVal={-1} maxVal={1} palette="rdbu" />
        <DataTable data={d.ranked_links} title="تصنيف الروابط حسب Shift Score و Jitter Score" pageSize={14} />
        <div className="grid-2">
          {Object.entries(arts).map(([k, p]) => <AuthorizedMedia key={k} runId={run.run_id} relPath={p} title={k} />)}
        </div>
      </div>
    );
  }

  if (activeStageId === "pca" || activeStageId === "nmf") {
    const scoreRows = d.scores?.rows || [];
    const compCols = (d.scores?.columns || []).filter((c) => c !== "index" && c !== "Start");
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="kv-grid">
          <div className="kv-item"><span className="kv-label">عدد المكونات</span><span className="kv-value mono">{d.summary?.components}</span></div>
          <div className="kv-item"><span className="kv-label">الروابط المستبعدة</span><span className="kv-value mono">{d.summary?.excluded_links}</span></div>
          <div className="kv-item"><span className="kv-label">النوافذ المستبعدة</span><span className="kv-value mono">{d.summary?.excluded_windows}</span></div>
          {d.summary?.explained_variance_ratio && (
            <div className="kv-item"><span className="kv-label">التباين المفسّر</span><span className="kv-value mono" style={{ fontSize: 12 }}>{d.summary.explained_variance_ratio.join(", ")}</span></div>
          )}
          {d.summary?.reconstruction_err !== undefined && (
            <div className="kv-item"><span className="kv-label">خطأ إعادة البناء</span><span className="kv-value mono">{d.summary.reconstruction_err} ({d.summary.n_iter} iter)</span></div>
          )}
        </div>
        <LineChartSvg
          title={`${activeStageId.toUpperCase()} — الدرجات الزمنية للمكونات`}
          xLabels={scoreRows.map((r) => String(r.index || r.Start || "").slice(11, 19))}
          series={compCols.map((c) => ({ name: c, data: scoreRows.map((r) => r[c]) }))}
        />
        <MatrixHeatmapSvg matrix={d.components_matrix} title="أوزان الروابط في كل مكون" palette={activeStageId === "pca" ? "rdbu" : "inferno"} />
        {Object.entries(arts).map(([k, p]) => <AuthorizedMedia key={k} runId={run.run_id} relPath={p} title={k} />)}
      </div>
    );
  }

  if (activeStageId === "original_localization" || activeStageId === "improved_localization") {
    return <LocalizationViewer runId={run.run_id} run={run} d={d} />;
  }

  if (activeStageId === "localization_comparison") {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <SideBySideComparisonViewer runId={run.run_id} />
        <DataTable data={d.comparison_table} title="جدول المقارنة بين Original و Improved" pageSize={25} searchable={false} />
        {arts.comparison_png && <AuthorizedMedia runId={run.run_id} relPath={arts.comparison_png} title="مقارنة عدد القمم المتزامنة" />}
      </div>
    );
  }

  if (activeStageId === "parameter_sweep") {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="kv-grid">
          <div className="kv-item"><span className="kv-label">التوليفات المختبرة</span><span className="kv-value mono">{d.summary?.variants_tested}</span></div>
          <div className="kv-item"><span className="kv-label">نافذة العينة</span><span className="kv-value mono" style={{ fontSize: 12 }}>{d.summary?.sample_window}</span></div>
          <div className="kv-item"><span className="kv-label">حالة Fresnel</span><span className="kv-value">{d.summary?.fresnel_skipped ? "متخطى لغياب frequency_ghz" : "تم الاختبار"}</span></div>
        </div>
        <DataTable data={d.table} title="نتائج مسح معاملات Improved Localization" pageSize={15} />
      </div>
    );
  }

  if (activeStageId === "spatial_analysis") {
    const availMethods = Object.keys(d.methods || {});
    const curM = availMethods.includes(selectedMethod) ? selectedMethod : (availMethods[0] || "Original");
    const mData = d.methods?.[curM];
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          {availMethods.map((m) => (
            <button key={m} type="button" className={`btn btn-sm ${curM === m ? "btn-primary" : ""}`} onClick={() => setSelectedMethod(m)}>
              {translateMethodName(m)}
            </button>
          ))}
        </div>
        {mData && (
          <>
            <div className="grid-2">
              <HeatmapCanvas
                roomLength={d.room?.length}
                roomWidth={d.room?.width}
                devices={d.room?.devices || {}}
                heatmap={mData.density_person}
                sources={(mData.original_clusters?.rows || []).map((r) => ({ x: r.X, y: r.Y, label: r.Name, color: "#84cc16" }))}
                title={`${translateMethodName(curM)} · كثافة PERSON والمجموعات`}
                height={360}
              />
              <HeatmapCanvas
                roomLength={d.room?.length}
                roomWidth={d.room?.width}
                devices={d.room?.devices || {}}
                heatmap={mData.density_empty}
                title={`${translateMethodName(curM)} · كثافة EMPTY`}
                height={360}
              />
            </div>
            <div className="grid-2">
              <DataTable data={mData.original_clusters} title="تجميع Original Clustering" pageSize={10} />
              <DataTable data={mData.complete_clusters} title="تجميع Complete-Link Clustering" pageSize={10} />
            </div>
            <div className="grid-2">
              <DataTable data={mData.support_audit} title="تدقيق استقلالية الروابط والتقاطعات" pageSize={10} />
              <DataTable data={mData.simultaneous_pairs} title="أزواج القمم المتزامنة وتداخل الدعم" pageSize={10} />
            </div>
          </>
        )}
        {Object.entries(arts).map(([k, p]) => <AuthorizedMedia key={k} runId={run.run_id} relPath={p} title={k} />)}
      </div>
    );
  }

  if (activeStageId === "export_windows") {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <div className="alert alert-info">تم فهرسة نوافذ الاكتشاف؛ يمكنك استعراض كل نافذة تفاعلياً داخل تبويب Original Localization و Improved Localization.</div>
        <pre className="mono" style={{ background: "var(--bg-surface-2)", padding: 12, borderRadius: 8 }}>{JSON.stringify(d.methods, null, 2)}</pre>
      </div>
    );
  }

  if (activeStageId === "offline_tracking") {
    const availMethods = Object.keys(d.methods || {});
    const curM = availMethods.includes(selectedMethod) ? selectedMethod : (availMethods[0] || "Original");
    const mData = d.methods?.[curM];

    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          {availMethods.map((m) => (
            <button key={m} type="button" className={`btn btn-sm ${curM === m ? "btn-primary" : ""}`} onClick={() => setSelectedMethod(m)}>
              {translateMethodName(m)} ({d.methods[m]?.track_count ?? 0} مسار)
            </button>
          ))}
        </div>
        {mData && (
          <div className="grid-2" style={{ alignItems: "start" }}>
            <HeatmapCanvas
              roomLength={d.room?.length}
              roomWidth={d.room?.width}
              devices={d.room?.devices || {}}
              tracks={groupedTracks}
              title={`${translateMethodName(curM)} · مسارات التتبع غير المتصل (دائرة=بداية / مربع=نهاية)`}
              height={380}
            />
            <DataTable data={mData.metrics} title="مقاييس المسارات غير المتصلة" pageSize={10} />
          </div>
        )}
        {mData && <DataTable data={mData.points} title="نقاط المسارات مع السرعة والاتجاه والثقة" pageSize={14} />}
        {Object.entries(arts).map(([k, p]) => <AuthorizedMedia key={k} runId={run.run_id} relPath={p} title={k} />)}
      </div>
    );
  }

  if (activeStageId === "live_tracking") {
    const availMethods = Object.keys(d.methods || {});
    const curM = availMethods.includes(selectedMethod) ? selectedMethod : (availMethods[0] || "Original");
    const mData = d.methods?.[curM];
    const logRows = mData?.log?.rows || [];
    const curT = liveTimes[liveFrameIdx];
    const frameTracks = curT ? logRows.filter((r) => r.Start === curT) : [];
    const trails = {};
    if (curT) {
      for (const r of logRows) {
        if (r.Start <= curT) {
          if (!trails[r.Id]) trails[r.Id] = [];
          trails[r.Id].push({ x: r.X, y: r.Y });
        }
      }
    }

    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          {availMethods.map((m) => (
            <button key={m} type="button" className={`btn btn-sm ${curM === m ? "btn-primary" : ""}`} onClick={() => { setSelectedMethod(m); setLiveFrameIdx(0); }}>
              {translateMethodName(m)} (مرشح: {d.methods[m]?.candidate_tracks ?? 0} · مؤكد: {d.methods[m]?.confirmed_tracks ?? 0})
            </button>
          ))}
        </div>
        {mData && liveTimes.length > 0 && (
          <div className="section-block">
            <div className="viz-controls">
              <button type="button" className="btn btn-sm btn-primary" onClick={() => setLivePlaying((p) => !p)}>
                {livePlaying ? <Pause size={13} /> : <Play size={13} />} {livePlaying ? "إيقاف" : "إعادة تشغيل سببية"}
              </button>
              <button
                type="button"
                className="btn btn-sm"
                aria-label="العودة إلى الإطار الأول"
                title="العودة إلى الإطار الأول"
                onClick={() => { setLivePlaying(false); setLiveFrameIdx(0); }}
              >
                <RotateCcw size={13} />
              </button>
              <input
                type="range"
                aria-label="مؤشر إطار التتبع اللحظي"
                min={0}
                max={liveTimes.length - 1}
                value={liveFrameIdx}
                onChange={(e) => { setLivePlaying(false); setLiveFrameIdx(Number(e.target.value)); }}
                style={{ flex: 1 }}
              />
              <span className="mono field-hint" dir="ltr">{String(curT || "").slice(11, 19)} ({liveFrameIdx + 1}/{liveTimes.length})</span>
            </div>
            <div className="grid-2" style={{ alignItems: "start" }}>
              <HeatmapCanvas
                roomLength={d.room?.length}
                roomWidth={d.room?.width}
                devices={d.room?.devices || {}}
                people={frameTracks.map((r) => ({ person: r.Id, x: r.X, y: r.Y, held: !r.Measured }))}
                trails={trails}
                title={`إعادة تشغيل كالمان اللحظي — ${translateMethodName(curM)}`}
                height={380}
              />
              <DataTable data={mData.summary} title="ملخص المسارات المؤكدة (كالمان)" pageSize={10} />
            </div>
          </div>
        )}
        {mData && <DataTable data={mData.log} title="سجل التتبع اللحظي (X, Y, VX, VY, Confirmed, Measured)" pageSize={14} />}
        {Object.entries(arts).map(([k, p]) => <AuthorizedMedia key={k} runId={run.run_id} relPath={p} title={k} />)}
      </div>
    );
  }

  if (activeStageId === "sonar_visualization") {
    const availMethods = Object.keys(d.methods || {});
    const curM = availMethods.includes(selectedMethod) ? selectedMethod : (availMethods[0] || "Original");
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          {availMethods.map((m) => (
            <button key={m} type="button" className={`btn btn-sm ${curM === m ? "btn-primary" : ""}`} onClick={() => setSelectedMethod(m)}>
              {translateMethodName(m)}
            </button>
          ))}
        </div>
        <SonarCanvas sonarData={d} methodName={curM} />
        {d.methods?.[curM]?.table && <DataTable data={d.methods[curM].table} title={`جدول السمت ونصف القطر الهندسي (${translateMethodName(curM)})`} pageSize={12} />}
      </div>
    );
  }

  if (activeStageId === "final_report") {
    const facts = d.facts || {};
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="kv-grid">
          {Object.entries(facts).map(([k, v]) => {
            const label = translateFactKey(k);
            return (
              <div key={k} className="kv-item">
                <span className="kv-label" title={label !== k ? k : undefined}>{label}</span>
                <span className="kv-value mono" dir="ltr">{v === null || v === undefined ? "—" : typeof v === "number" ? Number(v).toFixed(4).replace(/\.?0+$/, "") : String(v)}</span>
              </div>
            );
          })}
        </div>
        {(d.warnings || []).map((w, i) => (
          <div key={i} className="alert alert-warning">{w}</div>
        ))}
        <DataTable data={d.assessment} title="تقييم الأداء والمقارنة النهائي (Assessment)" pageSize={25} searchable={false} />
        <DataTable data={d.counts} title="أعداد المصادر عبر جميع النوافذ" pageSize={15} />
        <DataTable data={d.execution} title="سجل تنفيذ المراحل (Execution)" pageSize={25} searchable={false} />
        <div className="section-block">
          <div className="section-title">القيود العلمية وحدود الاستنتاج</div>
          <ul style={{ margin: 0, paddingInlineStart: 20 }}>
            {(d.limitations || []).map((l, i) => <li key={i}>{l}</li>)}
          </ul>
        </div>
      </div>
    );
  }

  return <pre className="mono">{JSON.stringify(d, null, 2)}</pre>;
}
