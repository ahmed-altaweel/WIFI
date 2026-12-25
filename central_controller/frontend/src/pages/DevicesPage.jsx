import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  Check,
  Copy,
  Cpu,
  Download,
  Eye,
  MoreVertical,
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
import { InfoTooltip } from "../components/InfoTooltip";
import { Modal } from "../components/Modal";
import { PageToolbar } from "../components/PageToolbar";
import { StatusBadge } from "../components/StatusBadge";
import { useNotice } from "../hooks/useNotice";
import { translateBackendMessage } from "../utils/arTranslator";
import { UNAVAILABLE_LABEL, extractDeviceHealth, formatClockSourceLabel } from "../utils/deviceHealth";
import { copyToClipboard, formatDateTime, formatRelativeTime, formatTime } from "../utils/formatters";

const MENU_PAD = 8;

function computeActionMenuPosition(triggerEl, menuEl) {
  if (!triggerEl || typeof triggerEl.getBoundingClientRect !== "function") {
    return { top: MENU_PAD, left: MENU_PAD, offscreen: false };
  }
  const rect = triggerEl.getBoundingClientRect();
  const vw = typeof window !== "undefined" && window.innerWidth ? window.innerWidth : 1280;
  const vh = typeof window !== "undefined" && window.innerHeight ? window.innerHeight : 800;

  const offscreen =
    rect.width > 0 &&
    rect.height > 0 &&
    (rect.bottom < 0 || rect.top > vh || rect.right < 0 || rect.left > vw);

  const menuRect = menuEl?.getBoundingClientRect?.();
  const menuW = menuRect?.width > 40 ? menuRect.width : 184;
  const menuH = menuRect?.height > 40 ? menuRect.height : 186;

  const isRtl =
    typeof document !== "undefined" &&
    (document.documentElement?.getAttribute?.("dir") === "rtl" ||
      document.documentElement?.dir === "rtl" ||
      (typeof window !== "undefined" &&
        typeof window.getComputedStyle === "function" &&
        document.documentElement &&
        window.getComputedStyle(document.documentElement)?.direction === "rtl"));

  let left = isRtl ? rect.left : rect.right - menuW;
  left = Math.max(MENU_PAD, Math.min(left, vw - menuW - MENU_PAD));

  let top = rect.bottom + 4;
  if (top + menuH > vh - MENU_PAD && rect.top - menuH - 4 >= MENU_PAD) {
    top = rect.top - menuH - 4;
  } else {
    top = Math.max(MENU_PAD, Math.min(top, vh - menuH - MENU_PAD));
  }

  return { top: Math.round(top), left: Math.round(left), offscreen };
}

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
  const [menuDeviceId, setMenuDeviceId] = useState("");
  const [menuCoords, setMenuCoords] = useState({ top: 0, left: 0 });
  const menuTriggerRef = useRef(null);
  const menuPopoverRef = useRef(null);
  const { notice, clearNotice, showError, showSuccess } = useNotice();

  const selectedDevice = useMemo(
    () => devices.find((d) => d.device_id === selectedDeviceId) || null,
    [devices, selectedDeviceId]
  );
  const selectedHealth = useMemo(
    () => (selectedDevice ? extractDeviceHealth(selectedDevice) : null),
    [selectedDevice]
  );
  const menuDevice = useMemo(
    () => (menuDeviceId ? devices.find((d) => d.device_id === menuDeviceId) || null : null),
    [devices, menuDeviceId]
  );

  const closeMenu = useCallback(() => {
    setMenuDeviceId("");
    menuTriggerRef.current = null;
  }, []);

  const toggleMenu = useCallback((deviceId, triggerEl) => {
    setMenuDeviceId((prev) => {
      if (prev === deviceId) {
        menuTriggerRef.current = null;
        return "";
      }
      menuTriggerRef.current = triggerEl;
      return deviceId;
    });
  }, []);

  const syncMenuPosition = useCallback(() => {
    if (!menuTriggerRef.current) return;
    const pos = computeActionMenuPosition(menuTriggerRef.current, menuPopoverRef.current);
    if (pos.offscreen) {
      closeMenu();
      return;
    }
    setMenuCoords({ top: pos.top, left: pos.left });
  }, [closeMenu]);

  useLayoutEffect(() => {
    if (!menuDeviceId || !menuTriggerRef.current) return undefined;
    syncMenuPosition();
    const rafId = typeof requestAnimationFrame === "function" ? requestAnimationFrame(syncMenuPosition) : null;
    return () => {
      if (rafId !== null && typeof cancelAnimationFrame === "function") {
        cancelAnimationFrame(rafId);
      }
    };
  }, [menuDeviceId, syncMenuPosition]);

  useEffect(() => {
    if (!menuDeviceId) return undefined;
    const onKeyDown = (e) => {
      if (e.key === "Escape") {
        closeMenu();
      }
    };
    const onViewportChange = () => {
      syncMenuPosition();
    };
    const onPointerDown = (e) => {
      if (
        menuTriggerRef.current?.contains?.(e.target) ||
        menuPopoverRef.current?.contains?.(e.target)
      ) {
        return;
      }
      closeMenu();
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("scroll", onViewportChange, true);
    window.addEventListener("resize", onViewportChange);
    document.addEventListener("mousedown", onPointerDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("scroll", onViewportChange, true);
      window.removeEventListener("resize", onViewportChange);
      document.removeEventListener("mousedown", onPointerDown);
    };
  }, [menuDeviceId, closeMenu, syncMenuPosition]);

  useEffect(() => {
    if (menuDeviceId && !menuDevice) {
      closeMenu();
    }
  }, [menuDeviceId, menuDevice, closeMenu]);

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

  const actionMenuNode = menuDevice ? (
    <div
      ref={menuPopoverRef}
      role="menu"
      aria-label={`إجراءات ${menuDevice.device_id}`}
      className="action-menu-popover"
      style={{ top: menuCoords.top, left: menuCoords.left }}
      onClick={(e) => e.stopPropagation()}
    >
      <button
        type="button"
        role="menuitem"
        className="action-menu-item"
        disabled={!menuDevice.online || busyId === menuDevice.device_id}
        onClick={() => {
          const id = menuDevice.device_id;
          closeMenu();
          handleAction(id, "refresh");
        }}
      >
        <RefreshCw size={13} aria-hidden="true" />
        <span>تحديث المعلومات</span>
      </button>
      <button
        type="button"
        role="menuitem"
        className="action-menu-item"
        disabled={!menuDevice.online || busyId === menuDevice.device_id}
        onClick={() => {
          const id = menuDevice.device_id;
          closeMenu();
          handleAction(id, "scan");
        }}
      >
        <Radar size={13} aria-hidden="true" />
        <span>مسح شبكات Wi-Fi</span>
      </button>
      <button
        type="button"
        role="menuitem"
        className="action-menu-item"
        onClick={() => {
          const id = menuDevice.device_id;
          closeMenu();
          onOpenNetworks(id);
        }}
      >
        <Wifi size={13} aria-hidden="true" />
        <span>عرض الشبكات المرئية</span>
      </button>
      <button
        type="button"
        role="menuitem"
        className="action-menu-item"
        disabled={busyId === menuDevice.device_id}
        onClick={() => {
          const target = menuDevice;
          closeMenu();
          handleToggleEnabled(target);
        }}
      >
        <Power size={13} aria-hidden="true" />
        <span>{menuDevice.enabled ? "تعطيل المشاركة" : "تفعيل المشاركة"}</span>
      </button>
      <div className="action-menu-sep" role="separator" />
      <button
        type="button"
        role="menuitem"
        className="action-menu-item danger"
        disabled={busyId === menuDevice.device_id}
        onClick={() => {
          const id = menuDevice.device_id;
          closeMenu();
          setConfirmUnregisterId(id);
        }}
      >
        <Trash2 size={13} aria-hidden="true" />
        <span>إلغاء التسجيل</span>
      </button>
    </div>
  ) : null;

  return (
    <>
      <section className="console-panel console-panel-flush">
        <div className="console-panel-header">
          <h3 className="console-panel-title">
            <Cpu size={15} aria-hidden="true" />
            <span>أجهزة الاستقبال</span>
            <InfoTooltip
              text="عرض الأجهزة المهيأة، حالة الاتصال المباشر، وتنفيذ أوامر المسح والتحديث عن بُعد."
              label="حول إدارة أجهزة الاستقبال"
            />
          </h3>
          <button
            type="button"
            className="btn btn-sm btn-primary"
            onClick={() => {
              clearNotice();
              setProvisionError("");
              setProvisionResult(null);
              setCopied(false);
              setShowProvision(true);
            }}
          >
            <Plus size={14} /> إضافة جهاز استقبال
          </button>
        </div>

        <div style={{ padding: "10px 14px", display: "flex", flexDirection: "column", gap: 10 }}>
          <AlertBanner notice={notice} onClose={clearNotice} />

          {devices.length > 0 && (
            <PageToolbar
              className=""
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
        </div>

        {devices.length === 0 ? (
          <EmptyState
            icon={Cpu}
            title="لا توجد أجهزة استقبال بعد"
            description="أنشئ بيانات اعتماد لجهاز الاستقبال الأول ثم الصق ملف agent_config.json في تطبيق Receiver Agent."
            action={
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => {
                  setProvisionError("");
                  setProvisionResult(null);
                  setShowProvision(true);
                }}
              >
                <Plus size={14} /> إضافة جهاز استقبال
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
            <table className="table-compact">
              <thead>
                <tr>
                  <th scope="col"><span dir="ltr" style={{ unicodeBidi: "isolate", display: "inline-block" }}>Device</span></th>
                  <th scope="col"><span dir="ltr" style={{ unicodeBidi: "isolate", display: "inline-block" }}>Host / IP</span></th>
                  <th scope="col"><span dir="ltr" style={{ unicodeBidi: "isolate", display: "inline-block" }}>OS & Adapter</span></th>
                  <th scope="col"><span dir="ltr" style={{ unicodeBidi: "isolate", display: "inline-block" }}>Version</span></th>
                  <th scope="col"><span dir="ltr" style={{ unicodeBidi: "isolate", display: "inline-block" }}>Connection</span></th>
                  <th scope="col"><span dir="ltr" style={{ unicodeBidi: "isolate", display: "inline-block" }}>Recording</span></th>
                  <th scope="col"><span dir="ltr" style={{ unicodeBidi: "isolate", display: "inline-block" }}>Health & Upload</span></th>
                  <th scope="col"><span dir="ltr" style={{ unicodeBidi: "isolate", display: "inline-block" }}>Last Seen</span></th>
                  <th scope="col"><span dir="ltr" style={{ unicodeBidi: "isolate", display: "inline-block" }}>Last Scan</span></th>
                  <th scope="col"><span dir="ltr" style={{ unicodeBidi: "isolate", display: "inline-block" }}>Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {filteredDevices.map((d) => {
                  const health = extractDeviceHealth(d);
                  const recStatus =
                    d.recording_status && d.recording_status !== "Idle"
                      ? d.recording_status
                      : d.online && (d.status === "Scanning" || d.status === "Error")
                      ? d.status
                      : d.recording_status || "Idle";
                  const adapterLine = [d.adapter_info || "لا يوجد محول", d.mac_address ? `(${d.mac_address})` : ""]
                    .filter(Boolean)
                    .join(" ");
                  const menuOpen = menuDeviceId === d.device_id;

                  return (
                    <tr key={d.device_id} style={!d.online ? { opacity: 0.76 } : undefined}>
                      <td>
                        <div style={{ display: "flex", alignItems: "center", gap: 5, flexWrap: "nowrap" }}>
                          <strong className="mono-nowrap" dir="ltr">{d.device_id}</strong>
                          {!d.enabled && <span className="badge badge-warning">معطّل</span>}
                        </div>
                        {d.last_error && (() => {
                          const errText = translateBackendMessage(d.last_error);
                          return (
                            <div
                              style={{
                                color: "var(--danger)",
                                fontSize: 11,
                                marginTop: 2,
                                maxWidth: 140,
                                whiteSpace: "nowrap",
                                overflow: "hidden",
                                textOverflow: "ellipsis",
                              }}
                              title={errText}
                            >
                              {errText}
                            </div>
                          );
                        })()}
                      </td>

                      <td>
                        <div
                          style={{
                            fontWeight: 500,
                            fontSize: 12,
                            maxWidth: 98,
                            whiteSpace: "nowrap",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                          }}
                          title={d.hostname || ""}
                        >
                          {d.hostname || "—"}
                        </div>
                        <div className="mono-nowrap" dir="ltr" style={{ color: "var(--text-muted)", fontSize: 10.5 }}>
                          {d.ip_address || "—"}
                        </div>
                      </td>

                      <td>
                        <div
                          style={{
                            fontSize: 12,
                            maxWidth: 118,
                            whiteSpace: "nowrap",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                          }}
                          title={d.os_info || ""}
                        >
                          {d.os_info || "—"}
                        </div>
                        <div
                          style={{
                            fontSize: 10.5,
                            color: "var(--text-muted)",
                            maxWidth: 118,
                            whiteSpace: "nowrap",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                          }}
                          title={adapterLine}
                        >
                          {d.adapter_info || "لا يوجد محول"}
                          {d.mac_address ? (
                            <>
                              {" "}
                              <span className="mono-nowrap" dir="ltr" style={{ fontSize: 10.5 }}>
                                {d.mac_address}
                              </span>
                            </>
                          ) : null}
                        </div>
                      </td>

                      <td>
                        <span className="mono-nowrap" dir="ltr">{d.agent_version || "—"}</span>
                      </td>

                      <td>
                        <StatusBadge status={d.online ? "Connected" : "Disconnected"} />
                      </td>

                      <td>
                        <StatusBadge status={recStatus} />
                        {d.online && d.recording_status === "Recording" && (
                          <div
                            style={{
                              display: "flex",
                              alignItems: "center",
                              gap: 8,
                              fontSize: 11,
                              color: "var(--text-muted)",
                              marginTop: 3,
                              whiteSpace: "nowrap",
                            }}
                          >
                            <span className="tabular-nums">{d.metrics?.measurement_count ?? 0} عينة</span>
                            {d.metrics?.last_rssi_dbm != null && (
                              <span className="mono-nowrap" dir="ltr" style={{ fontSize: 11 }}>
                                {d.metrics.last_rssi_dbm} dBm
                              </span>
                            )}
                          </div>
                        )}
                      </td>

                      <td style={{ fontSize: 11, whiteSpace: "nowrap" }}>
                        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                          {!health.hasUploadQueue ? (
                            d.online && (d.status === "Uploading" || d.status === "Upload Complete") ? (
                              <StatusBadge status={d.status} />
                            ) : (
                              <span style={{ color: "var(--text-muted)" }}>الطابور: {UNAVAILABLE_LABEL}</span>
                            )
                          ) : (
                            <>
                              <span>
                                انتظار <strong className="tabular-nums">{health.queuedTotal}</strong>
                              </span>
                              <span>
                                مكتمل <strong className="tabular-nums">{health.queue.completed}</strong>
                              </span>
                              {health.queue.failed > 0 && (
                                <span style={{ color: "var(--danger)", fontWeight: 600 }}>
                                  فشل <span className="tabular-nums">{health.queue.failed}</span>
                                </span>
                              )}
                            </>
                          )}
                        </div>
                        <div
                          style={{
                            color: "var(--text-muted)",
                            fontSize: 10.5,
                            marginTop: 2,
                            display: "flex",
                            alignItems: "center",
                            gap: 8,
                          }}
                        >
                          <span title={health.clockLabel}>
                            الساعة: <span>{health.hasClockSource ? formatClockSourceLabel(health.clockSource) : UNAVAILABLE_LABEL}</span>
                          </span>
                          <span>
                            القرص:{" "}
                            <span
                              className="mono-nowrap"
                              dir="ltr"
                              style={{
                                fontSize: 10.5,
                                ...(health.diskLow ? { color: "var(--warning)", fontWeight: 600 } : {}),
                              }}
                            >
                              {health.diskLabel}
                            </span>
                          </span>
                        </div>
                        {health.uploadErrorText && (
                          <div
                            style={{
                              color: "var(--danger)",
                              fontSize: 10.5,
                              marginTop: 2,
                              maxWidth: 165,
                              whiteSpace: "nowrap",
                              overflow: "hidden",
                              textOverflow: "ellipsis",
                            }}
                            title={health.uploadErrorText}
                          >
                            خطأ الرفع: {health.uploadErrorText}
                          </div>
                        )}
                      </td>

                      <td>
                        {d.last_heartbeat ? (
                          <div style={{ whiteSpace: "nowrap" }} title={formatDateTime(d.last_heartbeat)}>
                            <div className="tabular-nums" style={{ fontSize: 11.5 }}>
                              {formatRelativeTime(d.last_heartbeat)}
                            </div>
                            <div className="mono-nowrap" dir="ltr" style={{ color: "var(--text-muted)", fontSize: 10.5 }}>
                              {formatTime(d.last_heartbeat)}
                            </div>
                          </div>
                        ) : (
                          <span style={{ color: "var(--text-muted)", fontSize: 11 }}>لم يرسل</span>
                        )}
                      </td>

                      <td>
                        {d.last_scan_at ? (
                          <span
                            className="mono-nowrap"
                            dir="ltr"
                            style={{ fontSize: 11 }}
                            title={formatDateTime(d.last_scan_at)}
                          >
                            {formatTime(d.last_scan_at)}
                          </span>
                        ) : (
                          <span style={{ color: "var(--text-muted)", fontSize: 11 }}>لم يمسح</span>
                        )}
                      </td>

                      <td>
                        <div className="row-actions" style={{ flexWrap: "nowrap", gap: 4 }}>
                          <button
                            type="button"
                            className="btn btn-sm"
                            style={{ padding: "4px 8px", fontSize: 11.5 }}
                            title="عرض تفاصيل الجهاز"
                            aria-label={`عرض تفاصيل ${d.device_id}`}
                            onClick={() => setSelectedDeviceId(d.device_id)}
                          >
                            <Eye size={12} aria-hidden="true" />
                            <span>التفاصيل</span>
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm btn-icon"
                            style={{ padding: "4px 6px", minWidth: 26 }}
                            title="إجراءات الجهاز"
                            aria-label={`إجراءات ${d.device_id}`}
                            aria-haspopup="menu"
                            aria-expanded={menuOpen}
                            onClick={(e) => {
                              e.stopPropagation();
                              toggleMenu(d.device_id, e.currentTarget);
                            }}
                          >
                            <MoreVertical size={13} aria-hidden="true" />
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
      </section>

      {actionMenuNode &&
        (typeof document !== "undefined" && document.body && typeof createPortal === "function"
          ? createPortal(actionMenuNode, document.body)
          : actionMenuNode)}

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
                <label className="field-label" htmlFor="new-device-id" style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                  <span>معرف الجهاز (Device ID)</span>
                  <InfoTooltip
                    text="يُسمح بالأحرف الإنجليزية والأرقام والرموز (. _ -) فقط. إعادة التهيئة لمعرف موجود تصدر رمزاً جديداً."
                    label="قيود معرف الجهاز"
                  />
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
            <StatusBadge status={selectedDevice.online ? "Connected" : "Disconnected"} />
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
                  <div className="kv-value mono" dir="ltr">{selectedDevice.metrics.cpu_percent}%</div>
                </div>
              )}
              {selectedDevice.metrics?.memory_percent != null && (
                <div className="kv-item">
                  <div className="kv-label">استهلاك الذاكرة</div>
                  <div className="kv-value mono" dir="ltr">{selectedDevice.metrics.memory_percent}%</div>
                </div>
              )}
              <div className="kv-item">
                <div className="kv-label">قياسات الجلسة الحالية</div>
                <div className="kv-value" style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  <span className="mono-nowrap" dir="ltr">
                    {selectedDevice.metrics?.measurement_count ?? 0}
                  </span>
                  {selectedDevice.metrics?.last_rssi_dbm != null && (
                    <span className="mono-nowrap" dir="ltr" style={{ color: "var(--text-muted)" }}>
                      {selectedDevice.metrics.last_rssi_dbm} dBm
                    </span>
                  )}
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
