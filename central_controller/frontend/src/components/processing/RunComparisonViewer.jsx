import React, { useEffect, useMemo, useRef, useState } from "react";
import { Activity, ArrowLeftRight, Columns, GitCompare, Sliders } from "lucide-react";
import { apiRequest } from "../../api/client";
import { translateBackendMessage, translateMethodName, translatePipelineName } from "../../utils/arTranslator";
import { formatDateTime } from "../../utils/formatters";
import { AlertBanner } from "../AlertBanner";
import { EmptyState } from "../EmptyState";
import { LoadingState } from "../LoadingState";
import { StatusBadge } from "../StatusBadge";
import {
  SynchronizedHeatmapCard,
  SynchronizedPlaybackControls,
  useSettledPlayback,
  useSynchronizedHeatmapPair,
} from "./SynchronizedHeatmapCompare";
import {
  buildMetricsComparisonRows,
  computeConfigDiffRows,
  computeInputFileParity,
} from "./runComparisonUtils";

function getCompletedPipelineBMethods(run) {
  const stages = run?.stages || [];
  const out = [];
  if (stages.some((s) => s.stage_id === "original_localization" && s.status === "Completed")) {
    out.push("Original");
  }
  if (stages.some((s) => s.stage_id === "improved_localization" && s.status === "Completed")) {
    out.push("Improved");
  }
  return out;
}

function getPreferredMethodForRun(run) {
  if (!run) return "";
  if (run.pipeline_id === "pipeline_a_v5") {
    const ok = (run.stages || []).some((s) => s.stage_id === "v5_joint_tracking" && s.status === "Completed");
    return ok ? "v5" : "";
  }
  const avail = getCompletedPipelineBMethods(run);
  if (avail.includes("Improved")) return "Improved";
  if (avail.includes("Original")) return "Original";
  return "";
}

function buildTrailsUpTo(frames = [], frameIdx = 0) {
  if (!frames.length) return {};
  const out = {};
  const start = Math.max(0, frameIdx - 30);
  const end = Math.min(frameIdx, frames.length - 1);
  for (let j = start; j <= end; j++) {
    for (const p of frames[j]?.people || []) {
      if (!out[p.person]) out[p.person] = [];
      out[p.person].push({ x: p.x, y: p.y });
    }
  }
  return out;
}

function buildRoomFromRun(run, stageData) {
  if (stageData?.room) {
    return {
      length: stageData.room.length,
      width: stageData.room.width,
      cell_size: stageData.room.cell_size || run?.config_snapshot?.cell_size || 1,
      devices: stageData.room.devices || stageData.devices || run?.config_snapshot?.devices || {},
    };
  }
  return {
    length: run?.config_snapshot?.room_length || 5,
    width: run?.config_snapshot?.room_width || 8,
    cell_size: run?.config_snapshot?.cell_size || 1,
    devices: run?.config_snapshot?.devices || {},
  };
}

