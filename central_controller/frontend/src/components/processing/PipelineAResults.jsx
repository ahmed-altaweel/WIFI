import React, { useEffect, useMemo, useState } from "react";
import { Pause, Play, RotateCcw } from "lucide-react";
import { apiRequest } from "../../api/client";
import { isolateLtr, translateBackendMessage } from "../../utils/arTranslator";
import { DataTable } from "./DataTable";
import { HeatmapCanvas } from "./HeatmapCanvas";
import { LineChartSvg } from "./LineChartSvg";
import { AuthorizedMedia } from "./AuthorizedMedia";

export function PipelineAResults({ run, activeStageId, stageData }) {
  const [frameIdx, setFrameIdx] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [heatmapData, setHeatmapData] = useState(null);

  const trackData = activeStageId === "v5_joint_tracking" ? stageData?.data : null;
  const frames = trackData?.frames || [];

  useEffect(() => {
    setFrameIdx(0);
    setPlaying(false);
    setHeatmapData(null);
  }, [run?.run_id, activeStageId]);

  useEffect(() => {
    if (!playing || frames.length <= 1) return;
    const timer = setInterval(() => {
      setFrameIdx((i) => (i + 1 >= frames.length ? 0 : i + 1));
    }, 160);
    return () => clearInterval(timer);
  }, [playing, frames.length]);

  useEffect(() => {
    if (activeStageId !== "v5_joint_tracking" || !run?.run_id || !frames.length) return;
    let cancelled = false;
    apiRequest(`/api/processing/runs/${encodeURIComponent(run.run_id)}/heatmap?method=v5&frame_index=${frameIdx}`)
      .then((res) => {
        if (!cancelled) setHeatmapData(res);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [activeStageId, run?.run_id, frameIdx, frames.length]);

  const trails = useMemo(() => {
    if (!frames.length) return {};
    const out = {};
    const start = Math.max(0, frameIdx - 30);
    for (let j = start; j <= frameIdx; j++) {
      for (const p of frames[j]?.people || []) {
        if (!out[p.person]) out[p.person] = [];
        out[p.person].push({ x: p.x, y: p.y });
      }
    }
    return out;
  }, [frames, frameIdx]);

  if (!stageData) return null;
  const d = stageData.data || {};

  if (activeStageId === "v5_load_prepare") {
    const s = d.summary || {};
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="kv-grid">
          <div className="kv-item"><span className="kv-label">صفوف الخام</span><span className="kv-value mono" dir="ltr">{s.raw_rows}</span></div>
          <div className="kv-item"><span className="kv-label">بعد التحضير</span><span className="kv-value mono" dir="ltr">{s.prepared_rows}</span></div>
          <div className="kv-item"><span className="kv-label">قراءات المرجع (REF)</span><span className="kv-value mono" dir="ltr">{s.reference_readings}</span></div>
          <div className="kv-item"><span className="kv-label">قراءات التحليل (ANALYZE)</span><span className="kv-value mono" dir="ltr">{s.analyze_readings}</span></div>
          <div className="kv-item"><span className="kv-label">RSSI صالح</span><span className="kv-value mono" dir="ltr">{s.valid_rssi_readings}</span></div>
          <div className="kv-item"><span className="kv-label">نطاق التوقيت</span><span className="kv-value mono" dir="ltr" style={{ fontSize: 11.5 }}>{d.time_range_local?.min} → {d.time_range_local?.max}</span></div>
        </div>
        {s.unknown_devices?.length > 0 && (
          <div className="alert alert-warning">أجهزة بلا موقع في <span className="mono" dir="ltr">DEVICES</span> (أُهملت): {isolateLtr(s.unknown_devices.join(", "))}</div>
        )}
        {d.loading_report?.adaptations?.length > 0 && (
          <div className="alert alert-info">مواءمات القراءة المطبقة: {translateBackendMessage(d.loading_report.adaptations.join(" · "))}</div>
        )}
      </div>
    );
  }

  if (activeStageId === "v5_detector_calibration") {
    const a = d.auto_parameters || {};
    const linksTable = {
      columns: ["link", "rx", "tx", "length_m", "mu_dBm", "sd_dB", "cm_count", "cs_rel", "thr_z"],
      rows: d.links || [],
      total_rows: (d.links || []).length,
    };
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="kv-grid">
          <div className="kv-item"><span className="kv-label">عدد الروابط الفعالة</span><span className="kv-value mono">{a.link_count}</span></div>
          <div className="kv-item"><span className="kv-label">النافذة الديناميكية W (تلقائي)</span><span className="kv-value mono">{a.auto_W_s} s</span></div>
          <div className="kv-item"><span className="kv-label">عرض التأثير sig (تلقائي)</span><span className="kv-value mono">{a.auto_sig_m} m</span></div>
          <div className="kv-item"><span className="kv-label">حد الفصل sep (تلقائي)</span><span className="kv-value mono">{a.auto_sep_m} m</span></div>
          <div className="kv-item"><span className="kv-label">بوابة التتبع gate (تلقائي)</span><span className="kv-value mono">{a.auto_gate_m} m</span></div>
          <div className="kv-item"><span className="kv-label">مساحة يغطيها &lt; رابطين</span><span className="kv-value mono">{((a.blind_area_fraction || 0) * 100).toFixed(1)}%</span></div>
        </div>
        <div className="grid-2" style={{ alignItems: "start" }}>
          <HeatmapCanvas
            roomLength={d.room?.length}
            roomWidth={d.room?.width}
            cellSize={d.room?.cell_size || 1}
            devices={d.devices || {}}
            heatmap={d.grid?.coverage}
            title="التغطية الهندسية للروابط (عدد الروابط بوزن > 0.5)"
            height={360}
          />
          <DataTable data={linksTable} title="خط الأساس والمعايرة لكل رابط (60% أساس / 40% معايرة)" pageSize={12} />
        </div>
      </div>
    );
  }

  if (activeStageId === "v5_z_scoring") {
    const fs = d.frame_series || [];
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="kv-grid">
          <div className="kv-item"><span className="kv-label">عدد الإطارات</span><span className="kv-value mono">{d.summary?.frame_count}</span></div>
          <div className="kv-item"><span className="kv-label">أقصى قيمة Z</span><span className="kv-value mono">{d.summary?.max_z}</span></div>
          <div className="kv-item"><span className="kv-label">متوسط الدليل الكلي</span><span className="kv-value mono">{d.summary?.mean_total_evidence}</span></div>
          <div className="kv-item"><span className="kv-label">إطارات بروابط نشطة</span><span className="kv-value mono">{d.summary?.frames_with_active_links}</span></div>
        </div>
        <LineChartSvg
          title="تطور أقصى انحراف معياري (max Z) والدليل الكلي عبر الزمن"
          xLabels={fs.map((x) => x.time_label)}
          series={[
            { name: "Max Z", data: fs.map((x) => x.max_z), color: "#2563eb" },
            { name: "Total Evidence", data: fs.map((x) => x.total_evidence), color: "#dc2626" },
            { name: "Active Links", data: fs.map((x) => x.active_links), color: "#16a34a" },
          ]}
        />
      </div>
    );
  }

  if (activeStageId === "v5_joint_tracking") {
    const s = d.summary || {};
    const curFrame = frames[frameIdx];
    const personTable = {
      columns: ["label", "frames", "held_frames", "path_length_m", "start_xy", "end_xy", "first_seen", "last_seen"],
      rows: d.person_summaries || [],
      total_rows: (d.person_summaries || []).length,
    };
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="kv-grid">
          <div className="kv-item"><span className="kv-label">الأشخاص المؤكدون</span><span className="kv-value mono">{s.unique_persons}</span></div>
          <div className="kv-item"><span className="kv-label">الوسيط لعدد الأشخاص</span><span className="kv-value mono">{s.median_people}</span></div>
          <div className="kv-item"><span className="kv-label">المئين 90</span><span className="kv-value mono">{s.p90_people}</span></div>
          <div className="kv-item"><span className="kv-label">الأقصى المتزامن</span><span className="kv-value mono">{s.max_people}</span></div>
        </div>

        {frames.length > 0 && (
          <div className="section-block">
            <div className="viz-controls">
              <button type="button" className="btn btn-sm btn-primary" onClick={() => setPlaying((p) => !p)}>
                {playing ? <Pause size={13} /> : <Play size={13} />} {playing ? "إيقاف" : "تشغيل التتبع"}
              </button>
              <button
                type="button"
                className="btn btn-sm"
                aria-label="العودة إلى الإطار الأول"
                title="العودة إلى الإطار الأول"
                onClick={() => { setPlaying(false); setFrameIdx(0); }}
              >
                <RotateCcw size={13} />
              </button>
              <input
                type="range"
                aria-label="مؤشر إطار التتبع"
                min={0}
                max={frames.length - 1}
                value={frameIdx}
                onChange={(e) => { setPlaying(false); setFrameIdx(Number(e.target.value)); }}
                style={{ flex: 1, minWidth: 160 }}
              />
              <span className="mono field-hint" dir="ltr">
                {curFrame?.time_label} · إطار {frameIdx + 1}/{frames.length} · أشخاص: {curFrame?.people?.length ?? 0}
              </span>
            </div>
            <HeatmapCanvas
              roomLength={d.room?.length}
              roomWidth={d.room?.width}
              devices={d.devices || {}}
              heatmap={heatmapData?.values}
              vmax={heatmapData?.vmax || 1.0}
              people={curFrame?.people || []}
              trails={trails}
              sources={(curFrame?.raw_candidates || []).map((c, idx) => ({ x: c[0], y: c[1], label: `c${idx + 1}`, color: "rgba(255,255,255,0.45)" }))}
              title={`الخريطة الحرارية ومسارات التتبع — ${curFrame?.time_label || ""}`}
              height={430}
            />
          </div>
        )}

        <DataTable data={personTable} title="ملخص الأشخاص المتتبعين" pageSize={10} />
        <DataTable data={d.tracks_table} title="سجل النقاط التفصيلي (tracks_v5.csv)" pageSize={15} />
      </div>
    );
  }

  if (activeStageId === "v5_results_export") {
    const gt = d.ground_truth;
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        {gt ? (
          <div className="kv-grid">
            <div className="kv-item"><span className="kv-label">الاسترجاع ضمن 1 م</span><span className="kv-value mono">{gt.within_1m_recall !== null ? `${(gt.within_1m_recall * 100).toFixed(1)}%` : "—"}</span></div>
            <div className="kv-item"><span className="kv-label">الدقة ضمن 1 م</span><span className="kv-value mono">{gt.within_1m_precision !== null ? `${(gt.within_1m_precision * 100).toFixed(1)}%` : "—"}</span></div>
            <div className="kv-item"><span className="kv-label">وسيط الخطأ</span><span className="kv-value mono">{gt.median_error_m ?? "—"} m</span></div>
          </div>
        ) : (
          <div className="alert alert-info">لم يُرفق ملف Ground Truth؛ لا تُحسب مقاييس الدقة المطلقة دون مرجع خارجي.</div>
        )}
        {d.artifacts?.tracking_gif && (
          <AuthorizedMedia runId={run.run_id} relPath={d.artifacts.tracking_gif} title="حركة التتبع المولّدة (tracking_v5.gif)" />
        )}
        <div className="section-block">
          <div className="section-title">الحدود العلمية (V5)</div>
          <ul style={{ margin: 0, paddingInlineStart: 20 }}>
            {(d.limitations || []).map((l, i) => <li key={i}>{l}</li>)}
          </ul>
        </div>
      </div>
    );
  }

  return <pre className="mono">{JSON.stringify(d, null, 2)}</pre>;
}
