import React, { useMemo, useState } from "react";
import {
  Check,
  Copy,
  Cpu,
  Download,
  Eye,
  Plus,
  Power,
  Radar,
  RefreshCw,
  Search,
  Trash2,
  Wifi,
} from "lucide-react";
import { apiRequest } from "../api/client";
import { AlertBanner } from "../components/AlertBanner";
import { ConfirmModal } from "../components/ConfirmModal";
import { EmptyState } from "../components/EmptyState";
import { Modal } from "../components/Modal";
import { PageToolbar } from "../components/PageToolbar";
import { StatusBadge } from "../components/StatusBadge";
import { useNotice } from "../hooks/useNotice";
import { translateBackendMessage } from "../utils/arTranslator";
import { UNAVAILABLE_LABEL, extractDeviceHealth } from "../utils/deviceHealth";
import { copyToClipboard, formatDateTime, formatRelativeTime } from "../utils/formatters";

export function DevicesPage({ devices, onRefresh, onOpenNetworks }) {
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [showProvision, setShowProvision] = useState(false);
  const [newDeviceId, setNewDeviceId] = useState("");
  const [provisionResult, setProvisionResult] = useState(null);
  const [provisionError, setProvisionError] = useState("");
  const [provisioning, setProvisioning] = useState(false);
  const [selectedDeviceId, setSelectedDeviceId] = useState("");
  const [confirmUnregisterId, setConfirmUnregisterId] = useState("");
  const [busyId, setBusyId] = useState("");
  const [copied, setCopied] = useState(false);
  const { notice, clearNotice, showError, showSuccess } = useNotice();

  const selectedDevice = useMemo(
    () => devices.find((d) => d.device_id === selectedDeviceId) || null,
    [devices, selectedDeviceId]
  );
  const selectedHealth = useMemo(
    () => (selectedDevice ? extractDeviceHealth(selectedDevice) : null),
    [selectedDevice]
  );

  const filteredDevices = useMemo(() => {
    const q = search.trim().toLowerCase();
    return devices.filter((d) => {
      if (statusFilter === "online" && !d.online) return false;
      if (statusFilter === "offline" && d.online) return false;
      if (statusFilter === "recording" && (!d.online || d.recording_status !== "Recording")) return false;
      if (statusFilter === "error" && d.status !== "Error" && !d.last_error) return false;
      if (!q) return true;
      return (
        d.device_id.toLowerCase().includes(q) ||
        (d.hostname || "").toLowerCase().includes(q) ||
        (d.ip_address || "").toLowerCase().includes(q) ||
        (d.os_info || "").toLowerCase().includes(q) ||
        (d.adapter_info || "").toLowerCase().includes(q)
      );
    });
  }, [devices, search, statusFilter]);

  const counts = useMemo(
    () => ({
      all: devices.length,
      online: devices.filter((d) => d.online).length,
      offline: devices.filter((d) => !d.online).length,
      recording: devices.filter((d) => d.online && d.recording_status === "Recording").length,
      error: devices.filter((d) => d.status === "Error" || Boolean(d.last_error)).length,
    }),
    [devices]
  );

  const handleRefresh = async () => {
    clearNotice();
    await onRefresh({ manual: true });
  };

  const handleProvision = async (e) => {
    e.preventDefault();
    setProvisionError("");
    clearNotice();
    setProvisioning(true);
    try {
      const res = await apiRequest("/api/devices/provision", {
        method: "POST",
        body: JSON.stringify({ device_id: newDeviceId.trim() }),
      });
      setProvisionResult(res);
      setNewDeviceId("");
      onRefresh();
    } catch (err) {
      setProvisionError(err.message);
    } finally {
      setProvisioning(false);
    }
  };

  const handleAction = async (deviceId, action) => {
    setBusyId(deviceId);
    clearNotice();
    try {
      if (action === "refresh") {
        await apiRequest(`/api/devices/${deviceId}/refresh`, { method: "POST" });
        showSuccess(`تم إرسال طلب تحديث معلومات الجهاز '${deviceId}'.`);
      } else if (action === "scan") {
        await apiRequest(`/api/devices/${deviceId}/scan`, { method: "POST" });
        showSuccess(`تم إرسال أمر مسح شبكات Wi-Fi للجهاز '${deviceId}'.`);
      }
      onRefresh();
    } catch (err) {
      showError(err.message);
    } finally {
      setBusyId("");
    }
  };

  const handleConfirmUnregister = async () => {
    if (!confirmUnregisterId) return;
    const targetId = confirmUnregisterId;
    setBusyId(targetId);
    clearNotice();
    try {
      await apiRequest(`/api/devices/${targetId}`, { method: "DELETE" });
      setConfirmUnregisterId("");
      if (selectedDeviceId === targetId) setSelectedDeviceId("");
      showSuccess(`تم إلغاء تسجيل الجهاز '${targetId}'.`);
      onRefresh();
    } catch (err) {
      showError(err.message);
    } finally {
      setBusyId("");
    }
  };

  const handleToggleEnabled = async (device) => {
    setBusyId(device.device_id);
    clearNotice();
    try {
      await apiRequest(`/api/devices/${device.device_id}/enable`, {
        method: "PATCH",
        body: JSON.stringify({ enabled: !device.enabled }),
      });
      showSuccess(
        device.enabled ? `تم تعطيل الجهاز '${device.device_id}'.` : `تم تفعيل الجهاز '${device.device_id}'.`
      );
      onRefresh();
    } catch (err) {
      showError(err.message);
    } finally {
      setBusyId("");
    }
  };

  const buildProvisionConfig = () => {
    if (!provisionResult) return null;
    return {
      device_id: provisionResult.device_id,
      device_token: provisionResult.device_token,
      mqtt_username: provisionResult.mqtt_username,
      mqtt_password: provisionResult.mqtt_password,
      mqtt_host: provisionResult.mqtt_host,
      mqtt_port: provisionResult.mqtt_port,
      controller_url: provisionResult.controller_url,
      local_data_dir: "ReceiverData",
    };
  };

  const handleCopyConfig = async () => {
    const cfg = buildProvisionConfig();
    if (!cfg) return;
    try {
      await copyToClipboard(JSON.stringify(cfg, null, 2));
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch (err) {
      setProvisionError(err.message);
    }
  };

  const handleDownloadConfig = () => {
    const cfg = buildProvisionConfig();
    if (!cfg) return;
    const blob = new Blob([JSON.stringify(cfg, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `agent_config_${cfg.device_id}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <>
      <div className="card">
        <div className="card-header">
          <div>
            <h3 className="card-title">
              <Cpu size={16} /> أجهزة الاستقبال
            </h3>
            <div className="card-subtitle">
              عرض الأجهزة المهيأة، حالة الاتصال المباشر، وتنفيذ أوامر المسح والتحديث عن بُعد
            </div>
          </div>
          <div className="row-actions">
            <button type="button" className="btn" onClick={handleRefresh}>
              <RefreshCw size={14} /> تحديث
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                clearNotice();
                setProvisionError("");
                setProvisionResult(null);
                setCopied(false);
                setShowProvision(true);
              }}
            >
              <Plus size={15} /> إضافة جهاز استقبال
            </button>
          </div>
        </div>

        <AlertBanner notice={notice} onClose={clearNotice} style={{ marginBottom: 12 }} />

        {devices.length > 0 && (
          <PageToolbar
            search={search}
            onSearchChange={setSearch}
            searchPlaceholder="بحث بمعرف الجهاز، المضيف، IP، أو النظام..."
            searchLabel="البحث في أجهزة الاستقبال"
          >
            <div className="pill-tabs">
              {[
                { id: "all", label: `الكل (${counts.all})` },
                { id: "online", label: `متصل (${counts.online})` },
                { id: "offline", label: `غير متصل (${counts.offline})` },
                { id: "recording", label: `يسجل (${counts.recording})` },
                { id: "error", label: `تنبيهات (${counts.error})` },
              ].map((f) => (
                <button
                  key={f.id}
                  type="button"
                  className={`pill-tab ${statusFilter === f.id ? "active" : ""}`}
                  aria-pressed={statusFilter === f.id}
                  onClick={() => setStatusFilter(f.id)}
                >
                  {f.label}
                </button>
              ))}
            </div>
          </PageToolbar>
        )}

        {devices.length === 0 ? (
          <EmptyState
            icon={Cpu}
            title="لا توجد أجهزة استقبال بعد"
            description="أنشئ بيانات اعتماد لجهاز الاستقبال الأول ثم الصق ملف agent_config.json في تطبيق Receiver Agent."
            action={
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => {
                  setProvisionError("");
                  setProvisionResult(null);
                  setShowProvision(true);
                }}
              >
                <Plus size={15} /> إضافة جهاز استقبال
              </button>
            }
          />
        ) : filteredDevices.length === 0 ? (
          <EmptyState
            compact
            icon={Search}
            title="لا توجد أجهزة تطابق البحث"
            description="جرّب تغيير نص البحث أو إزالة الفلتر المحدد."
            action={
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  setSearch("");
                  setStatusFilter("all");
                }}
              >
                إعادة ضبط الفلتر
              </button>
            }
          />
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>معرف الجهاز</th>
                  <th>المضيف / IP</th>
                  <th>النظام ومحول Wi-Fi</th>
                  <th>الإصدار</th>
                  <th>حالة الاتصال</th>
                  <th>النشاط / التسجيل</th>
                  <th>صحة الجهاز والرفع</th>
                  <th>آخر نبضة</th>
                  <th>آخر مسح</th>
                  <th>إجراءات</th>
                </tr>
              </thead>
              <tbody>
                {filteredDevices.map((d) => {
                  const health = extractDeviceHealth(d);
                  return (
                  <tr key={d.device_id} style={!d.online ? { opacity: 0.76 } : undefined}>
                    <td>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                        <strong className="mono" dir="ltr">{d.device_id}</strong>
                        {!d.enabled && <span className="badge badge-warning">معطّل</span>}
                      </div>
                      {d.last_error && (() => {
                        const errText = translateBackendMessage(d.last_error);
                        return (
                          <div style={{ color: "var(--danger)", fontSize: 11, marginTop: 2 }} title={errText}>
                            {errText.length > 48 ? `${errText.slice(0, 48)}...` : errText}
                          </div>
                        );
                      })()}
                    </td>
                    <td>
                      <div style={{ fontWeight: 500 }}>{d.hostname || "—"}</div>
                      <div className="mono" dir="ltr" style={{ color: "var(--text-muted)", fontSize: 11.5 }}>
                        {d.ip_address || "—"}
                      </div>
                    </td>
                    <td>
                      <div style={{ fontSize: 12.5 }}>{d.os_info || "—"}</div>
                      <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                        {d.adapter_info || "لا يوجد محول"}{" "}
                        {d.mac_address ? <span className="mono" dir="ltr">({d.mac_address})</span> : ""}
                      </div>
                    </td>
                    <td className="mono" dir="ltr">{d.agent_version || "—"}</td>
                    <td>
                      <StatusBadge status={d.online ? d.status : "Disconnected"} />
                    </td>
                    <td>
                      <StatusBadge status={d.recording_status} />
                      {d.online && d.recording_status === "Recording" && (
                        <div className="mono" dir="ltr" style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 3 }}>
                          {d.metrics?.measurement_count ?? 0} عينة
                          {d.metrics?.last_rssi_dbm != null ? ` • ${d.metrics.last_rssi_dbm} dBm` : ""}
                        </div>
                      )}
                    </td>
                    <td style={{ fontSize: 11.5, minWidth: 190 }}>
                      <div>
                        <span style={{ color: "var(--text-muted)" }}>الطابور: </span>
                        {!health.hasUploadQueue ? (
                          <span style={{ color: "var(--text-muted)" }}>{UNAVAILABLE_LABEL}</span>
                        ) : (
                          <span>
                            انتظار <strong>{health.queuedTotal}</strong> • مكتمل{" "}
                            <strong>{health.queue.completed}</strong>
                            {health.queue.failed > 0 && (
                              <span style={{ color: "var(--danger)", fontWeight: 600 }}>
                                {" "}• فشل {health.queue.failed}
                              </span>
                            )}
                          </span>
                        )}
                      </div>
                      <div style={{ color: "var(--text-muted)", fontSize: 11, marginTop: 2 }}>
                        الساعة: <span>{health.clockLabel}</span> • القرص:{" "}
                        <span
                          className="mono"
                          dir="ltr"
                          style={health.diskLow ? { color: "var(--warning)", fontWeight: 600 } : undefined}
                        >
                          {health.diskLabel}
                        </span>
                      </div>
                      {health.uploadErrorText && (
                        <div
                          style={{ color: "var(--danger)", fontSize: 11, marginTop: 2 }}
                          title={health.uploadErrorText}
                        >
                          خطأ الرفع:{" "}
                          {health.uploadErrorText.length > 42
                            ? `${health.uploadErrorText.slice(0, 42)}...`
                            : health.uploadErrorText}
                        </div>
                      )}
                    </td>
                    <td style={{ fontSize: 11.5 }}>
                      {d.last_heartbeat ? (
                        <div title={formatDateTime(d.last_heartbeat)}>
                          <div>{formatRelativeTime(d.last_heartbeat)}</div>
                          <div className="mono" dir="ltr" style={{ color: "var(--text-muted)", fontSize: 11 }}>
                            {formatDateTime(d.last_heartbeat)}
                          </div>
                        </div>
                      ) : (
                        <span style={{ color: "var(--text-muted)" }}>لم يرسل</span>
                      )}
                    </td>
                    <td className="mono" dir="ltr" style={{ fontSize: 11.5 }}>
                      {d.last_scan_at ? formatDateTime(d.last_scan_at) : "لم يمسح"}
                    </td>
                    <td>
                      <div className="row-actions">
                        <button
                          type="button"
                          className="btn btn-sm"
                          title="عرض تفاصيل الجهاز"
                          aria-label={`عرض تفاصيل ${d.device_id}`}
                          onClick={() => setSelectedDeviceId(d.device_id)}
                        >
                          <Eye size={13} />
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          title="تحديث معلومات الجهاز"
                          aria-label={`تحديث معلومات ${d.device_id}`}
                          disabled={!d.online || busyId === d.device_id}
                          onClick={() => handleAction(d.device_id, "refresh")}
                        >
                          <RefreshCw size={13} />
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          title="طلب مسح شبكات Wi-Fi"
                          aria-label={`طلب مسح شبكات ${d.device_id}`}
                          disabled={!d.online || busyId === d.device_id}
                          onClick={() => handleAction(d.device_id, "scan")}
                        >
                          <Radar size={13} />
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          title="عرض الشبكات المرئية"
                          aria-label={`عرض شبكات ${d.device_id}`}
                          onClick={() => onOpenNetworks(d.device_id)}
                        >
                          <Wifi size={13} />
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          title={d.enabled ? "تعطيل المشاركة في الجلسات" : "تفعيل المشاركة في الجلسات"}
                          aria-label={d.enabled ? `تعطيل ${d.device_id}` : `تفعيل ${d.device_id}`}
                          disabled={busyId === d.device_id}
                          onClick={() => handleToggleEnabled(d)}
                        >
                          <Power size={13} />
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm btn-danger"
                          title="إلغاء تسجيل الجهاز"
                          aria-label={`إلغاء تسجيل ${d.device_id}`}
                          disabled={busyId === d.device_id}
                          onClick={() => setConfirmUnregisterId(d.device_id)}
                        >
                          <Trash2 size={13} />
                        </button>
                      </div>
                    </td>
                  </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {showProvision && (
        <Modal
          title="تهيئة وإضافة جهاز استقبال جديد"
          onClose={() => {
            setProvisionError("");
            setShowProvision(false);
          }}
        >
          {!provisionResult ? (
            <form onSubmit={handleProvision} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <AlertBanner type="danger" onClose={() => setProvisionError("")}>
                {provisionError}
              </AlertBanner>
              <div className="field-group">
                <label className="field-label" htmlFor="new-device-id">
                  معرف الجهاز (Device ID)
                </label>
                <input
                  id="new-device-id"
                  className="input mono"
                  dir="ltr"
                  value={newDeviceId}
                  onChange={(e) => {
                    setNewDeviceId(e.target.value);
                    if (provisionError) setProvisionError("");
                  }}
                  required
                  minLength={2}
                  maxLength={64}
                  pattern="^[a-zA-Z0-9._-]+$"
                  placeholder="rx-01"
                  autoFocus
                />
                <span className="field-hint">
                  يُسمح بالأحرف الإنجليزية والأرقام والرموز <span className="mono">. _ -</span> فقط. إعادة التهيئة لمعرف موجود تصدر رمزاً جديداً.
                </span>
              </div>
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setProvisionError("");
                    setShowProvision(false);
                  }}
                >
                  إلغاء
                </button>
                <button type="submit" className="btn btn-primary" disabled={provisioning}>
                  {provisioning ? "جاري الإنشاء..." : "إنشاء بيانات الاعتماد"}
                </button>
              </div>
            </form>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <AlertBanner type="success">
                تم تجهيز الجهاز <strong className="mono">{provisionResult.device_id}</strong> — انسخ الإعدادات أو نزّل ملف{" "}
                <code className="mono">agent_config.json</code> وضعه بجانب تطبيق Receiver Agent.
              </AlertBanner>
              <pre className="code-block">{JSON.stringify(buildProvisionConfig(), null, 2)}</pre>
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, flexWrap: "wrap" }}>
                <button type="button" className="btn" onClick={handleDownloadConfig}>
                  <Download size={14} /> تنزيل JSON
                </button>
                <button type="button" className="btn" onClick={handleCopyConfig}>
                  {copied ? <Check size={14} /> : <Copy size={14} />}
                  {copied ? "تم النسخ!" : "نسخ إعدادات JSON"}
                </button>
                <button type="button" className="btn btn-primary" onClick={() => setShowProvision(false)}>
                  تم
                </button>
              </div>
            </div>
          )}
        </Modal>
      )}

      {selectedDevice && (
        <Modal
          title={`تفاصيل الجهاز — ${selectedDevice.device_id}`}
          onClose={() => setSelectedDeviceId("")}
          footer={
            <>
              <button
                type="button"
                className="btn"
                onClick={() => {
                  const devId = selectedDevice.device_id;
                  setSelectedDeviceId("");
                  onOpenNetworks(devId);
                }}
              >
                <Wifi size={14} /> فتح شبكات Wi-Fi
              </button>
              <button type="button" className="btn btn-primary" onClick={() => setSelectedDeviceId("")}>
                إغلاق
              </button>
            </>
          }
        >
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <StatusBadge status={selectedDevice.online ? selectedDevice.status : "Disconnected"} />
            <StatusBadge status={selectedDevice.recording_status} />
            {!selectedDevice.enabled && <span className="badge badge-warning">معطّل إدارياً</span>}
          </div>

          {selectedDevice.last_error && (
            <AlertBanner type="danger">
              <strong>آخر خطأ:</strong> {translateBackendMessage(selectedDevice.last_error)}
            </AlertBanner>
          )}

          <div className="kv-grid">
            <div className="kv-item">
              <div className="kv-label">اسم المضيف (Hostname)</div>
              <div className="kv-value mono" dir="ltr">{selectedDevice.hostname || "—"}</div>
            </div>
            <div className="kv-item">
              <div className="kv-label">عنوان IP</div>
              <div className="kv-value mono" dir="ltr">{selectedDevice.ip_address || "—"}</div>
            </div>
            <div className="kv-item">
              <div className="kv-label">نظام التشغيل</div>
              <div className="kv-value">{selectedDevice.os_info || "—"}</div>
            </div>
            <div className="kv-item">
              <div className="kv-label">محول Wi-Fi</div>
              <div className="kv-value">{selectedDevice.adapter_info || "—"}</div>
            </div>
            <div className="kv-item">
              <div className="kv-label">عنوان MAC</div>
              <div className="kv-value mono" dir="ltr">{selectedDevice.mac_address || "—"}</div>
            </div>
            <div className="kv-item">
              <div className="kv-label">إصدار العميل</div>
              <div className="kv-value mono" dir="ltr">{selectedDevice.agent_version || "—"}</div>
            </div>
            <div className="kv-item">
              <div className="kv-label">آخر نبضة اتصال</div>
              <div className="kv-value mono" dir="ltr">
                {selectedDevice.last_heartbeat ? formatDateTime(selectedDevice.last_heartbeat) : "لم يرسل"}
              </div>
            </div>
            <div className="kv-item">
              <div className="kv-label">مصدر ومزامنة الساعة</div>
              <div className="kv-value">{selectedHealth?.clockLabel || UNAVAILABLE_LABEL}</div>
            </div>
          </div>

          <div className="section-block">
            <div className="section-title">صحة الجهاز وطابور الرفع</div>
            <div className="kv-grid">
              <div className="kv-item">
                <div className="kv-label">حالة طابور الرفع</div>
                <div className="kv-value">{selectedHealth?.queueLabel || UNAVAILABLE_LABEL}</div>
              </div>
              <div className="kv-item">
                <div className="kv-label">آخر خطأ في الرفع</div>
                <div
                  className="kv-value"
                  style={selectedHealth?.uploadErrorText ? { color: "var(--danger)" } : undefined}
                >
                  {selectedHealth?.uploadErrorLabel || UNAVAILABLE_LABEL}
                </div>
              </div>
              <div className="kv-item">
                <div className="kv-label">المساحة الحرة المتاحة</div>
                <div className="kv-value mono" dir="ltr">
                  {selectedHealth?.diskLabel || UNAVAILABLE_LABEL}
                </div>
              </div>
              {selectedDevice.metrics?.cpu_percent != null && (
                <div className="kv-item">
                  <div className="kv-label">استهلاك المعالج</div>
                  <div className="kv-value mono">{selectedDevice.metrics.cpu_percent}%</div>
                </div>
              )}
              {selectedDevice.metrics?.memory_percent != null && (
                <div className="kv-item">
                  <div className="kv-label">استهلاك الذاكرة</div>
                  <div className="kv-value mono">{selectedDevice.metrics.memory_percent}%</div>
                </div>
              )}
              <div className="kv-item">
                <div className="kv-label">قياسات الجلسة الحالية</div>
                <div className="kv-value mono">
                  {selectedDevice.metrics?.measurement_count ?? 0}
                  {selectedDevice.metrics?.last_rssi_dbm != null
                    ? ` • ${selectedDevice.metrics.last_rssi_dbm} dBm`
                    : ""}
                </div>
              </div>
            </div>
          </div>
        </Modal>
      )}

      <ConfirmModal
        open={Boolean(confirmUnregisterId)}
        title="تأكيد إلغاء تسجيل الجهاز"
        message={`هل تريد إلغاء تسجيل وفصل جهاز الاستقبال '${confirmUnregisterId}'؟ سيتم إزالة بيانات اعتماده وإلغاء اتصاله بالوسيط.`}
        confirmLabel="إلغاء تسجيل الجهاز"
        busy={busyId === confirmUnregisterId}
        onConfirm={handleConfirmUnregister}
        onCancel={() => setConfirmUnregisterId("")}
      />
    </>
  );
}
