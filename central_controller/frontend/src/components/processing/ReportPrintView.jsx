import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import ReactDOM from "react-dom";
import { AlertTriangle, CheckCircle2, FileText, Printer, RefreshCw, ShieldAlert, X } from "lucide-react";
import { apiRequest, fetchAuthorizedBlobUrl } from "../../api/client";
import {
  translateBackendMessage,
  translateFactKey,
  translateMethodName,
  translatePipelineName,
  translateStageName,
  translateStatus,
} from "../../utils/arTranslator";
import { formatDateTime } from "../../utils/formatters";
import { AlertBanner } from "../AlertBanner";
import { LoadingState } from "../LoadingState";
import { StatusBadge } from "../StatusBadge";
import { renderHeatmapSnapshot } from "./HeatmapCanvas";
import { extractHighlightLinks } from "./SynchronizedHeatmapCompare";
import {
  computeNonDefaultOverrides,
  extractRunMetricsSnapshot,
  formatMetricNumber,
} from "./runComparisonUtils";

function formatScaleTick(val) {
  if (!Number.isFinite(val)) return "0";
  if (Math.abs(val) < 1e-9) return "0";
  return Number(val).toFixed(3).replace(/\.?0+$/, "");
}

function selectPeakPipelineBFrameIndex(countsRows = []) {
  if (!Array.isArray(countsRows) || countsRows.length === 0) return 0;
  let bestIdx = 0;
  let bestScore = -Infinity;
  for (let i = 0; i < countsRows.length; i++) {
    const r = countsRows[i] || {};
    const isPerson = r.Period === "PERSON" ? 1 : 0;
    const sources = Number(r.Sources || 0);
    const peak = Number(r.Peak || 0);
    const score = isPerson * 1e6 + sources * 1e3 + peak;
    if (score > bestScore) {
      bestScore = score;
      bestIdx = i;
    }
  }
  return bestIdx;
}

function selectPeakV5FrameIndex(frames = []) {
  if (!Array.isArray(frames) || frames.length === 0) return 0;
  let bestIdx = 0;
  let bestCount = -1;
  for (let i = 0; i < frames.length; i++) {
    const cnt = Array.isArray(frames[i]?.people) ? frames[i].people.length : 0;
    if (cnt > bestCount) {
      bestCount = cnt;
      bestIdx = i;
    }
  }
  return bestIdx;
}

async function convertBlobUrlToDataUrl(blobUrl, signal) {
  if (!blobUrl) return { src: "", converted: false };
  if (typeof Image === "undefined" || typeof document === "undefined") {
    return { src: blobUrl, converted: false };
  }
  return new Promise((resolve) => {
    let settled = false;
    const finish = (res) => {
      if (settled) return;
      settled = true;
      resolve(res);
    };
    const onAbort = () => finish({ src: blobUrl, converted: false });
    if (signal?.aborted) {
      onAbort();
      return;
    }
    signal?.addEventListener?.("abort", onAbort, { once: true });

    const img = new Image();
    img.onload = async () => {
      try {
        if (typeof img.decode === "function") {
          await img.decode().catch(() => {});
        }
        const w = img.naturalWidth || img.width || 0;
        const h = img.naturalHeight || img.height || 0;
        if (w > 0 && h > 0) {
          const canvas = document.createElement("canvas");
          canvas.width = w;
          canvas.height = h;
          const ctx = canvas.getContext("2d");
          if (ctx && typeof ctx.drawImage === "function" && typeof canvas.toDataURL === "function") {
            ctx.drawImage(img, 0, 0);
            const dataUrl = canvas.toDataURL("image/png");
            if (dataUrl && dataUrl.startsWith("data:")) {
              finish({ src: dataUrl, converted: true });
              return;
            }
          }
        }
      } catch {
        // Fallback to blobUrl
      }
      finish({ src: blobUrl, converted: false });
    };
    img.onerror = () => finish({ src: blobUrl, converted: false });
    img.src = blobUrl;
  });
}

