import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Radar, Save, Search, Wifi } from "lucide-react";
import { apiRequest } from "../api/client";
import { AlertBanner } from "../components/AlertBanner";
import { ConfirmModal } from "../components/ConfirmModal";
import { EmptyState } from "../components/EmptyState";
import { StatusBadge } from "../components/StatusBadge";
import { useNotice } from "../hooks/useNotice";
import { formatTime } from "../utils/formatters";

export function NetworksPage({ devices, initialDeviceId, lastScanEvent, lastCommandEvent, reconnectCount = 0 }) {
  const [selectedDeviceId, setSelectedDeviceId] = useState(initialDeviceId || devices[0]?.device_id || "");
  const [networks, setNetworks] = useState([]);
  const [drafts, setDrafts] = useState({});
  const [initialDrafts, setInitialDrafts] = useState({});
  const [search, setSearch] = useState("");
  const [bandFilter, setBandFilter] = useState("all");
  const [onlySelected, setOnlySelected] = useState(false);
  const [loading, setLoading] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [pendingScanCmdId, setPendingScanCmdId] = useState("");
  const [saving, setSaving] = useState(false);
  const [pendingDeviceSwitch, setPendingDeviceSwitch] = useState("");
  const scanTimerRef = useRef(null);
  const selectedDeviceIdRef = useRef(selectedDeviceId);
  selectedDeviceIdRef.current = selectedDeviceId;
  const loadReqRef = useRef(0);
  const lastLoadedDeviceRef = useRef("");
  const draftsRef = useRef(drafts);
  draftsRef.current = drafts;
  const initialDraftsRef = useRef(initialDrafts);
  initialDraftsRef.current = initialDrafts;
  const { notice, clearNotice, showError, showInfo, showSuccess } = useNotice();

  useEffect(() => {
    if (initialDeviceId) setSelectedDeviceId(initialDeviceId);
  }, [initialDeviceId]);

  useEffect(() => {
    if (!selectedDeviceId && devices.length > 0) {
      setSelectedDeviceId(devices[0].device_id);
    }
  }, [devices, selectedDeviceId]);

  useEffect(() => {
    return () => {
      if (scanTimerRef.current) clearTimeout(scanTimerRef.current);
    };
  }, []);

  const loadNetworks = useCallback(
    async (devId, { preserveNotice = false, forceResetDrafts = false } = {}) => {
      if (!devId) return;
      const reqId = ++loadReqRef.current;
      setLoading(true);
      if (!preserveNotice) clearNotice();
      try {
        const list = await apiRequest(`/api/devices/${encodeURIComponent(devId)}/networks`);
        if (loadReqRef.current !== reqId || selectedDeviceIdRef.current !== devId) {
          return;
        }
        const serverMap = {};
        for (const n of list) {
          serverMap[n.bssid] = {
            bssid: n.bssid,
            ssid: n.ssid || "",
            selected: Boolean(n.selected),
            transmitter_id: n.transmitter_id || "",
          };
        }

        const shouldPreserveDirty = !forceResetDrafts && lastLoadedDeviceRef.current === devId;
        let mergedDrafts = serverMap;
        if (shouldPreserveDirty) {
          const prevDrafts = draftsRef.current || {};
          const prevInit = initialDraftsRef.current || {};
          mergedDrafts = {};
          for (const [bssid, serverRow] of Object.entries(serverMap)) {
            const d = prevDrafts[bssid];
            const init = prevInit[bssid];
            const rowDirty =
              d &&
              (!init ||
                Boolean(d.selected) !== Boolean(init.selected) ||
                (d.transmitter_id || "") !== (init.transmitter_id || ""));
            mergedDrafts[bssid] = rowDirty
              ? {
                  ...serverRow,
                  selected: Boolean(d.selected),
                  transmitter_id: d.transmitter_id || "",
                }
              : serverRow;
          }
        }

        lastLoadedDeviceRef.current = devId;
        setNetworks(list);
        setDrafts(mergedDrafts);
        setInitialDrafts(serverMap);
      } catch (err) {
        if (loadReqRef.current === reqId && selectedDeviceIdRef.current === devId) {
          showError(err.message);
        }
      } finally {
        if (loadReqRef.current === reqId && selectedDeviceIdRef.current === devId) {
          setLoading(false);
        }
      }
    },
    [clearNotice, showError]
  );

  useEffect(() => {
    if (scanTimerRef.current) {
      clearTimeout(scanTimerRef.current);
      scanTimerRef.current = null;
    }
    setScanning(false);
    setPendingScanCmdId("");
    loadNetworks(selectedDeviceId, { forceResetDrafts: true });
  }, [selectedDeviceId, loadNetworks]);

  const lastReconnectRef = useRef(reconnectCount);
  useEffect(() => {
    if (reconnectCount > 0 && reconnectCount !== lastReconnectRef.current) {
      lastReconnectRef.current = reconnectCount;
      if (selectedDeviceIdRef.current) {
        loadNetworks(selectedDeviceIdRef.current, { preserveNotice: true });
      }
    }
  }, [reconnectCount, loadNetworks]);

  useEffect(() => {
    if (lastScanEvent && lastScanEvent.device_id === selectedDeviceId) {
      if (scanTimerRef.current) {
        clearTimeout(scanTimerRef.current);
        scanTimerRef.current = null;
      }
      setScanning(false);
      setPendingScanCmdId("");
      showSuccess(`اكتمل مسح Wi-Fi للجهاز '${selectedDeviceId}' (${lastScanEvent.networks?.length ?? 0} شبكة).`);
      loadNetworks(selectedDeviceId, { preserveNotice: true });
    }
  }, [lastScanEvent, selectedDeviceId, loadNetworks, showSuccess]);

  useEffect(() => {
    if (!lastCommandEvent || !pendingScanCmdId) return;
    if (lastCommandEvent.command_id !== pendingScanCmdId) return;
    if (lastCommandEvent.status === "failed" || lastCommandEvent.status === "timed_out") {
      if (scanTimerRef.current) {
        clearTimeout(scanTimerRef.current);
        scanTimerRef.current = null;
      }
      setScanning(false);
      setPendingScanCmdId("");
      showError(lastCommandEvent.error_message || "فشل تنفيذ أمر المسح أو انتهت مهلة الانتظار.");
    }
  }, [lastCommandEvent, pendingScanCmdId, showError]);

  const handleRefreshScan = async () => {
    const scanDevId = selectedDeviceId;
    if (!scanDevId) return;
    setScanning(true);
    clearNotice();
    try {
      const cmd = await apiRequest(`/api/devices/${encodeURIComponent(scanDevId)}/scan`, { method: "POST" });
      if (selectedDeviceIdRef.current !== scanDevId) return;
      setPendingScanCmdId(cmd.command_id || "");
      showInfo("تم إرسال أمر المسح عن بُعد. بانتظار نتائج جهاز الاستقبال...");
      if (scanTimerRef.current) clearTimeout(scanTimerRef.current);
      scanTimerRef.current = setTimeout(() => {
        scanTimerRef.current = null;
        if (selectedDeviceIdRef.current !== scanDevId) return;
        setScanning(false);
        setPendingScanCmdId("");
        showError(`انتهت مهلة انتظار نتائج مسح Wi-Fi للجهاز '${scanDevId}' (15 ثانية) دون استجابة.`);
      }, 15000);
    } catch (err) {
      if (selectedDeviceIdRef.current === scanDevId) {
        showError(err.message);
        setScanning(false);
        setPendingScanCmdId("");
      }
    }
  };

  const handleToggle = (bssid) => {
    setDrafts((prev) => ({
      ...prev,
      [bssid]: { ...prev[bssid], selected: !prev[bssid]?.selected },
    }));
  };

  const handleTxChange = (bssid, val) => {
    setDrafts((prev) => ({
      ...prev,
      [bssid]: { ...prev[bssid], transmitter_id: val },
    }));
  };

  const handleSaveSelections = async () => {
    if (!selectedDeviceId) return;
    setSaving(true);
    clearNotice();
    try {
      const selections = Object.values(drafts).map((d) => ({
        bssid: d.bssid,
        ssid: d.ssid,
        selected: Boolean(d.selected),
        transmitter_id: d.transmitter_id?.trim() || null,
      }));
      await apiRequest(`/api/devices/${selectedDeviceId}/networks/selections`, {
        method: "PUT",
        body: JSON.stringify({ selections }),
      });
      showSuccess("تم حفظ الشبكات المختارة وربط معرفات المرسلات للجهاز " + selectedDeviceId);
      loadNetworks(selectedDeviceId, { preserveNotice: true, forceResetDrafts: true });
    } catch (err) {
      showError(err.message);
    } finally {
      setSaving(false);
    }
  };

  const selectedDev = devices.find((d) => d.device_id === selectedDeviceId);
  const selectedCount = Object.values(drafts).filter((d) => d.selected).length;

  const isDirty = useMemo(() => {
    const keys = Object.keys(drafts);
    if (keys.length !== Object.keys(initialDrafts).length) return true;
    return keys.some((k) => {
      const a = drafts[k];
      const b = initialDrafts[k];
      if (!b) return true;
      return Boolean(a.selected) !== Boolean(b.selected) || (a.transmitter_id || "") !== (b.transmitter_id || "");
    });
  }, [drafts, initialDrafts]);

  const availableBands = useMemo(() => {
    const set = new Set();
    for (const n of networks) {
      if (n.band) set.add(n.band);
    }
    return Array.from(set).sort();
  }, [networks]);

  const filteredNetworks = useMemo(() => {
    const q = search.trim().toLowerCase();
    return networks.filter((n) => {
      const draft = drafts[n.bssid] || {};
      if (onlySelected && !draft.selected) return false;
      if (bandFilter !== "all" && n.band !== bandFilter) return false;
      if (!q) return true;
      return (
        (n.ssid || "").toLowerCase().includes(q) ||
        n.bssid.toLowerCase().includes(q) ||
        (draft.transmitter_id || "").toLowerCase().includes(q)
      );
    });
  }, [networks, drafts, search, bandFilter, onlySelected]);

  const toggleAllVisible = (checked) => {
    setDrafts((prev) => {
      const next = { ...prev };
      for (const n of filteredNetworks) {
        if (next[n.bssid]) {
          next[n.bssid] = { ...next[n.bssid], selected: checked };
        }
      }
      return next;
    });
  };

  return (
    <div className="card">
      <div className="card-header">
        <div>
          <h3 className="card-title">
            <Wifi size={16} /> اكتشاف شبكات Wi-Fi
          </h3>
          <div className="card-subtitle">
            اختر جهاز الاستقبال لمسح نقاط الوصول القريبة وربط كل BSSID بمعرف المرسل (مثل TX1)
          </div>
        </div>
        <div className="row-actions">
          {isDirty && <span className="badge badge-warning">تغييرات غير محفوظة</span>}
          <button
            type="button"
            className="btn"
            disabled={!selectedDev?.online || scanning}
            onClick={handleRefreshScan}
          >
            <Radar size={14} className={scanning ? "spin" : ""} />
            {scanning ? "جاري المسح..." : "تحديث المسح"}
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={!selectedDeviceId || saving || networks.length === 0}
            onClick={handleSaveSelections}
          >
            <Save size={14} /> {saving ? "جاري الحفظ..." : `حفظ الاختيارات (${selectedCount})`}
          </button>
        </div>
      </div>

      {devices.length === 0 ? (
        <EmptyState
          icon={Wifi}
          title="لا توجد أجهزة استقبال متاحة"
          description="أضف جهاز استقبال أولاً من صفحة إدارة الأجهزة لتتمكن من مسح شبكات Wi-Fi."
        />
      ) : (
        <>
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 12,
              marginBottom: 14,
              flexWrap: "wrap",
            }}
          >
            <div className="pill-tabs">
              {devices.map((d) => (
                <button
                  key={d.device_id}
                  type="button"
                  className={`pill-tab ${d.device_id === selectedDeviceId ? "active" : ""}`}
                  onClick={() => {
                    if (d.device_id === selectedDeviceId) return;
                    if (isDirty) {
                      setPendingDeviceSwitch(d.device_id);
                      return;
                    }
                    setSelectedDeviceId(d.device_id);
                  }}
                >
                  <span
                    className="status-dot"
                    style={{ color: d.online ? "var(--success)" : "var(--text-muted)" }}
                  />
                  <span className="mono">{d.device_id}</span>
                </button>
              ))}
            </div>
            {selectedDev && (
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <StatusBadge status={selectedDev.online ? selectedDev.status : "Disconnected"} />
                <span className="badge badge-neutral">
                  المكتشفة: {networks.length} | المختارة: {selectedCount}
                </span>
              </div>
            )}
          </div>

          <AlertBanner notice={notice} onClose={clearNotice} style={{ marginBottom: 12 }} />

          {networks.length > 0 && (
            <div className="filter-bar">
              <div className="search-box">
                <Search size={14} className="search-box-icon" />
                <input
                  className="input"
                  placeholder="بحث بـ SSID أو BSSID أو معرف المرسل..."
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </div>
              <div className="row-actions">
                <select
                  className="select"
                  style={{ width: "auto" }}
                  value={bandFilter}
                  onChange={(e) => setBandFilter(e.target.value)}
                  aria-label="تصفية حسب النطاق"
                >
                  <option value="all">كل النطاقات</option>
                  {availableBands.map((b) => (
                    <option key={b} value={b}>
                      {b}
                    </option>
                  ))}
                </select>
                <label
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 6,
                    fontSize: 12.5,
                    cursor: "pointer",
                  }}
                >
                  <input
                    type="checkbox"
                    checked={onlySelected}
                    onChange={(e) => setOnlySelected(e.target.checked)}
                  />
                  <span>المختارة فقط</span>
                </label>
                {filteredNetworks.length > 0 && (
                  <>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => toggleAllVisible(true)}
                    >
                      تحديد الظاهرة
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => toggleAllVisible(false)}
                    >
                      إلغاء الظاهرة
                    </button>
                  </>
                )}
              </div>
            </div>
          )}

          {loading ? (
            <div style={{ textAlign: "center", padding: 32, color: "var(--text-muted)" }}>
              جاري تحميل الشبكات المكتشفة...
            </div>
          ) : networks.length === 0 ? (
            <EmptyState
              icon={Radar}
              title="لا توجد شبكات مكتشفة لهذا الجهاز بعد"
              description={
                selectedDev?.online
                  ? "اضغط على «تحديث المسح» لإرسال أمر مسح شبكات Wi-Fi إلى جهاز الاستقبال."
                  : "الجهاز غير متصل حالياً. تأكد من تشغيل عميل الاستقبال لإجراء المسح."
              }
              action={
                selectedDev?.online && (
                  <button type="button" className="btn btn-primary btn-sm" disabled={scanning} onClick={handleRefreshScan}>
                    <Radar size={14} /> بدء المسح الآن
                  </button>
                )
              }
            />
          ) : filteredNetworks.length === 0 ? (
            <EmptyState
              compact
              icon={Search}
              title="لا توجد شبكات مطابقة"
              description="عدّل معايير البحث أو النطاق لعرض الشبكات المكتشفة."
            />
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>مراقبة</th>
                    <th>معرف المرسل</th>
                    <th>SSID</th>
                    <th>BSSID</th>
                    <th>RSSI (dBm)</th>
                    <th>التردد / القناة</th>
                    <th>النطاق</th>
                    <th>الأمان</th>
                    <th>آخر مسح</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredNetworks.map((n) => {
                    const draft = drafts[n.bssid] || {};
                    const rssi = n.rssi_dbm;
                    const rssiPct = rssi != null ? Math.max(0, Math.min(100, ((rssi + 95) / 65) * 100)) : 0;
                    const signalColor =
                      rssiPct > 60 ? "var(--success)" : rssiPct > 35 ? "var(--warning)" : "var(--danger)";
                    return (
                      <tr
                        key={n.bssid}
                        style={draft.selected ? { background: "var(--accent-soft)" } : undefined}
                      >
                        <td>
                          <input
                            type="checkbox"
                            checked={Boolean(draft.selected)}
                            onChange={() => handleToggle(n.bssid)}
                            aria-label={`مراقبة ${n.ssid || n.bssid}`}
                          />
                        </td>
                        <td style={{ minWidth: 115 }}>
                          <input
                            className="input mono"
                            dir="ltr"
                            placeholder="TX1"
                            value={draft.transmitter_id || ""}
                            onChange={(e) => handleTxChange(n.bssid, e.target.value)}
                          />
                        </td>
                        <td style={{ fontWeight: 500 }}>
                          {n.ssid || <em style={{ color: "var(--text-muted)" }}>(شبكة مخفية)</em>}
                        </td>
                        <td className="mono">{n.bssid}</td>
                        <td>
                          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                            <span className="mono" style={{ minWidth: 66 }}>
                              {rssi != null ? `${rssi} dBm` : "—"}
                            </span>
                            <div
                              style={{
                                width: 58,
                                height: 6,
                                background: "var(--border-color)",
                                borderRadius: 999,
                                overflow: "hidden",
                              }}
                              title={rssi != null ? `${Math.round(rssiPct)}%` : undefined}
                            >
                              <div
                                style={{
                                  width: `${rssiPct}%`,
                                  height: "100%",
                                  background: signalColor,
                                }}
                              />
                            </div>
                          </div>
                        </td>
                        <td className="mono">
                          {n.frequency_mhz ?? "—"} MHz {n.channel != null ? `(CH ${n.channel})` : ""}
                        </td>
                        <td>{n.band || "—"}</td>
                        <td>{n.security || "—"}</td>
                        <td className="mono" style={{ fontSize: 11.5 }}>
                          {n.last_seen_at ? formatTime(n.last_seen_at) : "—"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      <ConfirmModal
        open={Boolean(pendingDeviceSwitch)}
        title="تجاهل التعديلات غير المحفوظة"
        message={`لديك تعديلات غير محفوظة على شبكات الجهاز «${selectedDeviceId}». هل تريد الانتقال إلى «${pendingDeviceSwitch}» وتجاهل هذه التعديلات؟`}
        confirmLabel="الانتقال وتجاهل التعديلات"
        variant="warning"
        onConfirm={() => {
          const nextId = pendingDeviceSwitch;
          setPendingDeviceSwitch("");
          setSelectedDeviceId(nextId);
        }}
        onCancel={() => setPendingDeviceSwitch("")}
      />
    </div>
  );
}
