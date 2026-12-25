import React, { useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Cpu,
  Radio,
  UploadCloud,
  Wifi,
  WifiOff,
} from "lucide-react";
import { AlertBanner } from "../components/AlertBanner";
import { EmptyState } from "../components/EmptyState";
import { InfoTooltip } from "../components/InfoTooltip";
import { StatusBadge } from "../components/StatusBadge";
import { translateBackendMessage } from "../utils/arTranslator";
import { formatDateTime, formatRelativeTime, formatTime } from "../utils/formatters";

const ACTIVITY_META = {
  device_connected: { label: "اتصال جهاز", badge: "badge-success" },
  device_disconnected: { label: "انقطاع جهاز", badge: "badge-neutral" },
  scan_completed: { label: "اكتمل المسح", badge: "badge-info" },
  recording_started: { label: "بدء التسجيل", badge: "badge-danger" },
  recording_stopped: { label: "إيقاف التسجيل", badge: "badge-neutral" },
  file_uploaded: { label: "رفع ملف", badge: "badge-success" },
  upload_failed: { label: "فشل الرفع", badge: "badge-danger" },
  device_error: { label: "خطأ جهاز", badge: "badge-danger" },
};

export function DashboardPage({ summary, devices, activityLog, loading, onNavigate, onOpenNetworks }) {
  const [activityFilter, setActivityFilter] = useState("all");

  const onlineDevices = summary?.online_devices ?? devices.filter((d) => d.online).length;
  const totalDevices = summary?.total_devices ?? devices.length;
  const offlineDevices = summary?.offline_devices ?? Math.max(0, totalDevices - onlineDevices);
  const recordingDevices =
    summary?.recording_devices ?? devices.filter((d) => d.online && d.recording_status === "Recording").length;

  const metrics = [
    {
      label: "الأجهزة المتصلة",
      value: `${onlineDevices}/${totalDevices}`,
      meta: offlineDevices > 0 ? `${offlineDevices} غير متصل` : totalDevices > 0 ? "الكل متصل" : "لا توجد أجهزة",
      tooltip: "نسبة أجهزة الاستقبال المتصلة حالياً عبر MQTT مقارنةً بإجمالي الأجهزة المسجلة.",
      icon: onlineDevices > 0 ? Wifi : WifiOff,
      color: onlineDevices > 0 ? "var(--success)" : "var(--text-muted)",
      target: "devices",
    },
    {
      label: "أجهزة تسجل",
      value: recordingDevices,
      meta: recordingDevices > 0 ? "RSSI نشط" : "خامل",
      tooltip: "عدد أجهزة الاستقبال التي تسجل قراءات RSSI في جلسة نشطة حالياً.",
      icon: Radio,
      color: recordingDevices > 0 ? "var(--danger)" : "var(--text-muted)",
      target: "sessions",
    },
    {
      label: "جلسات نشطة",
      value: summary?.active_sessions ?? 0,
      meta: (summary?.active_sessions ?? 0) > 0 ? "قيد التشغيل" : "لا توجد جلسات",
      tooltip: "جلسات التسجيل التي هي قيد التهيئة أو الجدولة أو التسجيل الفعلي.",
      icon: Clock,
      color: (summary?.active_sessions ?? 0) > 0 ? "var(--warning)" : "var(--text-muted)",
      target: "sessions",
    },
    {
      label: "الشبكات المكتشفة",
      value: summary?.total_discovered_networks ?? 0,
      meta: "نقطة وصول",
      tooltip: "إجمالي نقاط الوصول اللاسلكية المرصودة عبر آخر عمليات مسح Wi-Fi للأجهزة.",
      icon: Activity,
      color: "var(--info)",
      target: "networks",
    },
    {
      label: "الملفات المرفوعة",
      value: summary?.completed_uploads ?? 0,
      meta: (summary?.pending_uploads ?? 0) > 0 ? `${summary.pending_uploads} قيد الرفع` : "SHA-256",
      tooltip: "ملفات التسجيل المكتمل رفعها والمتحقق من سلامتها ببصمة SHA-256.",
      icon: (summary?.pending_uploads ?? 0) > 0 ? UploadCloud : CheckCircle2,
      color: (summary?.pending_uploads ?? 0) > 0 ? "var(--warning)" : "var(--success)",
      target: "storage",
    },
    {
      label: "عمليات فاشلة",
      value: summary?.failed_operations ?? 0,
      meta: (summary?.failed_operations ?? 0) > 0 ? "تتطلب مراجعة" : "لا توجد أخطاء",
      tooltip: "الأوامر منتهية المهلة أو حالات الفشل المسجلة في سجل المراجعة والأجهزة.",
      icon: AlertTriangle,
      color: (summary?.failed_operations ?? 0) > 0 ? "var(--danger)" : "var(--text-muted)",
      target: "audit",
    },
  ];

  const filteredActivity = useMemo(() => {
    if (activityFilter === "all") return activityLog;
    if (activityFilter === "errors") {
      return activityLog.filter((e) => e.event_type === "device_error" || e.event_type === "upload_failed");
    }
    if (activityFilter === "recordings") {
      return activityLog.filter((e) => e.event_type === "recording_started" || e.event_type === "recording_stopped");
    }
    if (activityFilter === "devices") {
      return activityLog.filter(
        (e) => e.event_type === "device_connected" || e.event_type === "device_disconnected" || e.event_type === "scan_completed"
      );
    }
    return activityLog;
  }, [activityLog, activityFilter]);

  return (
    <>
      {summary && !summary.mqtt_connected && (
        <AlertBanner type="warning">
          وسيط MQTT غير متصل حالياً بوحدة التحكم. تحقق من تشغيل الوسيط أو إعدادات الاتصال قبل إرسال الأوامر.
        </AlertBanner>
      )}

      <section className="kpi-strip" aria-label="ملخص المؤشرات التشغيلية">
        {metrics.map((c) => {
          const Icon = c.icon;
          return (
            <div className="kpi-cell" key={c.label}>
              <div className="kpi-cell-head">
                <span className="kpi-cell-label">
                  <button
                    type="button"
                    onClick={() => onNavigate(c.target)}
                    title={`الانتقال إلى ${c.label}`}
                    style={{
                      background: "transparent",
                      border: "none",
                      padding: 0,
                      color: "inherit",
                      font: "inherit",
                      fontWeight: 600,
                      cursor: "pointer",
                      textAlign: "start",
                    }}
                  >
                    {c.label}
                  </button>
                  <InfoTooltip text={c.tooltip} label={`معلومات ${c.label}`} />
                </span>
                <Icon size={14} style={{ color: c.color || "var(--text-muted)", flexShrink: 0 }} aria-hidden="true" />
              </div>
              <button
                type="button"
                onClick={() => onNavigate(c.target)}
                title={`الانتقال إلى ${c.label}`}
                style={{
                  background: "transparent",
                  border: "none",
                  padding: 0,
                  textAlign: "start",
                  cursor: "pointer",
                  display: "flex",
                  flexDirection: "column",
                  gap: 2,
                }}
              >
                <div className="kpi-cell-value" style={c.color ? { color: c.color } : undefined}>
                  {loading && summary == null ? "—" : c.value}
                </div>
                <div className="kpi-cell-meta">{c.meta}</div>
              </button>
            </div>
          );
        })}
      </section>

      <div className="dashboard-split">
        <section className="console-panel console-panel-flush">
          <div className="console-panel-header">
            <h3 className="console-panel-title">
              <Cpu size={15} aria-hidden="true" />
              <span>حالة أجهزة الاستقبال المباشرة</span>
              <InfoTooltip
                text="مراقبة فورية لحالة اتصال كل جهاز استقبال، نشاط التسجيل، عدد العينات، وآخر قراءة RSSI."
                label="حول مراقبة الأجهزة المباشرة"
              />
            </h3>
            <button type="button" className="btn btn-sm" onClick={() => onNavigate("devices")}>
              إدارة الأجهزة
            </button>
          </div>

          {devices.length === 0 ? (
            <EmptyState
              icon={Cpu}
              title="لا توجد أجهزة استقبال مسجلة بعد"
              description="ابدأ بتهيئة جهاز استقبال جديد وإضافة إعداداته إلى تطبيق Receiver Agent."
              action={
                <button type="button" className="btn btn-primary btn-sm" onClick={() => onNavigate("devices")}>
                  إضافة جهاز استقبال
                </button>
              }
            />
          ) : (
            <div className="table-wrap">
              <table className="table-compact">
                <thead>
                  <tr>
                    <th scope="col"><span dir="ltr" style={{ unicodeBidi: "isolate", display: "inline-block" }}>Device</span></th>
                    <th scope="col"><span dir="ltr" style={{ unicodeBidi: "isolate", display: "inline-block" }}>Connection</span></th>
                    <th scope="col"><span dir="ltr" style={{ unicodeBidi: "isolate", display: "inline-block" }}>Recording</span></th>
                    <th scope="col"><span dir="ltr" style={{ unicodeBidi: "isolate", display: "inline-block" }}>Samples</span></th>
                    <th scope="col"><span dir="ltr" style={{ unicodeBidi: "isolate", display: "inline-block" }}>RSSI</span></th>
                    <th scope="col"><span dir="ltr" style={{ unicodeBidi: "isolate", display: "inline-block" }}>Last Seen</span></th>
                  </tr>
                </thead>
                <tbody>
                  {devices.map((d) => {
                    const hostOrIp = d.ip_address || d.hostname;
                    const recStatus =
                      d.recording_status && d.recording_status !== "Idle"
                        ? d.recording_status
                        : d.online && (d.status === "Scanning" || d.status === "Error")
                        ? d.status
                        : d.recording_status || "Idle";
                    return (
                      <tr key={d.device_id} style={!d.online ? { opacity: 0.72 } : undefined}>
                        <td>
                          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                            <strong className="mono-nowrap" dir="ltr">{d.device_id}</strong>
                            {!d.enabled && <span className="badge badge-warning">معطّل</span>}
                          </div>
                          {hostOrIp ? (
                            <div className="mono-nowrap" dir="ltr" style={{ color: "var(--text-muted)", fontSize: 11 }}>
                              {hostOrIp}
                            </div>
                          ) : (
                            <div style={{ color: "var(--text-muted)", fontSize: 11 }}>بانتظار الاتصال</div>
                          )}
                        </td>
                        <td>
                          <StatusBadge status={d.online ? "Connected" : "Disconnected"} />
                        </td>
                        <td>
                          <StatusBadge status={recStatus} />
                        </td>
                        <td>
                          <span className="mono-nowrap" dir="ltr">{d.metrics?.measurement_count ?? 0}</span>
                        </td>
                        <td>
                          <span className="mono-nowrap" dir="ltr">
                            {d.metrics?.last_rssi_dbm != null ? `${d.metrics.last_rssi_dbm} dBm` : "—"}
                          </span>
                        </td>
                        <td>
                          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6, whiteSpace: "nowrap" }}>
                            <span
                              className="tabular-nums"
                              style={{ fontSize: 11.5, color: "var(--text-muted)" }}
                              title={d.last_heartbeat ? formatDateTime(d.last_heartbeat) : ""}
                            >
                              {d.last_heartbeat ? formatRelativeTime(d.last_heartbeat) : "—"}
                            </span>
                            {onOpenNetworks && (
                              <button
                                type="button"
                                className="btn btn-sm btn-ghost btn-icon"
                                title="عرض شبكات Wi-Fi للجهاز"
                                aria-label={`عرض شبكات ${d.device_id}`}
                                onClick={() => onOpenNetworks(d.device_id)}
                              >
                                <Wifi size={13} />
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="console-panel console-panel-flush">
          <div className="console-panel-header">
            <h3 className="console-panel-title">
              <Activity size={15} aria-hidden="true" />
              <span>سجل النشاط الفوري</span>
              <InfoTooltip
                text="بث مباشر لأحداث اتصال الأجهزة، عمليات المسح، التسجيلات، وحالة رفع الملفات."
                label="حول سجل النشاط الفوري"
              />
            </h3>
            <div className="pill-tabs">
              {[
                { id: "all", label: `الكل (${activityLog.length})` },
                { id: "recordings", label: "التسجيلات" },
                { id: "devices", label: "الأجهزة" },
                { id: "errors", label: "الأخطاء" },
              ].map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  className={`pill-tab ${activityFilter === tab.id ? "active" : ""}`}
                  onClick={() => setActivityFilter(tab.id)}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>

          <div className="event-stream">
            {filteredActivity.length === 0 ? (
              <EmptyState
                compact
                icon={Activity}
                title="لا توجد أحداث مطابقة"
                description="ستظهر هنا الأحداث الفورية عند اتصال الأجهزة أو بدء المسح والتسجيل."
              />
            ) : (
              filteredActivity.map((evt, idx) => {
                const meta = ACTIVITY_META[evt.event_type] || {
                  label: evt.event_type,
                  badge: "badge-neutral",
                };
                return (
                  <div key={evt.id || idx} className="event-stream-row">
                    <div className="event-stream-meta">
                      <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
                        <span className={`badge ${meta.badge}`}>{meta.label}</span>
                        {evt.device_id && (
                          <span className="mono-nowrap" dir="ltr" style={{ fontSize: 11, color: "var(--text-muted)" }}>
                            {evt.device_id}
                          </span>
                        )}
                      </div>
                      <span
                        className="mono-nowrap"
                        dir="ltr"
                        style={{ fontSize: 11, color: "var(--text-muted)" }}
                        title={evt.timestamp ? formatDateTime(evt.timestamp) : ""}
                      >
                        {evt.timestamp ? formatTime(evt.timestamp) : ""}
                      </span>
                    </div>
                    <div className="event-stream-msg">{translateBackendMessage(evt.message)}</div>
                  </div>
                );
              })
            )}
          </div>
        </section>
      </div>
    </>
  );
}