function ColorbarPrintPreview({ scaleBounds, label }) {
  if (!scaleBounds) return null;
  return (
    <div className="heatmap-colorbar" style={{ maxWidth: 420 }}>
      {label && (
        <span className="field-hint" style={{ whiteSpace: "nowrap" }}>
          {label}:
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
  );
}

const METHODOLOGY_LIMITATIONS = [
  {
    title: "حساسية المسارات المتعددة والبيئة (RSSI Multipath & Environment)",
    body: "تتأثر قياسات قوة الإشارة (RSSI) بظاهرة تعدد المسارات والانعكاسات عن الجدران والأثاث والأجسام المعدنية والتغيرات الحرارية/البشرية المحيطة، ما قد يولّد تذبذباً غير خطي في القراءات.",
  },
  {
    title: "حدود التغطية الهندسية وعتبة الروابط (Coverage & min_valid_links)",
    body: "لا يمكن كشف أو فصل أهداف في المناطق العمياء التي لا يعبرها عدد كافٍ من الروابط المستقلة؛ كما يشترط المسار ب توافر الحد الأدنى للروابط الصالحة (min_valid_links، الافتراضي 18) لاعتماد النافذة.",
  },
  {
    title: "افتراضات المعايرة والفترات الزمنية (Calibration & Period Assumptions)",
    body: "تعتمد جودة الكشف وتقدير الضوضاء والعتبات على ثبات البيئة وخلو الغرفة من الحركة أثناء فترتي المرجع (REF / REFERENCE) والفراغ (EMPTY)؛ وأي تداخل بشري في تلك الفترات ينحاز بالعتبات.",
  },
  {
    title: "عدم يقين الاستنتاج بدون كاميرا (Camera-Free Inference Uncertainty)",
    body: "الاستدلال عبر Wi-Fi يقدّر مواضع التوهين المكاني والاحتمالات الهندسية دون إثبات بصري، ولا يقطع بهوية الأشخاص أو دقة الإحداثيات المطلقة دون مقارنة بمرجع خارجي (Ground Truth) متزامن.",
  },
];

export function ReportPrintView({
  run,
  pipelines = [],
  onClose,
  inline = false,
}) {
  const [phase, setPhase] = useState("preparing"); // "preparing" | "decoding" | "ready"
  const [reportData, setReportData] = useState(null);
  const [fatalError, setFatalError] = useState("");
  const [reloadTick, setReloadTick] = useState(0);

  const sheetRef = useRef(null);
  const prepSeqRef = useRef(0);
  const blobUrlsRef = useRef(new Set());

  const revokeTrackedBlobUrls = useCallback(() => {
    for (const u of blobUrlsRef.current) {
      try {
        URL.revokeObjectURL(u);
      } catch {
        // ignore revoke failures
      }
    }
    blobUrlsRef.current.clear();
  }, []);

  useEffect(() => {
    if (!run?.run_id) return;
    const reqSeq = ++prepSeqRef.current;
    const controller = new AbortController();
    revokeTrackedBlobUrls();
    setPhase("preparing");
    setFatalError("");
    setReportData(null);

    const fetchAuthorizedPng = async (relPath, title) => {
      const url = `/api/processing/runs/${encodeURIComponent(run.run_id)}/media/${relPath}`;
      try {
        const blobUrl = await fetchAuthorizedBlobUrl(url);
        if (controller.signal.aborted || prepSeqRef.current !== reqSeq) {
          try { URL.revokeObjectURL(blobUrl); } catch {}
          return { title, relPath, src: "", error: "أُلغي التحميل" };
        }
        blobUrlsRef.current.add(blobUrl);
        const conv = await convertBlobUrlToDataUrl(blobUrl, controller.signal);
        if (conv.converted) {
          blobUrlsRef.current.delete(blobUrl);
          try { URL.revokeObjectURL(blobUrl); } catch {}
        }
        return { title, relPath, src: conv.src, error: "" };
      } catch (err) {
        return {
          title,
          relPath,
          src: "",
          error: translateBackendMessage(err?.message || "تعذّر تحميل الشكل التوضيحي."),
        };
      }
    };

    const prepare = async () => {
      let detail = run;
      try {
        const fetchedRun = await apiRequest(
          `/api/processing/runs/${encodeURIComponent(run.run_id)}`,
          { signal: controller.signal }
        );
        if (fetchedRun?.run_id) detail = fetchedRun;
      } catch (err) {
        if (controller.signal.aborted) return;
        if (!detail?.stages) {
          setFatalError(translateBackendMessage(err?.message || "تعذّر تحميل بيانات التشغيل."));
          setPhase("ready");
          return;
        }
      }

      if (controller.signal.aborted || prepSeqRef.current !== reqSeq) return;

      const cfg = detail.config_snapshot || {};
      const tz = cfg.tz || "Etc/GMT-3";
      const completedStageIds = new Set(
        (detail.stages || []).filter((s) => s.status === "Completed").map((s) => s.stage_id)
      );

      // 1. Quality Check (graceful fallback on 400/404 if source files moved/deleted)
      const fetchQuality = async () => {
        if (!detail.experiment_id) {
          return { available: false, reason: "لا يوجد معرّف تجربة مرتبط لطلب فحص الجودة." };
        }
        const params = new URLSearchParams();
        if (detail.pipeline_id) params.set("target_pipeline", detail.pipeline_id);
        if (tz) params.set("tz", tz);
        for (const f of detail.input_files || []) {
          if (f?.file_path) params.append("file_path", f.file_path);
        }
        try {
          const qc = await apiRequest(
            `/api/processing/experiments/${encodeURIComponent(detail.experiment_id)}/quality-check?${params.toString()}`,
            { signal: controller.signal }
          );
          return { available: true, report: qc, reason: "" };
        } catch (err) {
          return {
            available: false,
            report: null,
            reason: "ملخص فحص الجودة بعد التسجيل غير متاح حالياً (قد تكون ملفات المصدر نُقلت أو حُذفت أو عُدّلت).",
            detail: translateBackendMessage(err?.message || ""),
          };
        }
      };

      // 2. Stage payloads
      const fetchStageSafe = async (stageId) => {
        if (!completedStageIds.has(stageId)) return null;
        try {
          return await apiRequest(
            `/api/processing/runs/${encodeURIComponent(detail.run_id)}/stages/${encodeURIComponent(stageId)}`,
            { signal: controller.signal }
          );
        } catch {
          return null;
        }
      };

      const isV5 = detail.pipeline_id === "pipeline_a_v5";
      const stageIdsToFetch = isV5
        ? ["v5_load_prepare", "v5_detector_calibration", "v5_z_scoring", "v5_joint_tracking", "v5_results_export"]
        : [
            "load_data",
            "raw_analysis",
            "link_quality_analysis",
            "detection_analysis",
            "diagnostics",
            "original_localization",
            "improved_localization",
            "localization_comparison",
            "offline_tracking",
            "final_report",
          ];

      const [qcSettled, ...stageSettleds] = await Promise.allSettled([
        fetchQuality(),
        ...stageIdsToFetch.map((sid) => fetchStageSafe(sid)),
      ]);

      if (controller.signal.aborted || prepSeqRef.current !== reqSeq) return;

      const quality =
        qcSettled.status === "fulfilled"
          ? qcSettled.value
          : { available: false, report: null, reason: "فحص الجودة غير متاح." };

      const stagesMap = {};
      stageIdsToFetch.forEach((sid, idx) => {
        const res = stageSettleds[idx];
        if (res?.status === "fulfilled" && res.value) {
          stagesMap[sid] = res.value;
        }
      });

      // 3. Room Geometry Snapshot (2x crisp light-paper schematic)
      const roomSnapshot = renderHeatmapSnapshot({
        roomLength: Number(cfg.room_length) || 5,
        roomWidth: Number(cfg.room_width) || 8,
        cellSize: Number(cfg.cell_size) || 1,
        devices: cfg.devices || {},
        dpr: 2,
        themeOverride: "light",
        height: 320,
      });

      // 4. Heatmaps & Tracking Canvas Snapshots + Authorized Static PNG Artifacts
      const heatmapSnapshots = [];
      const artifactTasks = [];
      let gifSuppressedNotice = "";

      if (isV5) {
        const calib = stagesMap.v5_detector_calibration?.data;
        const track = stagesMap.v5_joint_tracking?.data;
        const expData = stagesMap.v5_results_export?.data;
        if (expData?.artifacts?.tracking_gif) {
          gifSuppressedNotice =
            "ملاحظة: يتوفر ملف الحركة (tracking_v5.gif) في العرض التفاعلي؛ اعتمد التقرير لقطة خريطة حرارية ثابتة بدقة 2× لضمان وضوح الطباعة.";
        }

        if (calib?.grid?.coverage) {
          const covSnap = renderHeatmapSnapshot({
            roomLength: calib.room?.length || cfg.room_length || 5,
            roomWidth: calib.room?.width || cfg.room_width || 8,
            cellSize: cfg.cell_size || 1,
            devices: calib.devices || cfg.devices || {},
            heatmap: calib.grid.coverage,
            dpr: 2,
            themeOverride: "light",
            height: 310,
          });
          heatmapSnapshots.push({
            id: "v5-coverage",
            title: "التغطية الهندسية للروابط (V5)",
            subtitle: `روابط فعالة: ${calib.auto_parameters?.link_count ?? "—"}`,
            colorLabel: "عدد الروابط",
            ...covSnap,
          });
        }

        const frames = track?.frames || [];
        if (frames.length > 0) {
          const peakIdx = selectPeakV5FrameIndex(frames);
          try {
            const hm = await apiRequest(
              `/api/processing/runs/${encodeURIComponent(detail.run_id)}/heatmap?method=v5&frame_index=${peakIdx}`,
              { signal: controller.signal }
            );
            const trails = {};
            const start = Math.max(0, peakIdx - 30);
            for (let j = start; j <= peakIdx; j++) {
              for (const p of frames[j]?.people || []) {
                if (!trails[p.person]) trails[p.person] = [];
                trails[p.person].push({ x: p.x, y: p.y });
              }
            }
            const frame = frames[peakIdx];
            const trackSnap = renderHeatmapSnapshot({
              roomLength: track.room?.length || cfg.room_length || 5,
              roomWidth: track.room?.width || cfg.room_width || 8,
              cellSize: cfg.cell_size || 1,
              devices: track.devices || cfg.devices || {},
              heatmap: hm?.values,
              vmax: hm?.vmax || 1.0,
              people: frame?.people || [],
              trails,
              sources: (frame?.raw_candidates || []).map((c, idx) => ({
                x: c[0],
                y: c[1],
                label: `c${idx + 1}`,
                color: "rgba(255,255,255,0.45)",
              })),
              dpr: 2,
              themeOverride: "light",
              height: 330,
            });
            heatmapSnapshots.push({
              id: "v5-tracking",
              title: `ذروة التتبع المشترك (V5) — ${frame?.time_label || `#${peakIdx + 1}`}`,
              subtitle: `إطار ${peakIdx + 1}/${frames.length} · أشخاص: ${frame?.people?.length ?? 0}`,
              colorLabel: "مقياس V5",
              ...trackSnap,
            });
          } catch (err) {
            heatmapSnapshots.push({
              id: "v5-tracking-err",
              title: "خريطة ذروة التتبع المشترك (V5)",
              error: translateBackendMessage(err?.message || "تعذّر تحميل الخريطة الحرارية."),
            });
          }
        }
      } else {
        // Pipeline B snapshots
        const methodPairs = [
          { method: "Original", stageKey: "original_localization" },
          { method: "Improved", stageKey: "improved_localization" },
        ];

        const hmPromises = methodPairs.map(async ({ method, stageKey }) => {
          const stData = stagesMap[stageKey]?.data;
          const countsRows = stData?.counts?.rows || [];
          if (!stData || countsRows.length === 0) return null;
          const peakIdx = selectPeakPipelineBFrameIndex(countsRows);
          const row = countsRows[peakIdx];
          const winSources = (stData.sources?.rows || []).filter((s) => s.Start === row?.Start);
          const highlightLinks = extractHighlightLinks(winSources, stData.link_names || []);
          try {
            const hm = await apiRequest(
              `/api/processing/runs/${encodeURIComponent(detail.run_id)}/heatmap?method=${encodeURIComponent(method)}&frame_index=${peakIdx}`,
              { signal: controller.signal }
            );
            const snap = renderHeatmapSnapshot({
              roomLength: stData.room?.length || cfg.room_length || 5,
              roomWidth: stData.room?.width || cfg.room_width || 8,
              cellSize: stData.room?.cell_size || cfg.cell_size || 1,
              devices: stData.room?.devices || cfg.devices || {},
              heatmap: hm?.values,
              vmax: hm?.max_val,
              sources: winSources,
              highlightLinks,
              dpr: 2,
              themeOverride: "light",
              height: 320,
            });
            return {
              id: `pb-${method}`,
              title: `${translateMethodName(method)} — ${String(row?.Start || "").slice(0, 19)}`,
              subtitle: `نافذة ${peakIdx + 1}/${countsRows.length} · ${row?.Period || ""} · مصادر: ${row?.Sources ?? 0}`,
              colorLabel: `مقياس ${translateMethodName(method)}`,
              ...snap,
            };
          } catch (err) {
            return {
              id: `pb-${method}-err`,
              title: `خريطة ${translateMethodName(method)}`,
              error: translateBackendMessage(err?.message || "تعذّر تحميل الخريطة الحرارية."),
            };
          }
        });

        const hmResults = await Promise.allSettled(hmPromises);
        for (const r of hmResults) {
          if (r.status === "fulfilled" && r.value) heatmapSnapshots.push(r.value);
        }

        // Offline tracking schematic snapshot (light-paper background)
        const offData = stagesMap.offline_tracking?.data;
        if (offData?.methods) {
          const mKey = offData.methods.Improved ? "Improved" : Object.keys(offData.methods)[0];
          const pts = mKey ? offData.methods[mKey]?.points?.rows || [] : [];
          if (pts.length > 0) {
            const byTrack = {};
            for (const p of pts) {
              if (!byTrack[p.Track]) byTrack[p.Track] = [];
              byTrack[p.Track].push({ x: p.Xs ?? p.X, y: p.Ys ?? p.Y });
            }
            const tracks = Object.entries(byTrack).map(([label, points]) => ({ label, points }));
            const offSnap = renderHeatmapSnapshot({
              roomLength: offData.room?.length || cfg.room_length || 5,
              roomWidth: offData.room?.width || cfg.room_width || 8,
              cellSize: cfg.cell_size || 1,
              devices: offData.room?.devices || cfg.devices || {},
              tracks,
              dpr: 2,
              themeOverride: "light",
              height: 310,
            });
            heatmapSnapshots.push({
              id: "pb-offline-tracks",
              title: `مسارات التتبع غير المتصل (${translateMethodName(mKey)})`,
              subtitle: `عدد المسارات: ${tracks.length}`,
              ...offSnap,
            });
          }
        }

        // Static PNG backend artifacts (strictly .png, skipping .gif)
        const candidateArtifacts = [
          { stage: "localization_comparison", key: "comparison_png", title: "مقارنة عدد القمم المتزامنة" },
          { stage: "detection_analysis", key: "detection_png", title: "منحنيات الكشف (EMPTY مقابل PERSON)" },
          { stage: "link_quality_analysis", key: "link_quality_png", title: "ترتيب الروابط حسب الجودة" },
          { stage: "diagnostics", key: "spatial_diag_png", title: "التشخيص المكاني للروابط" },
          { stage: "raw_analysis", key: "raw_overview_png", title: "نظرة عامة على البيانات الخام" },
        ];
        for (const item of candidateArtifacts) {
          const rel = stagesMap[item.stage]?.artifacts?.[item.key];
          if (rel && /\.png$/i.test(rel)) {
            artifactTasks.push(fetchAuthorizedPng(rel, item.title));
          }
        }
      }

      const artifactSettleds = await Promise.allSettled(artifactTasks);
      const artifactImages = artifactSettleds
        .filter((r) => r.status === "fulfilled" && r.value)
        .map((r) => r.value);

      if (controller.signal.aborted || prepSeqRef.current !== reqSeq) return;

      setReportData({
        detail,
        quality,
        stagesMap,
        roomSnapshot,
        heatmapSnapshots,
        artifactImages,
        gifSuppressedNotice,
        generatedAt: new Date().toISOString(),
      });
      setPhase("decoding");
    };

    prepare();

    return () => {
      controller.abort();
      revokeTrackedBlobUrls();
    };
  }, [run, reloadTick, revokeTrackedBlobUrls]);

  // Ensure fonts & every embedded <img> decoded before enabling print
  useEffect(() => {
    if (phase !== "decoding" || !reportData) return;
    let active = true;
    const waitDecode = async () => {
      try {
        if (typeof document !== "undefined" && document.fonts?.ready) {
          await document.fonts.ready.catch(() => {});
        }
        const rootEl = sheetRef.current;
        const imgs = rootEl && typeof rootEl.querySelectorAll === "function"
          ? Array.from(rootEl.querySelectorAll("img") || [])
          : [];
        await Promise.allSettled(
          imgs.map((img) => {
            if (typeof img?.decode === "function") {
              return img.decode().catch(() => {});
            }
            return Promise.resolve();
          })
        );
        if (typeof window !== "undefined" && typeof window.requestAnimationFrame === "function") {
          await new Promise((r) => window.requestAnimationFrame(() => window.requestAnimationFrame(r)));
        }
      } finally {
        if (active) setPhase("ready");
      }
    };
    waitDecode();
    return () => {
      active = false;
    };
  }, [phase, reportData]);

  const detail = reportData?.detail || run;
  const pipelineMeta = useMemo(
    () => (pipelines || []).find((p) => p.pipeline_id === detail?.pipeline_id) || null,
    [pipelines, detail?.pipeline_id]
  );

  const overrides = useMemo(
    () => computeNonDefaultOverrides(detail?.config_snapshot || {}, pipelineMeta),
    [detail?.config_snapshot, pipelineMeta]
  );

  const runMetrics = useMemo(
    () =>
      reportData
        ? extractRunMetricsSnapshot(detail, {
            calib: reportData.stagesMap?.v5_detector_calibration?.data,
            export: reportData.stagesMap?.v5_results_export?.data,
            orig: reportData.stagesMap?.original_localization?.data,
            impr: reportData.stagesMap?.improved_localization?.data,
            finalReport: reportData.stagesMap?.final_report?.data,
          })
        : {},
    [reportData, detail]
  );

  const stageLimitations = useMemo(() => {
    if (!reportData) return [];
    const list = [];
    const v5Lim = reportData.stagesMap?.v5_results_export?.data?.limitations;
    const pbLim = reportData.stagesMap?.final_report?.data?.limitations;
    if (Array.isArray(v5Lim)) list.push(...v5Lim);
    if (Array.isArray(pbLim)) list.push(...pbLim);
    return list;
  }, [reportData]);

  const stageWarnings = useMemo(() => {
    const w = reportData?.stagesMap?.final_report?.data?.warnings;
    return Array.isArray(w) ? w : [];
  }, [reportData]);

  const devicesList = useMemo(() => {
    const devs = detail?.config_snapshot?.devices || {};
    return Object.entries(devs).sort((a, b) => a[0].localeCompare(b[0], undefined, { numeric: true }));
  }, [detail?.config_snapshot?.devices]);

  const isReady = phase === "ready";

  const content = (
    <div className="vtw-print-portal" role="dialog" aria-modal="true" aria-label="معاينة التقرير العربي للطباعة">
      {/* Screen-only Print Toolbar */}
      <div className="vtw-print-toolbar no-print">
        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <FileText size={18} />
          <strong>معاينة التقرير العلمي العربي (جاهز للتصدير PDF)</strong>
          {!isReady && (
            <span className="badge badge-info">
              {phase === "decoding" ? "جاري تهيئة الرسوم والصور للطباعة..." : "جاري تجهيز بيانات التقرير..."}
            </span>
          )}
          {isReady && (
            <span className="badge badge-success">
              <CheckCircle2 size={12} /> جاهز للطباعة بدون عناصر فارغة
            </span>
          )}
        </div>
        <div className="row-actions">
          <button
            type="button"
            className="btn btn-sm"
            disabled={!isReady}
            onClick={() => setReloadTick((t) => t + 1)}
          >
            <RefreshCw size={13} /> تحديث
          </button>
          <button
            type="button"
            className="btn btn-sm btn-primary"
            disabled={!isReady}
            onClick={() => {
              if (typeof window !== "undefined" && typeof window.print === "function") {
                window.print();
              }
            }}
          >
            <Printer size={14} /> طباعة / حفظ كـ PDF
          </button>
          <button type="button" className="btn btn-sm" onClick={onClose}>
            <X size={14} /> إغلاق
          </button>
        </div>
      </div>

      <div className="vtw-print-sheet" ref={sheetRef}>
        {/* Title Banner */}
        <header className="vtw-print-header">
          <div>
            <h1 style={{ margin: 0, fontSize: 20, fontWeight: 700, color: "#0f172a" }}>
              تقرير التحليل والتوطين اللاسلكي — الرؤية عبر الواي فاي
            </h1>
            <div style={{ fontSize: 13, color: "#334155", marginTop: 4 }}>
              {detail?.experiment_label || detail?.experiment_id} ·{" "}
              <span>{translatePipelineName(detail?.pipeline_id)}</span>
            </div>
          </div>
          <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 4 }}>
            <StatusBadge status={detail?.status || "Completed"} />
            <span className="mono field-hint" dir="ltr" style={{ fontSize: 11.5 }}>
              {detail?.run_id}
            </span>
            {reportData?.generatedAt && (
              <span className="field-hint" style={{ fontSize: 11 }}>
                تاريخ التصدير: <span className="mono" dir="ltr">{formatDateTime(reportData.generatedAt)}</span>
              </span>
            )}
          </div>
        </header>

        {fatalError && <AlertBanner type="danger">{fatalError}</AlertBanner>}

        {!reportData && !fatalError && (
          <LoadingState label="جاري تجميع نتائج المراحل، فحص الجودة، واللقطات الحرارية..." />
        )}

        {reportData && (
          <>
            {/* 1. Run Metadata & Traceability */}
            <section className="vtw-print-section">
              <h2 className="vtw-print-section-title">1. بيانات التشغيل والتتبع المرجعي</h2>
              <div className="kv-grid">
                <div className="kv-item">
                  <span className="kv-label">معرّف التشغيل</span>
                  <span className="kv-value mono" dir="ltr">{detail.run_id}</span>
                </div>
                <div className="kv-item">
                  <span className="kv-label">التجربة</span>
                  <span className="kv-value">{detail.experiment_label || detail.experiment_id}</span>
                </div>
                <div className="kv-item">
                  <span className="kv-label">المسار والإصدار</span>
                  <span className="kv-value">
                    {translatePipelineName(detail.pipeline_id)} (<span className="mono" dir="ltr">v{detail.pipeline_version}</span>)
                  </span>
                </div>
                <div className="kv-item">
                  <span className="kv-label">الحالة والمدة</span>
                  <span className="kv-value">
                    {translateStatus(detail.status)} ·{" "}
                    <span className="mono" dir="ltr">
                      {detail.duration_seconds !== null && detail.duration_seconds !== undefined
                        ? `${Number(detail.duration_seconds).toFixed(2)} s`
                        : "—"}
                    </span>
                  </span>
                </div>
                <div className="kv-item">
                  <span className="kv-label">المنفّذ</span>
                  <span className="kv-value mono" dir="ltr">{detail.started_by || "—"}</span>
                </div>
                <div className="kv-item">
                  <span className="kv-label">توقيت التنفيذ</span>
                  <span className="kv-value mono" dir="ltr" style={{ fontSize: 11.5 }}>
                    {formatDateTime(detail.started_at || detail.created_at)}
                  </span>
                </div>
              </div>

              {Array.isArray(detail.input_files) && detail.input_files.length > 0 && (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>ملف القياس</th>
                        <th>الجهاز</th>
                        <th>الصفوف</th>
                        <th>بصمة SHA-256</th>
                      </tr>
                    </thead>
                    <tbody>
                      {detail.input_files.map((f, idx) => (
                        <tr key={idx}>
                          <td className="mono" dir="ltr" style={{ fontSize: 11.5 }}>{f.filename}</td>
                          <td className="mono" dir="ltr">{f.uploading_device || "—"}</td>
                          <td className="mono" dir="ltr">{f.row_count ?? "—"}</td>
                          <td className="mono" dir="ltr" style={{ fontSize: 11 }}>
                            {f.sha256 ? `${String(f.sha256).slice(0, 16)}…` : "—"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <div className="field-hint">
                الحقيقة المرجعية (Ground Truth):{" "}
                {detail.ground_truth_path ? (
                  <span className="mono" dir="ltr">{detail.ground_truth_path.split(/[\\/]/).pop()}</span>
                ) : (
                  "لم يُرفق ملف مرجعي خارجي لهذا التشغيل."
                )}
              </div>
            </section>

            {/* 2. Room Geometry & TX/RX Layout */}
            <section className="vtw-print-section">
              <h2 className="vtw-print-section-title">2. هندسة الغرفة ومخطط توزيع أجهزة TX/RX</h2>
              <div className="kv-grid">
                <div className="kv-item">
                  <span className="kv-label">أبعاد الغرفة (طول × عرض)</span>
                  <span className="kv-value mono" dir="ltr">
                    {detail.config_snapshot?.room_length ?? "—"} × {detail.config_snapshot?.room_width ?? "—"} m
                  </span>
                </div>
                <div className="kv-item">
                  <span className="kv-label">حجم الخلية المرجعية</span>
                  <span className="kv-value mono" dir="ltr">{detail.config_snapshot?.cell_size ?? 1} m</span>
                </div>
                <div className="kv-item">
                  <span className="kv-label">عدد الأجهزة المعرّفة</span>
                  <span className="kv-value mono" dir="ltr">{devicesList.length}</span>
                </div>
              </div>

              <div className="grid-2" style={{ alignItems: "start" }}>
                {reportData.roomSnapshot?.dataUrl ? (
                  <div className="vtw-print-figure">
                    <strong style={{ fontSize: 12.5 }}>مخطط الغرفة ومواقع المرسلات والمستقبلات</strong>
                    <img src={reportData.roomSnapshot.dataUrl} alt="مخطط هندسة الغرفة وتوزيع أجهزة TX و RX" />
                    <div className="viz-legend">
                      <span className="viz-legend-item">▲ <span className="mono" dir="ltr">TX</span> (مرسل)</span>
                      <span className="viz-legend-item">■ <span className="mono" dir="ltr">RX</span> (مستقبل)</span>
                    </div>
                  </div>
                ) : (
                  <div className="field-hint">تعذّر توليد معاينة مخطط الغرفة.</div>
                )}

                {devicesList.length > 0 && (
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>الجهاز</th>
                          <th>الدور</th>
                          <th>X (م)</th>
                          <th>Y (م)</th>
                        </tr>
                      </thead>
                      <tbody>
                        {devicesList.map(([devId, coords]) => (
                          <tr key={devId}>
                            <td className="mono" dir="ltr" style={{ fontWeight: 600 }}>{devId}</td>
                            <td>{/^tx/i.test(devId) ? "مرسل (TX)" : "مستقبل (RX)"}</td>
                            <td className="mono" dir="ltr">{Array.isArray(coords) ? coords[0] : "—"}</td>
                            <td className="mono" dir="ltr">{Array.isArray(coords) ? coords[1] : "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </section>

            {/* 3. Recording Quality Summary */}
            <section className="vtw-print-section">
              <h2 className="vtw-print-section-title">3. ملخص جودة التسجيل والبيانات</h2>
              {reportData.quality?.available && reportData.quality.report ? (
                (() => {
                  const qr = reportData.quality.report;
                  const qm = qr.metrics || {};
                  return (
                    <>
                      <div className={`alert alert-${qr.badge_variant || "info"}`} style={{ justifyContent: "space-between" }}>
                        <span>{qr.summary_ar}</span>
                        <span className={`badge badge-${qr.badge_variant || "info"}`}>{qr.recommendation_label}</span>
                      </div>
                      <div className="kv-grid">
                        <div className="kv-item">
                          <span className="kv-label">نسبة القراءات المفقودة</span>
                          <span className="kv-value mono" dir="ltr">{qm.missing_rate_pct ?? 0}%</span>
                        </div>
                        <div className="kv-item">
                          <span className="kv-label">نسبة القيم المتكررة</span>
                          <span className="kv-value mono" dir="ltr">{qm.repeat_ratio_pct ?? 0}%</span>
                        </div>
                        <div className="kv-item">
                          <span className="kv-label">الروابط العالقة / الضعيفة</span>
                          <span className="kv-value mono" dir="ltr">
                            {qm.stuck_links_count ?? 0} عالق · {qm.weak_or_unstable_count ?? 0} ضعيف
                          </span>
                        </div>
                        <div className="kv-item">
                          <span className="kv-label">روابط صالحة (عتبة 18)</span>
                          <span className="kv-value mono" dir="ltr">
                            {qm.valid_links_count ?? 0} / {qm.min_valid_links_threshold ?? 18}
                          </span>
                        </div>
                      </div>
                      {Array.isArray(qr.causes) && qr.causes.length > 0 && (
                        <ul style={{ margin: 0, paddingInlineStart: 18, fontSize: 12.5 }}>
                          {qr.causes.map((c, idx) => <li key={idx}>{c}</li>)}
                        </ul>
                      )}
                    </>
                  );
                })()
              ) : (
                <div className="alert alert-info">
                  {reportData.quality?.reason || "ملخص فحص الجودة بعد التسجيل غير متاح لهذه التجربة حالياً."}
                </div>
              )}
            </section>

            {/* 4. Configuration Parameters & Non-Default Overrides */}
            <section className="vtw-print-section">
              <h2 className="vtw-print-section-title">4. الإعدادات الرئيسية والتعديلات عن القيم الافتراضية</h2>
              <div className="kv-grid">
                <div className="kv-item">
                  <span className="kv-label">المنطقة الزمنية / Status</span>
                  <span className="kv-value mono" dir="ltr">
                    {detail.config_snapshot?.tz || "—"} · status_ok={detail.config_snapshot?.status_ok || "—"}
                  </span>
                </div>
                {detail.pipeline_id === "pipeline_a_v5" ? (
                  <>
                    <div className="kv-item">
                      <span className="kv-label">فترة المرجع (REFERENCE)</span>
                      <span className="kv-value mono" dir="ltr" style={{ fontSize: 11.5 }}>
                        {detail.config_snapshot?.reference_start} → {detail.config_snapshot?.reference_end}
                      </span>
                    </div>
                    <div className="kv-item">
                      <span className="kv-label">فترة التحليل (ANALYZE)</span>
                      <span className="kv-value mono" dir="ltr" style={{ fontSize: 11.5 }}>
                        {detail.config_snapshot?.analyze_start} → {detail.config_snapshot?.analyze_end}
                      </span>
                    </div>
                  </>
                ) : (
                  <>
                    <div className="kv-item">
                      <span className="kv-label">التاريخ والفترات (REF / EMPTY / PERSON)</span>
                      <span className="kv-value mono" dir="ltr" style={{ fontSize: 11 }}>
                        {detail.config_snapshot?.day} · REF {detail.config_snapshot?.ref_start}-{detail.config_snapshot?.ref_end} · EMPTY {detail.config_snapshot?.empty_start}-{detail.config_snapshot?.empty_end} · PERSON {detail.config_snapshot?.person_start}-{detail.config_snapshot?.person_end}
                      </span>
                    </div>
                    <div className="kv-item">
                      <span className="kv-label">النموذج المقترح والاستراتيجية</span>
                      <span className="kv-value mono" dir="ltr">
                        {detail.config_snapshot?.improved?.model || "excess"} / {detail.config_snapshot?.improved?.strategy || "soft"} · min_valid_links={detail.config_snapshot?.min_valid_links ?? 18}
                      </span>
                    </div>
                  </>
                )}
              </div>

              {overrides.length === 0 ? (
                <div className="alert alert-success">
                  تم تنفيذ هذا التشغيل بالقيم الافتراضية للمسار دون تعديلات إضافية على المعاملات.
                </div>
              ) : (
                <>
                  <div style={{ fontSize: 12.5, fontWeight: 600 }}>
                    المعاملات المعدّلة عن القيمة الافتراضية (<span className="mono" dir="ltr">{overrides.length}</span>):
                  </div>
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>المعامل</th>
                          <th>المفتاح</th>
                          <th>القيمة المستخدمة</th>
                          <th>القيمة الافتراضية</th>
                          <th>الحالة</th>
                        </tr>
                      </thead>
                      <tbody>
                        {overrides.map((ov) => (
                          <tr key={ov.key} className="row-selected">
                            <td style={{ fontWeight: 600 }}>
                              {ov.label}
                              {ov.unit ? <span className="field-hint mono" dir="ltr"> ({ov.unit})</span> : null}
                            </td>
                            <td className="mono" dir="ltr" style={{ fontSize: 11.5 }}>{ov.key}</td>
                            <td className="mono" dir="ltr" style={{ fontWeight: 600 }}>{ov.currentFormatted}</td>
                            <td className="mono" dir="ltr">{ov.defaultFormatted}</td>
                            <td><span className="badge badge-warning">معدّل عن الافتراضي</span></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
            </section>

            {/* 5. Localization & Tracking Metrics + Visual Snapshots */}
            <section className="vtw-print-section">
              <h2 className="vtw-print-section-title">5. نتائج التوطين والتتبع واللقطات البصرية</h2>

              {detail.pipeline_id === "pipeline_a_v5" ? (
                <>
                  <div className="kv-grid">
                    <div className="kv-item"><span className="kv-label">الصفوف الخام / المحضرة</span><span className="kv-value mono" dir="ltr">{formatMetricNumber(runMetrics.raw_rows, { decimals: 0 })} / {formatMetricNumber(runMetrics.prepared_rows, { decimals: 0 })}</span></div>
                    <div className="kv-item"><span className="kv-label">الروابط الفعالة</span><span className="kv-value mono" dir="ltr">{formatMetricNumber(runMetrics.link_count, { decimals: 0 })}</span></div>
                    <div className="kv-item"><span className="kv-label">المساحة العمياء</span><span className="kv-value mono" dir="ltr">{formatMetricNumber(runMetrics.blind_area_fraction, { isPercent: true, decimals: 1 })}</span></div>
                    <div className="kv-item"><span className="kv-label">الأشخاص المؤكدون (أقصى/وسيط)</span><span className="kv-value mono" dir="ltr">{formatMetricNumber(runMetrics.unique_persons, { decimals: 0 })} ({formatMetricNumber(runMetrics.max_people, { decimals: 0 })} / {formatMetricNumber(runMetrics.median_people, { decimals: 1 })})</span></div>
                    {runMetrics.gt_recall !== null && runMetrics.gt_recall !== undefined && (
                      <div className="kv-item"><span className="kv-label">مطابقة Ground Truth (≤1m)</span><span className="kv-value mono" dir="ltr">Recall {formatMetricNumber(runMetrics.gt_recall, { isPercent: true, decimals: 1 })} · Err {formatMetricNumber(runMetrics.gt_median_err, { unit: "m", decimals: 3 })}</span></div>
                    )}
                  </div>
                  {reportData.gifSuppressedNotice && (
                    <div className="alert alert-info">{reportData.gifSuppressedNotice}</div>
                  )}
                </>
              ) : (
                <>
                  {reportData.stagesMap?.final_report?.data?.facts && (
                    <div className="kv-grid">
                      {Object.entries(reportData.stagesMap.final_report.data.facts).map(([k, v]) => (
                        <div key={k} className="kv-item">
                          <span className="kv-label">{translateFactKey(k)}</span>
                          <span className="kv-value mono" dir="ltr">
                            {v === null || v === undefined ? "—" : typeof v === "number" ? Number(v).toFixed(4).replace(/\.?0+$/, "") : String(v)}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}

                  {(runMetrics.orig_sources !== null || runMetrics.impr_sources !== null) && (
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>المقياس</th>
                            <th>التوطين الأصلي (Original)</th>
                            <th>التوطين المقترح (Improved)</th>
                          </tr>
                        </thead>
                        <tbody>
                          <tr><td>عدد المصادر المكتشفة</td><td className="mono" dir="ltr">{formatMetricNumber(runMetrics.orig_sources, { decimals: 0 })}</td><td className="mono" dir="ltr">{formatMetricNumber(runMetrics.impr_sources, { decimals: 0 })}</td></tr>
                          <tr><td>إنذارات EMPTY الكاذبة</td><td className="mono" dir="ltr">{formatMetricNumber(runMetrics.orig_false_positives, { decimals: 0 })}</td><td className="mono" dir="ltr">{formatMetricNumber(runMetrics.impr_false_positives, { decimals: 0 })}</td></tr>
                          <tr><td>معدل كشف PERSON</td><td className="mono" dir="ltr">{formatMetricNumber(runMetrics.orig_person_rate, { isPercent: true, decimals: 1 })}</td><td className="mono" dir="ltr">{formatMetricNumber(runMetrics.impr_person_rate, { isPercent: true, decimals: 1 })}</td></tr>
                          <tr><td>متوسط درجة القمم</td><td className="mono" dir="ltr">{formatMetricNumber(runMetrics.orig_peak_score, { decimals: 3 })}</td><td className="mono" dir="ltr">{formatMetricNumber(runMetrics.impr_peak_score, { decimals: 3 })}</td></tr>
                          <tr><td>الفصل المكاني (م)</td><td className="mono" dir="ltr">{formatMetricNumber(runMetrics.orig_sep_m, { unit: "m", decimals: 2 })}</td><td className="mono" dir="ltr">{formatMetricNumber(runMetrics.impr_sep_m, { unit: "m", decimals: 2 })}</td></tr>
                          <tr><td>المسارات غير المتصلة / اللحظية</td><td className="mono" dir="ltr">{formatMetricNumber(runMetrics.orig_offline_tracks, { decimals: 0 })} / {formatMetricNumber(runMetrics.orig_online_tracks, { decimals: 0 })}</td><td className="mono" dir="ltr">{formatMetricNumber(runMetrics.impr_offline_tracks, { decimals: 0 })} / {formatMetricNumber(runMetrics.impr_online_tracks, { decimals: 0 })}</td></tr>
                        </tbody>
                      </table>
                    </div>
                  )}

                  {Array.isArray(detail.stages) && detail.stages.length > 0 && (
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>#</th>
                            <th>المرحلة</th>
                            <th>الحالة</th>
                            <th>الزمن (ث)</th>
                          </tr>
                        </thead>
                        <tbody>
                          {detail.stages.map((st) => (
                            <tr key={st.stage_id}>
                              <td className="mono" dir="ltr">{st.stage_order}</td>
                              <td>{translateStageName(st.stage_id, st.stage_name)}</td>
                              <td><StatusBadge status={st.status} /></td>
                              <td className="mono" dir="ltr">
                                {st.duration_seconds !== null && st.duration_seconds !== undefined
                                  ? Number(st.duration_seconds).toFixed(3)
                                  : "—"}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </>
              )}

              {/* Rendered 2x Heatmap & Tracking Snapshots */}
              {reportData.heatmapSnapshots.length > 0 && (
                <div className="grid-2" style={{ alignItems: "start" }}>
                  {reportData.heatmapSnapshots.map((snap) => (
                    <div key={snap.id} className="vtw-print-figure">
                      <strong style={{ fontSize: 12.5 }}>{snap.title}</strong>
                      {snap.subtitle && <span className="field-hint mono" dir="ltr">{snap.subtitle}</span>}
                      {snap.error ? (
                        <div className="alert alert-warning">{snap.error}</div>
                      ) : snap.dataUrl ? (
                        <>
                          <img src={snap.dataUrl} alt={snap.title} />
                          {snap.hasHeatmap && (
                            <ColorbarPrintPreview scaleBounds={snap.scaleBounds} label={snap.colorLabel} />
                          )}
                        </>
                      ) : (
                        <div className="field-hint">تعذّر إنشاء اللقطة البصرية.</div>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {/* Authorized Backend PNG Artifacts */}
              {reportData.artifactImages.length > 0 && (
                <div className="grid-2" style={{ alignItems: "start" }}>
                  {reportData.artifactImages.map((art) => (
                    <div key={art.relPath} className="vtw-print-figure">
                      <strong style={{ fontSize: 12.5 }}>{art.title}</strong>
                      {art.error ? (
                        <div className="field-hint" style={{ color: "#b91c1c" }}>{art.error}</div>
                      ) : art.src ? (
                        <img src={art.src} alt={art.title} />
                      ) : null}
                    </div>
                  ))}
                </div>
              )}
            </section>

            {/* 6. Prominent Inference Limitations Section */}
            <section className="vtw-print-limitations">
              <h2 style={{ margin: 0, fontSize: 15.5, fontWeight: 700, display: "flex", alignItems: "center", gap: 8 }}>
                <ShieldAlert size={18} /> حدود الاستنتاج والقيود المنهجية
              </h2>
              <ul style={{ margin: 0, paddingInlineStart: 20, display: "flex", flexDirection: "column", gap: 6, fontSize: 12.8 }}>
                {METHODOLOGY_LIMITATIONS.map((item) => (
                  <li key={item.title}>
                    <strong>{item.title}:</strong> {item.body}
                  </li>
                ))}
                {stageLimitations.map((lim, idx) => (
                  <li key={`stage-lim-${idx}`}>
                    <strong>ملاحظة الخوارزمية:</strong> {translateBackendMessage(lim)}
                  </li>
                ))}
              </ul>
              {stageWarnings.length > 0 && (
                <div style={{ marginTop: 4, fontSize: 12.5, display: "flex", flexDirection: "column", gap: 4 }}>
                  <strong style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                    <AlertTriangle size={14} /> تنبيهات التشغيل المرصودة:
                  </strong>
                  <ul style={{ margin: 0, paddingInlineStart: 20 }}>
                    {stageWarnings.map((w, i) => (
                      <li key={i}>{translateBackendMessage(w)}</li>
                    ))}
                  </ul>
                </div>
              )}
            </section>
          </>
        )}
      </div>
    </div>
  );

  if (!inline && typeof document !== "undefined" && document.body && typeof ReactDOM.createPortal === "function") {
    return ReactDOM.createPortal(content, document.body);
  }
  return content;
}
