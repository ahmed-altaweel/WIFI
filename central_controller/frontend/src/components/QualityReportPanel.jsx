import React, { useState } from "react";
import { Activity, AlertCircle, AlertTriangle, CheckCircle2, ChevronDown, ChevronUp, RefreshCw, X } from "lucide-react";

const VARIANT_ICON = {
  danger: AlertCircle,
  warning: AlertTriangle,
  success: CheckCircle2,
};

export function QualityReportPanel({
  report,
  loading = false,
  error = "",
  targetPipeline = "",
  onChangeTargetPipeline = null,
  onRunCheck = null,
  onClose = null,
  title = "تقرير فحص الجودة بعد التسجيل",
}) {
  const [showLinks, setShowLinks] = useState(false);

  if (!report && !loading && !error) return null;

  const variant = report?.badge_variant || "warning";
  const BadgeIcon = VARIANT_ICON[variant] || AlertTriangle;
  const m = report?.metrics || {};
  const links = Array.isArray(report?.links) ? report.links : [];
  const causes = Array.isArray(report?.causes) ? report.causes : [];

  return (
    <div className="section-block" style={{ gap: 12 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <strong style={{ fontSize: 13.5, display: "inline-flex", alignItems: "center", gap: 6 }}>
            <Activity size={15} /> {title}
          </strong>
          {report && (
            <span className={`badge badge-${variant}`} style={{ fontSize: 12.5 }}>
              <BadgeIcon size={13} aria-hidden="true" />
              <span>{report.recommendation_label}</span>
            </span>
          )}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
          {onChangeTargetPipeline && (
            <select
              className="select"
              aria-label="تقييم الجاهزية حسب المسار"
              style={{ width: 195 }}
              value={targetPipeline}
              onChange={(e) => onChangeTargetPipeline(e.target.value)}
            >
              <option value="">تلقائي (المسار أ وب)</option>
              <option value="pipeline_a_v5">المسار أ (V5)</option>
              <option value="pipeline_b_comprehensive">المسار ب (18 رابطاً)</option>
            </select>
          )}
          {onRunCheck && (
            <button
              type="button"
              className="btn btn-sm"
              disabled={loading}
              onClick={() => onRunCheck(targetPipeline)}
            >
              <RefreshCw size={13} className={loading ? "spin" : ""} /> {loading ? "جاري الفحص..." : "إعادة الفحص"}
            </button>
          )}
          {onClose && (
            <button type="button" className="btn btn-sm btn-ghost" onClick={onClose} aria-label="إغلاق تقرير الجودة">
              <X size={14} />
            </button>
          )}
        </div>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}

      {report && (
        <>
          <div className={`alert alert-${variant}`} style={{ flexDirection: "column", alignItems: "stretch", gap: 6 }}>
            <div style={{ fontWeight: 600 }}>{report.summary_ar}</div>
            {causes.length > 0 && (
              <ul style={{ margin: 0, paddingInlineStart: 18, fontSize: 12.5 }}>
                {causes.map((c, idx) => (
                  <li key={idx}>{c}</li>
                ))}
              </ul>
            )}
          </div>

          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <span className={`badge ${m.pipeline_a_ready ? "badge-success" : "badge-danger"}`}>
              المسار أ (V5): {m.pipeline_a_ready ? "جاهز" : "غير جاهز"}
            </span>
            <span className={`badge ${m.pipeline_b_ready ? "badge-success" : "badge-warning"}`}>
              المسار ب (الشامل): {m.pipeline_b_ready ? "جاهز" : "دون العتبة"} (
              <span className="mono" dir="ltr">
                {m.valid_links_count ?? 0}/{m.min_valid_links_threshold ?? 18}
              </span>
              )
            </span>
            {m.duration_seconds !== undefined && (
              <span className="badge badge-neutral">
                المدة: <span className="mono" dir="ltr">{m.duration_seconds}s</span> · الصفوف:{" "}
                <span className="mono" dir="ltr">{m.valid_rows}/{m.total_rows}</span>
              </span>
            )}
          </div>

          <div className="kv-grid">
            <div className="kv-item">
              <div className="kv-label">نسبة القراءات المفقودة</div>
              <div className="kv-value mono" dir="ltr">
                {m.missing_rate_pct ?? 0}%
              </div>
              <div className="field-hint mono" dir="ltr">
                {m.missing_rows ?? 0} / {m.total_rows ?? 0} صف
              </div>
            </div>
            <div className="kv-item">
              <div className="kv-label">القيم المتكررة / العالقة</div>
              <div className="kv-value mono" dir="ltr">
                {m.repeat_ratio_pct ?? 0}%
              </div>
              <div className="field-hint">
                روابط عالقة: <strong className="mono" dir="ltr">{m.stuck_links_count ?? 0}</strong> (أقصى ثبات:{" "}
                <span className="mono" dir="ltr">{m.max_stuck_seconds ?? 0}s</span>)
              </div>
            </div>
            <div className="kv-item">
              <div className="kv-label">الروابط الضعيفة / غير المستقرة</div>
              <div className="kv-value mono" dir="ltr">
                {m.weak_or_unstable_count ?? 0} / {m.total_links_observed ?? 0}
              </div>
              <div className="field-hint">
                ضعيف: <span className="mono" dir="ltr">{m.weak_links_count ?? 0}</span> · غير مستقر:{" "}
                <span className="mono" dir="ltr">{m.unstable_links_count ?? 0}</span>
              </div>
            </div>
            <div className="kv-item">
              <div className="kv-label">جاهزية الروابط (عتبة 18)</div>
              <div className="kv-value mono" dir="ltr">
                {m.valid_links_count ?? 0} / {m.min_valid_links_threshold ?? 18}
              </div>
              <div className="field-hint">
                {(m.valid_links_count ?? 0) >= (m.min_valid_links_threshold ?? 18)
                  ? "مستوفٍ لشرط min_valid_links=18"
                  : "أقل من الحد الأدنى للمسار ب (18)"}
              </div>
            </div>
          </div>

          {links.length > 0 && (
            <div>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setShowLinks((v) => !v)}
              >
                {showLinks ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                {showLinks ? "إخفاء تفاصيل الروابط" : `عرض تفاصيل الروابط (${links.length})`}
              </button>
              {showLinks && (
                <div className="table-wrap" style={{ maxHeight: 260, overflowY: "auto", marginTop: 8 }}>
                  <table>
                    <thead>
                      <tr>
                        <th>الرابط</th>
                        <th>قراءات صالحة</th>
                        <th>نسبة الفقد</th>
                        <th>نسبة التكرار</th>
                        <th>متوسط RSSI</th>
                        <th>التذبذب (SD)</th>
                        <th>الحالة</th>
                      </tr>
                    </thead>
                    <tbody>
                      {links.map((lk) => (
                        <tr key={lk.link}>
                          <td className="mono" dir="ltr" style={{ fontWeight: 600 }}>{lk.link}</td>
                          <td className="mono" dir="ltr">{lk.valid_count} / {lk.total_rows}</td>
                          <td className="mono" dir="ltr">{lk.missing_pct}%</td>
                          <td className="mono" dir="ltr">{lk.repeat_pct}%</td>
                          <td className="mono" dir="ltr">
                            {lk.mean_rssi_dbm !== null && lk.mean_rssi_dbm !== undefined ? `${lk.mean_rssi_dbm} dBm` : "—"}
                          </td>
                          <td className="mono" dir="ltr">
                            {lk.std_rssi_db !== null && lk.std_rssi_db !== undefined ? `${lk.std_rssi_db} dB` : "—"}
                          </td>
                          <td>
                            <span className={`badge ${lk.valid_for_processing && lk.status_label === "صالح" ? "badge-success" : "badge-warning"}`}>
                              {lk.status_label}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
