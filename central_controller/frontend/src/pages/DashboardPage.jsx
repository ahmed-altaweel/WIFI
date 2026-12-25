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
import { StatusBadge } from "../components/StatusBadge";
import { translateBackendMessage } from "../utils/arTranslator";
import { formatRelativeTime, formatTime } from "../utils/formatters";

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

  const cards = [
    {
      label: "الأجهزة المتصلة",
      value: `${onlineDevices}/${totalDevices}`,
      meta: offlineDevices > 0 ? `${offlineDevices} غير متصل` : totalDevices > 0 ? "جميع الأجهزة متصلة" : "لا توجد أجهزة",
      icon: onlineDevices > 0 ? Wifi : WifiOff,
      color: onlineDevices > 0 ? "var(--success)" : "var(--text-muted)",
      target: "devices",
    },
    {
      label: "أجهزة تسجل حالياً",
      value: recordingDevices,
      meta: "تسجيل RSSI نشط",
      icon: Radio,
      color: recordingDevices > 0 ? "var(--danger)" : "var(--text-muted)",
      target: "sessions",
    },
    {
      label: "جلسات التسجيل النشطة",
      value: summary?.active_sessions ?? 0,
      meta: "جلسات قيد التشغيل أو الجدولة",
      icon: Clock,
      color: (summary?.active_sessions ?? 0) > 0 ? "var(--warning)" : "var(--text-muted)",
      target: "sessions",
    },
    {
      label: "الشبكات المكتشفة",
      value: summary?.total_discovered_networks ?? 0,
      meta: "نقاط الوصول المرئية عبر الأجهزة",
      icon: Activity,
      color: "var(--info)",
      target: "networks",
    },
    {
      label: "ملفات مرفوعة / قيد الرفع",
      value: summary?.completed_uploads ?? 0,
      meta: (summary?.pending_uploads ?? 0) > 0 ? `${summary.pending_uploads} قيد الرفع حالياً` : "متحقق منها بـ SHA-256",
      icon: (summary?.pending_uploads ?? 0) > 0 ? UploadCloud : CheckCircle2,
      color: (summary?.pending_uploads ?? 0) > 0 ? "var(--warning)" : "var(--success)",
      target: "storage",
    },
    {
      label: "العمليات الفاشلة",
      value: summary?.failed_operations ?? 0,
      meta: "أوامر منتهية المهلة أو أخطاء",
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

      <div className="kpi-grid">
        {cards.map((c) => {
          const Icon = c.icon;
          return (
            <button
              type="button"
              className="kpi-card"
              key={c.label}
              onClick={() => onNavigate(c.target)}
              title={`الانتقال إلى ${c.label}`}
            >
              <div className="kpi-label">
                <span>{c.label}</span>
                <Icon size={16} style={{ color: c.color || "var(--text-muted)" }} />
              </div>
              <div className="kpi-value" style={c.color ? { color: c.color } : undefined}>
                {loading && summary == null ? "—" : c.value}
              </div>
              <div className="kpi-meta">{c.meta}</div>
            </button>
          );
        })}
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <div>
              <h3 className="card-title">
                <Cpu size={16} /> حالة أجهزة الاستقبال المباشرة
              </h3>
              <div className="card-subtitle">مراقبة الاتصال، التسجيل، وآخر قراءة RSSI مستلمة</div>
            </div>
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
              <table>
                <thead>
                  <tr>
                    <th>جهاز الاستقبال</th>
                    <th>الاتصال</th>
                    <th>التسجيل</th>
                    <th>العينات</th>
                    <th>آخر RSSI</th>
                    <th>آخر نبضة</th>
                  </tr>
                </thead>
                <tbody>
                  {devices.map((d) => (
                    <tr key={d.device_id} style={!d.online ? { opacity: 0.72 } : undefined}>
                      <td>
                        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                          <strong className="mono" dir="ltr">{d.device_id}</strong>
                          {!d.enabled && <span className="badge badge-warning">معطّل</span>}
                        </div>
                        <div className="mono" dir="ltr" style={{ color: "var(--text-muted)", fontSize: 11 }}>
                          {d.ip_address || d.hostname || "بانتظار الاتصال"}
                        </div>
                      </td>
                      <td>
                        <StatusBadge status={d.online ? d.status : "Disconnected"} />
                      </td>
                      <td>
                        <StatusBadge status={d.recording_status} />
                      </td>
                      <td className="mono" dir="ltr">{d.metrics?.measurement_count ?? 0}</td>
                      <td className="mono" dir="ltr">
                        {d.metrics?.last_rssi_dbm != null ? `${d.metrics.last_rssi_dbm} dBm` : "—"}
                      </td>
                      <td>
                        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
                          <span className="mono" style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                            {d.last_heartbeat ? formatRelativeTime(d.last_heartbeat) : "—"}
                          </span>
                          {onOpenNetworks && (
                            <button
                              type="button"
                              className="btn btn-sm btn-ghost"
                              title="عرض شبكات Wi-Fi للجهاز"
                              onClick={() => onOpenNetworks(d.device_id)}
                            >
                              <Wifi size={13} />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-header">
            <div>
              <h3 className="card-title">
                <Activity size={16} /> سجل النشاط الفوري
              </h3>
              <div className="card-subtitle">تحديثات مباشرة للأجهزة والتسجيلات والملفات</div>
            </div>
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

          <div style={{ maxHeight: 400, overflowY: "auto", display: "flex", flexDirection: "column", gap: 8 }}>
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
                  <div
                    key={evt.id || idx}
                    style={{
                      padding: "9px 12px",
                      borderRadius: 8,
                      border: "1px solid var(--border-color)",
                      background: "var(--bg-surface-2)",
                      display: "flex",
                      flexDirection: "column",
                      gap: 4,
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                        <span className={`badge ${meta.badge}`}>{meta.label}</span>
                        {evt.device_id && (
                          <span className="mono" dir="ltr" style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                            {evt.device_id}
                          </span>
                        )}
                      </div>
                      <span className="mono" dir="ltr" style={{ fontSize: 11, color: "var(--text-muted)" }}>
                        {evt.timestamp ? formatTime(evt.timestamp) : ""}
                      </span>
                    </div>
                    <div style={{ fontSize: 13 }}>{translateBackendMessage(evt.message)}</div>
                  </div>
                );
              })
            )}
          </div>
        </div>
      </div>
    </>
  );
}