export function RunComparisonViewer({ runs = [], pipelines = [], initialRunAId = "" }) {
  const completedRuns = useMemo(
    () => (runs || []).filter((r) => r.status === "Completed"),
    [runs]
  );

  const [runAId, setRunAId] = useState(() => {
    if (initialRunAId && completedRuns.some((r) => r.run_id === initialRunAId)) return initialRunAId;
    return completedRuns[0]?.run_id || "";
  });
  const [runBId, setRunBId] = useState(() => {
    const firstId = initialRunAId && completedRuns.some((r) => r.run_id === initialRunAId)
      ? initialRunAId
      : completedRuns[0]?.run_id || "";
    return completedRuns.find((r) => r.run_id !== firstId)?.run_id || completedRuns[0]?.run_id || "";
  });

  // Sync if caller passes a new explicit initialRunAId (e.g., "مقارنة مع تشغيل آخر")
  const prevInitialARef = useRef(initialRunAId);
  useEffect(() => {
    if (initialRunAId && initialRunAId !== prevInitialARef.current) {
      prevInitialARef.current = initialRunAId;
      if (completedRuns.some((r) => r.run_id === initialRunAId)) {
        setRunAId(initialRunAId);
        if (runBId === initialRunAId) {
          const alt = completedRuns.find((r) => r.run_id !== initialRunAId);
          if (alt) setRunBId(alt.run_id);
        }
      }
    }
  }, [initialRunAId, completedRuns, runBId]);

  // Safeguard #3: Reconcile runAId/runBId safely when completedRuns list changes
  useEffect(() => {
    if (completedRuns.length === 0) {
      if (runAId !== "") setRunAId("");
      if (runBId !== "") setRunBId("");
      return;
    }
    const validIds = new Set(completedRuns.map((r) => r.run_id));
    let nextA = runAId;
    if (!validIds.has(nextA)) {
      nextA =
        initialRunAId && validIds.has(initialRunAId)
          ? initialRunAId
          : completedRuns[0].run_id;
      setRunAId(nextA);
    }
    if (!validIds.has(runBId)) {
      const nextB = completedRuns.find((r) => r.run_id !== nextA)?.run_id || completedRuns[0].run_id;
      setRunBId(nextB);
    }
  }, [completedRuns, runAId, runBId, initialRunAId]);

  const [detailA, setDetailA] = useState(null);
  const [detailB, setDetailB] = useState(null);
  const [loadingDetails, setLoadingDetails] = useState(false);
  const [detailError, setDetailError] = useState("");
  const detailSeqRef = useRef(0);

  const [methodA, setMethodA] = useState("");
  const [methodB, setMethodB] = useState("");
  const [stageDataA, setStageDataA] = useState(null);
  const [stageDataB, setStageDataB] = useState(null);
  const [stageErrA, setStageErrA] = useState("");
  const [stageErrB, setStageErrB] = useState("");

  const [onlyConfigDiffs, setOnlyConfigDiffs] = useState(true);
  const [winIdx, setWinIdx] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [playDelayMs, setPlayDelayMs] = useState(500);

  // Fetch full run details (with stages) for Run A and Run B
  useEffect(() => {
    if (completedRuns.length < 2 || !runAId || !runBId) {
      setDetailA(null);
      setDetailB(null);
      return;
    }
    const reqSeq = ++detailSeqRef.current;
    const controller = new AbortController();
    setLoadingDetails(true);
    setDetailError("");
    setPlaying(false);
    setWinIdx(0);

    Promise.all([
      apiRequest(`/api/processing/runs/${encodeURIComponent(runAId)}`, { signal: controller.signal }),
      apiRequest(`/api/processing/runs/${encodeURIComponent(runBId)}`, { signal: controller.signal }),
    ])
      .then(([resA, resB]) => {
        if (controller.signal.aborted || detailSeqRef.current !== reqSeq) return;
        setDetailA(resA);
        setDetailB(resB);
        setMethodA((cur) => {
          if (resA.pipeline_id === "pipeline_a_v5") return getPreferredMethodForRun(resA);
          const avail = getCompletedPipelineBMethods(resA);
          return avail.includes(cur) ? cur : getPreferredMethodForRun(resA);
        });
        setMethodB((cur) => {
          if (resB.pipeline_id === "pipeline_a_v5") return getPreferredMethodForRun(resB);
          const avail = getCompletedPipelineBMethods(resB);
          return avail.includes(cur) ? cur : getPreferredMethodForRun(resB);
        });
      })
      .catch((err) => {
        if (controller.signal.aborted || err?.name === "AbortError" || detailSeqRef.current !== reqSeq) return;
        setDetailError(err?.message || "تعذّر تحميل تفاصيل التشغيلين.");
      })
      .finally(() => {
        if (!controller.signal.aborted && detailSeqRef.current === reqSeq) {
          setLoadingDetails(false);
        }
      });

    return () => controller.abort();
  }, [runAId, runBId, completedRuns.length]);

  // Fetch localization/tracking stage payload for each side when run/method changes
  useEffect(() => {
    if (!detailA) {
      setStageDataA(null);
      setStageErrA("");
      return;
    }
    if (!methodA) {
      setStageDataA(null);
      setStageErrA("لم تكتمل مرحلة التوطين أو التتبع في هذا التشغيل لعرض الخرائط الحرارية.");
      return;
    }
    const stageId =
      detailA.pipeline_id === "pipeline_a_v5"
        ? "v5_joint_tracking"
        : methodA === "Original"
          ? "original_localization"
          : "improved_localization";
    const controller = new AbortController();
    setStageErrA("");
    setStageDataA(null);
    apiRequest(`/api/processing/runs/${encodeURIComponent(detailA.run_id)}/stages/${stageId}`, {
      signal: controller.signal,
    })
      .then((res) => {
        if (controller.signal.aborted) return;
        if (res?.status && res.status !== "Completed") {
          setStageErrA(translateBackendMessage(res.reason || "لم تكتمل هذه المرحلة."));
          setStageDataA(null);
        } else {
          setStageDataA(res?.data || null);
        }
      })
      .catch((err) => {
        if (!controller.signal.aborted && err?.name !== "AbortError") {
          setStageErrA(translateBackendMessage(err?.message || "تعذّر تحميل بيانات المرحلة."));
        }
      });
    return () => controller.abort();
  }, [detailA, methodA]);

  useEffect(() => {
    if (!detailB) {
      setStageDataB(null);
      setStageErrB("");
      return;
    }
    if (!methodB) {
      setStageDataB(null);
      setStageErrB("لم تكتمل مرحلة التوطين أو التتبع في هذا التشغيل لعرض الخرائط الحرارية.");
      return;
    }
    const stageId =
      detailB.pipeline_id === "pipeline_a_v5"
        ? "v5_joint_tracking"
        : methodB === "Original"
          ? "original_localization"
          : "improved_localization";
    const controller = new AbortController();
    setStageErrB("");
    setStageDataB(null);
    apiRequest(`/api/processing/runs/${encodeURIComponent(detailB.run_id)}/stages/${stageId}`, {
      signal: controller.signal,
    })
      .then((res) => {
        if (controller.signal.aborted) return;
        if (res?.status && res.status !== "Completed") {
          setStageErrB(translateBackendMessage(res.reason || "لم تكتمل هذه المرحلة."));
          setStageDataB(null);
        } else {
          setStageDataB(res?.data || null);
        }
      })
      .catch((err) => {
        if (!controller.signal.aborted && err?.name !== "AbortError") {
          setStageErrB(translateBackendMessage(err?.message || "تعذّر تحميل بيانات المرحلة."));
        }
      });
    return () => controller.abort();
  }, [detailB, methodB]);

  const framesA = useMemo(() => {
    if (!stageDataA) return [];
    return detailA?.pipeline_id === "pipeline_a_v5"
      ? stageDataA.frames || []
      : stageDataA.counts?.rows || [];
  }, [detailA?.pipeline_id, stageDataA]);

  const framesB = useMemo(() => {
    if (!stageDataB) return [];
    return detailB?.pipeline_id === "pipeline_a_v5"
      ? stageDataB.frames || []
      : stageDataB.counts?.rows || [];
  }, [detailB?.pipeline_id, stageDataB]);

  const maxLen = Math.max(framesA.length, framesB.length);
  const activeIdx = maxLen > 0 ? Math.min(Math.max(0, winIdx), maxLen - 1) : 0;

  const visibleIndices = useMemo(() => {
    const out = [];
    for (let i = 0; i < maxLen; i++) out.push(i);
    return out;
  }, [maxLen]);

  const hasFrameA = Boolean(detailA && methodA && activeIdx < framesA.length);
  const hasFrameB = Boolean(detailB && methodB && activeIdx < framesB.length);

  const {
    heatmapA,
    heatmapB,
    errorA: frameErrA,
    errorB: frameErrB,
    loadingPair,
  } = useSynchronizedHeatmapPair({
    activeIdx,
    totalFrames: maxLen,
    resetKey: `${runAId}::${methodA}::${runBId}::${methodB}`,
    sideA: {
      enabled: hasFrameA,
      label: `${detailA?.run_id || "A"} (${methodA})`,
      url: detailA && methodA
        ? `/api/processing/runs/${encodeURIComponent(detailA.run_id)}/heatmap?method=${encodeURIComponent(methodA)}&frame_index=${activeIdx}`
        : "",
    },
    sideB: {
      enabled: hasFrameB,
      label: `${detailB?.run_id || "B"} (${methodB})`,
      url: detailB && methodB
        ? `/api/processing/runs/${encodeURIComponent(detailB.run_id)}/heatmap?method=${encodeURIComponent(methodB)}&frame_index=${activeIdx}`
        : "",
    },
  });

  useSettledPlayback({
    playing,
    loadingPair,
    visibleIndices,
    setWinIdx,
    playDelayMs,
  });

  const configDiffRows = useMemo(() => {
    if (!detailA || !detailB) return [];
    return computeConfigDiffRows(detailA.config_snapshot, detailB.config_snapshot, {
      pipelineAId: detailA.pipeline_id,
      pipelineBId: detailB.pipeline_id,
      pipelines,
      onlyDiffs: onlyConfigDiffs,
    });
  }, [detailA, detailB, pipelines, onlyConfigDiffs]);

  const metricsComparison = useMemo(() => {
    if (!detailA || !detailB) return null;
    return buildMetricsComparisonRows(detailA, detailB);
  }, [detailA, detailB]);

  const fileParity = useMemo(
    () => computeInputFileParity(detailA, detailB),
    [detailA, detailB]
  );

  const roomA = useMemo(() => buildRoomFromRun(detailA, stageDataA), [detailA, stageDataA]);
  const roomB = useMemo(() => buildRoomFromRun(detailB, stageDataB), [detailB, stageDataB]);
  const roomDimensionMismatch =
    detailA &&
    detailB &&
    (Math.abs(Number(roomA.length) - Number(roomB.length)) > 1e-6 ||
      Math.abs(Number(roomA.width) - Number(roomB.width)) > 1e-6);

  const trailsA = useMemo(
    () => (detailA?.pipeline_id === "pipeline_a_v5" ? buildTrailsUpTo(framesA, activeIdx) : null),
    [detailA?.pipeline_id, framesA, activeIdx]
  );
  const trailsB = useMemo(
    () => (detailB?.pipeline_id === "pipeline_a_v5" ? buildTrailsUpTo(framesB, activeIdx) : null),
    [detailB?.pipeline_id, framesB, activeIdx]
  );

  if (completedRuns.length < 2) {
    return (
      <div className="card">
        <EmptyState
          icon={GitCompare}
          title="يلزم وجود عمليتي معالجة مكتملتين على الأقل للمقارنة"
          description="أكمل عمليتي معالجة (على نفس التجربة أو عبر تجارب وإعدادات مختلفة) ثم عد إلى هنا للمقارنة جنباً إلى جنب."
        />
      </div>
    );
  }

  const availMethodsA = detailA?.pipeline_id === "pipeline_b_comprehensive" ? getCompletedPipelineBMethods(detailA) : [];
  const availMethodsB = detailB?.pipeline_id === "pipeline_b_comprehensive" ? getCompletedPipelineBMethods(detailB) : [];
  const frameCountMismatch = framesA.length > 0 && framesB.length > 0 && framesA.length !== framesB.length;
  const crossPipeline = Boolean(detailA && detailB && detailA.pipeline_id !== detailB.pipeline_id);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {/* Run Selectors Header */}
      <div className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="card-header" style={{ marginBottom: 0 }}>
          <div>
            <h3 className="card-title">
              <GitCompare size={17} /> مقارنة تشغيلين جنباً إلى جنب
            </h3>
            <div className="card-subtitle">
              مقارنة فروق الإعدادات، مقاييس الأداء، والخرائط الحرارية المتزامنة دون إعادة حساب أي قيم
            </div>
          </div>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              setPlaying(false);
              setRunAId(runBId);
              setRunBId(runAId);
            }}
            title="تبديل التشغيل أ بالتشغيل ب"
          >
            <ArrowLeftRight size={13} /> تبديل الجانبين
          </button>
        </div>

        <div className="grid-2">
          <div className="section-block" style={{ gap: 8 }}>
            <label className="field-label" htmlFor="compare-run-a-select">التشغيل الأول (أ)</label>
            <select
              id="compare-run-a-select"
              className="select"
              aria-label="اختيار التشغيل الأول للمقارنة"
              value={runAId}
              onChange={(e) => {
                setPlaying(false);
                setWinIdx(0);
                setRunAId(e.target.value);
              }}
            >
              {completedRuns.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.experiment_label || r.experiment_id} · {r.run_id} ({r.pipeline_id === "pipeline_a_v5" ? "V5" : "Pipeline B"})
                </option>
              ))}
            </select>
            {detailA && (
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                <StatusBadge status={detailA.status} />
                <span className="badge badge-neutral">{translatePipelineName(detailA.pipeline_id)}</span>
                <span className="field-hint mono" dir="ltr">
                  {formatDateTime(detailA.created_at)}
                </span>
              </div>
            )}
          </div>

          <div className="section-block" style={{ gap: 8 }}>
            <label className="field-label" htmlFor="compare-run-b-select">التشغيل الثاني (ب)</label>
            <select
              id="compare-run-b-select"
              className="select"
              aria-label="اختيار التشغيل الثاني للمقارنة"
              value={runBId}
              onChange={(e) => {
                setPlaying(false);
                setWinIdx(0);
                setRunBId(e.target.value);
              }}
            >
              {completedRuns.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.experiment_label || r.experiment_id} · {r.run_id} ({r.pipeline_id === "pipeline_a_v5" ? "V5" : "Pipeline B"})
                </option>
              ))}
            </select>
            {detailB && (
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                <StatusBadge status={detailB.status} />
                <span className="badge badge-neutral">{translatePipelineName(detailB.pipeline_id)}</span>
                <span className="field-hint mono" dir="ltr">
                  {formatDateTime(detailB.created_at)}
                </span>
              </div>
            )}
          </div>
        </div>

        {runAId === runBId && (
          <AlertBanner type="warning">
            تم اختيار نفس التشغيل (<span className="mono" dir="ltr">{runAId}</span>) في الجانبين؛ اختر تشغيلاً مختلفاً لعرض الفروق.
          </AlertBanner>
        )}
        {crossPipeline && (
          <AlertBanner type="info">
            تنبيه مقارنة عبر مسارين مختلفين: التشغيل الأول يستخدم <strong>{translatePipelineName(detailA.pipeline_id)}</strong> والتشغيل الثاني يستخدم <strong>{translatePipelineName(detailB.pipeline_id)}</strong>؛ تختلف تعريفات النوافذ الزمنية وقيم الشدة اللونية بين المسارين.
          </AlertBanner>
        )}
        {fileParity.summaryAr && (
          <div className="field-hint">{fileParity.summaryAr}</div>
        )}
        {detailError && <AlertBanner type="danger">{translateBackendMessage(detailError)}</AlertBanner>}
      </div>

      {loadingDetails ? (
        <div className="card">
          <LoadingState label="جاري تحميل بيانات التشغيلين للمقارنة..." />
        </div>
      ) : detailA && detailB ? (
        <>
          {/* Section A: Configuration Diff Table */}
          <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div className="card-header" style={{ marginBottom: 0 }}>
              <div>
                <h3 className="card-title">
                  <Sliders size={16} /> جدول فروق الإعدادات والمعاملات
                </h3>
                <div className="card-subtitle">
                  مقارنة لقطات الإعداد المحفوظة (<span className="mono" dir="ltr">config_snapshot</span>) مع تمييز كل معامل مختلف
                </div>
              </div>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12.5, cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={onlyConfigDiffs}
                  onChange={(e) => setOnlyConfigDiffs(e.target.checked)}
                />
                <span>إظهار المعاملات المختلفة فقط</span>
              </label>
            </div>

            {configDiffRows.length === 0 ? (
              <AlertBanner type="success">
                لا توجد أي فروق في المعاملات المحفوظة بين التشغيلين.
              </AlertBanner>
            ) : (
              <div className="table-wrap" style={{ maxHeight: 360, overflowY: "auto" }}>
                <table>
                  <thead>
                    <tr>
                      <th>المعامل</th>
                      <th>المفتاح</th>
                      <th>التشغيل أ (<span className="mono" dir="ltr">{detailA.run_id}</span>)</th>
                      <th>التشغيل ب (<span className="mono" dir="ltr">{detailB.run_id}</span>)</th>
                      <th>الحالة</th>
                    </tr>
                  </thead>
                  <tbody>
                    {configDiffRows.map((row) => (
                      <tr key={row.key} className={row.differs ? "row-selected" : undefined}>
                        <td style={{ fontWeight: row.differs ? 600 : 400 }}>
                          {row.label}
                          {row.unit ? <span className="field-hint mono" dir="ltr"> ({row.unit})</span> : null}
                        </td>
                        <td className="mono" dir="ltr" style={{ fontSize: 11.5 }}>{row.key}</td>
                        <td className="mono" dir="ltr" style={{ fontSize: 12 }}>{row.formattedA}</td>
                        <td className="mono" dir="ltr" style={{ fontSize: 12 }}>{row.formattedB}</td>
                        <td>
                          <span className={`badge ${row.differs ? "badge-warning" : "badge-neutral"}`}>
                            {row.differs ? "مختلف" : "متطابق"}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Section B: Key Metrics Comparison */}
          {metricsComparison && (
            <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div className="card-header" style={{ marginBottom: 0 }}>
                <div>
                  <h3 className="card-title">
                    <Activity size={16} /> مقارنة المقاييس الرئيسية والفروق (Δ)
                  </h3>
                  <div className="card-subtitle">
                    {metricsComparison.crossPipeline
                      ? "مقارنة المؤشرات التشغيلية المشتركة عبر المسارين مع الحفاظ على استقلال مقاييس كل مسار"
                      : "مقارنة مباشرة لمخرجات التشغيلين مع حساب الفارق (التشغيل ب − التشغيل أ)"}
                  </div>
                </div>
              </div>

              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>المقياس</th>
                      <th>التشغيل أ</th>
                      <th>التشغيل ب</th>
                      <th>الفارق (ب − أ)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {metricsComparison.rows.map((r) => (
                      <tr key={r.id}>
                        <td style={{ fontWeight: 600 }}>{r.label}</td>
                        <td className="mono" dir="ltr">{r.formattedA}</td>
                        <td className="mono" dir="ltr">{r.formattedB}</td>
                        <td>
                          <span
                            className={`badge mono ${
                              r.deltaSign === "pos"
                                ? "badge-info"
                                : r.deltaSign === "neg"
                                  ? "badge-warning"
                                  : "badge-neutral"
                            }`}
                            dir="ltr"
                          >
                            {r.deltaText}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Section C: Synchronized Heatmaps */}
          <div className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
              <div>
                <h3 className="card-title">
                  <Columns size={16} /> الخرائط الحرارية المتزامنة
                </h3>
                <div className="card-subtitle">
                  استعراض متزامن عبر <span className="mono" dir="ltr">/heatmap</span> مع الحفاظ على مقياس Inferno والهندسة المستقلة لكل تشغيل
                </div>
              </div>
              {maxLen > 0 && (
                <span className="mono field-hint" dir="ltr">
                  إطار {activeIdx + 1}/{maxLen}
                </span>
              )}
            </div>

            {roomDimensionMismatch && (
              <AlertBanner type="warning">
                تختلف أبعاد الغرفة بين التشغيل أ (<span className="mono" dir="ltr">{roomA.length}×{roomA.width}m</span>) والتشغيل ب (<span className="mono" dir="ltr">{roomB.length}×{roomB.width}m</span>) — يُعرض كل تشغيل بأبعاده ومواقعه المستقلة.
              </AlertBanner>
            )}

            {frameCountMismatch && (
              <AlertBanner type="info">
                عدد الإطارات غير متطابق (التشغيل أ: <span className="mono" dir="ltr">{framesA.length}</span> إطار · التشغيل ب: <span className="mono" dir="ltr">{framesB.length}</span> إطار) — يتوقف التشغيل الأقصى عند نهايته مع إشعار واضح للجانب الأقصر.
              </AlertBanner>
            )}

            <SynchronizedPlaybackControls
              visibleIndices={visibleIndices}
              activeIdx={activeIdx}
              maxLen={maxLen}
              playing={playing}
              playDelayMs={playDelayMs}
              onTogglePlay={() => setPlaying((p) => !p)}
              onReset={() => {
                setPlaying(false);
                setWinIdx(0);
              }}
              onSelectIndex={(nextIdx) => {
                setPlaying(false);
                setWinIdx(nextIdx);
              }}
              onChangeSpeed={(ms) => setPlayDelayMs(ms)}
              sliderAriaLabel="مؤشر الإطار المتزامن بين التشغيلين"
              speedAriaLabel="سرعة التشغيل المتزامن بين التشغيلين"
            />

            <div className="grid-2" style={{ alignItems: "start" }}>
              <SynchronizedHeatmapCard
                title={`أ: ${detailA.experiment_label || detailA.run_id}`}
                subtitle={detailA.run_id}
                methodLabel={methodA || (detailA.pipeline_id === "pipeline_a_v5" ? "v5" : "")}
                threshold={stageDataA?.threshold}
                room={roomA}
                heatmap={heatmapA}
                vmax={detailA.pipeline_id === "pipeline_a_v5" ? heatmapA?.vmax || 1.0 : heatmapA?.max_val}
                activeIdx={activeIdx}
                totalFrames={framesA.length}
                countsRow={detailA.pipeline_id === "pipeline_b_comprehensive" && activeIdx < framesA.length ? framesA[activeIdx] : null}
                sourcesRows={stageDataA?.sources?.rows || []}
                linkNames={stageDataA?.link_names || []}
                people={detailA.pipeline_id === "pipeline_a_v5" && activeIdx < framesA.length ? framesA[activeIdx]?.people || [] : null}
                trails={trailsA}
                rawCandidates={detailA.pipeline_id === "pipeline_a_v5" && activeIdx < framesA.length ? framesA[activeIdx]?.raw_candidates || [] : null}
                frameStamp={detailA.pipeline_id === "pipeline_a_v5" && activeIdx < framesA.length ? framesA[activeIdx]?.time_label || "" : ""}
                loading={loadingPair}
                loadingLabel="جاري تحميل خريطة التشغيل الأول..."
                frameError={frameErrA}
                stageError={stageErrA}
                outOfBoundsMessage={`انتهت إطارات التشغيل أ عند الإطار ${framesA.length} (الإجمالي ${framesA.length}، المؤشر الحالي #${activeIdx + 1}).`}
                headerExtra={
                  detailA.pipeline_id === "pipeline_b_comprehensive" && availMethodsA.length > 0 ? (
                    <select
                      className="select"
                      aria-label="نموذج التوطين للتشغيل الأول"
                      style={{ width: "auto", padding: "3px 8px", fontSize: 12 }}
                      value={methodA}
                      onChange={(e) => {
                        setPlaying(false);
                        setMethodA(e.target.value);
                      }}
                    >
                      {availMethodsA.map((m) => (
                        <option key={m} value={m}>{translateMethodName(m)}</option>
                      ))}
                    </select>
                  ) : null
                }
              />

              <SynchronizedHeatmapCard
                title={`ب: ${detailB.experiment_label || detailB.run_id}`}
                subtitle={detailB.run_id}
                methodLabel={methodB || (detailB.pipeline_id === "pipeline_a_v5" ? "v5" : "")}
                threshold={stageDataB?.threshold}
                room={roomB}
                heatmap={heatmapB}
                vmax={detailB.pipeline_id === "pipeline_a_v5" ? heatmapB?.vmax || 1.0 : heatmapB?.max_val}
                activeIdx={activeIdx}
                totalFrames={framesB.length}
                countsRow={detailB.pipeline_id === "pipeline_b_comprehensive" && activeIdx < framesB.length ? framesB[activeIdx] : null}
                sourcesRows={stageDataB?.sources?.rows || []}
                linkNames={stageDataB?.link_names || []}
                people={detailB.pipeline_id === "pipeline_a_v5" && activeIdx < framesB.length ? framesB[activeIdx]?.people || [] : null}
                trails={trailsB}
                rawCandidates={detailB.pipeline_id === "pipeline_a_v5" && activeIdx < framesB.length ? framesB[activeIdx]?.raw_candidates || [] : null}
                frameStamp={detailB.pipeline_id === "pipeline_a_v5" && activeIdx < framesB.length ? framesB[activeIdx]?.time_label || "" : ""}
                loading={loadingPair}
                loadingLabel="جاري تحميل خريطة التشغيل الثاني..."
                frameError={frameErrB}
                stageError={stageErrB}
                outOfBoundsMessage={`انتهت إطارات التشغيل ب عند الإطار ${framesB.length} (الإجمالي ${framesB.length}، المؤشر الحالي #${activeIdx + 1}).`}
                headerExtra={
                  detailB.pipeline_id === "pipeline_b_comprehensive" && availMethodsB.length > 0 ? (
                    <select
                      className="select"
                      aria-label="نموذج التوطين للتشغيل الثاني"
                      style={{ width: "auto", padding: "3px 8px", fontSize: 12 }}
                      value={methodB}
                      onChange={(e) => {
                        setPlaying(false);
                        setMethodB(e.target.value);
                      }}
                    >
                      {availMethodsB.map((m) => (
                        <option key={m} value={m}>{translateMethodName(m)}</option>
                      ))}
                    </select>
                  ) : null
                }
              />
            </div>
          </div>
        </>
      ) : null}
    </div>
  );
}
