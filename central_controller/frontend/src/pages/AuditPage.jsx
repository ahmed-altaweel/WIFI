import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { RefreshCw, Search, ShieldAlert, Terminal } from "lucide-react";
import { apiRequest } from "../api/client";
import { AlertBanner } from "../components/AlertBanner";
import { EmptyState } from "../components/EmptyState";
import { PageToolbar } from "../components/PageToolbar";
import { StatusBadge } from "../components/StatusBadge";
import { useNotice } from "../hooks/useNotice";
import { formatDateTime } from "../utils/formatters";

function formatDetails(detailsJson) {
  if (!detailsJson || detailsJson === "{}") return "—";
  try {
    const parsed = JSON.parse(detailsJson);
    const entries = Object.entries(parsed);
    if (entries.length === 0) return "—";
    return entries
      .map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`)
      .join(" • ");
  } catch {
    return detailsJson;
  }
}

export function AuditPage({ lastCommandEvent, reconnectCount = 0 }) {
  const [commands, setCommands] = useState([]);
  const [audits, setAudits] = useState([]);
  const [cmdSearch, setCmdSearch] = useState("");
  const [cmdStatusFilter, setCmdStatusFilter] = useState("all");
  const [auditSearch, setAuditSearch] = useState("");
  const [loading, setLoading] = useState(false);
  const { notice, clearNotice, showError } = useNotice();

  const load = useCallback(async () => {
    clearNotice();
    setLoading(true);
    try {
      const [cmds, logs] = await Promise.all([
        apiRequest("/api/devices/commands/recent"),
        apiRequest("/api/audit?limit=100"),
      ]);
      setCommands(cmds);
      setAudits(logs);
    } catch (err) {
      showError(err.message);
    } finally {
      setLoading(false);
    }
  }, [clearNotice, showError]);

  useEffect(() => {
    load();
  }, [load]);

  const lastReconnectRef = useRef(reconnectCount);
  useEffect(() => {
    if (reconnectCount > 0 && reconnectCount !== lastReconnectRef.current) {
      lastReconnectRef.current = reconnectCount;
      load();
    }
  }, [reconnectCount, load]);

  useEffect(() => {
    if (!lastCommandEvent?.command_id) return;
    setCommands((prev) => {
      const idx = prev.findIndex((c) => c.command_id === lastCommandEvent.command_id);
      if (idx === -1) return [lastCommandEvent, ...prev].slice(0, 100);
      const next = [...prev];
      next[idx] = { ...next[idx], ...lastCommandEvent };
      return next;
    });
  }, [lastCommandEvent]);

  const filteredCommands = useMemo(() => {
    const q = cmdSearch.trim().toLowerCase();
    return commands.filter((c) => {
      if (cmdStatusFilter === "errors" && c.status !== "failed" && c.status !== "timed_out") return false;
      if (cmdStatusFilter === "executed" && c.status !== "executed") return false;
      if (!q) return true;
      return (
        c.command_id.toLowerCase().includes(q) ||
        c.device_id.toLowerCase().includes(q) ||
        c.action.toLowerCase().includes(q)
      );
    });
  }, [commands, cmdSearch, cmdStatusFilter]);

  const filteredAudits = useMemo(() => {
    const q = auditSearch.trim().toLowerCase();
    if (!q) return audits;
    return audits.filter(
      (a) =>
        a.actor.toLowerCase().includes(q) ||
        a.action.toLowerCase().includes(q) ||
        (a.target_id || "").toLowerCase().includes(q) ||
        (a.details_json || "").toLowerCase().includes(q)
    );
  }, [audits, auditSearch]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <AlertBanner notice={notice} onClose={clearNotice} />

      <div className="card">
        <div className="card-header">
          <div>
            <h3 className="card-title">
              <Terminal size={16} /> سجل الأوامر ({commands.length})
            </h3>
            <div className="card-subtitle">تتبع حالة تسليم وتنفيذ الأوامر المرسلة إلى أجهزة الاستقبال عبر MQTT</div>
          </div>
          <button type="button" className="btn btn-sm" disabled={loading} onClick={load}>
            <RefreshCw size={13} className={loading ? "spin" : ""} /> تحديث
          </button>
        </div>

        {commands.length > 0 && (
          <PageToolbar
            search={cmdSearch}
            onSearchChange={setCmdSearch}
            searchPlaceholder="بحث بمعرف الأمر، الجهاز، أو الإجراء..."
            searchLabel="البحث في سجل الأوامر"
          >
            <div className="pill-tabs">
              {[
                { id: "all", label: "الكل" },
                { id: "executed", label: "تم التنفيذ" },
                { id: "errors", label: "فشل / انتهت المهلة" },
              ].map((t) => (
                <button
                  key={t.id}
                  type="button"
                  className={`pill-tab ${cmdStatusFilter === t.id ? "active" : ""}`}
                  aria-pressed={cmdStatusFilter === t.id}
                  onClick={() => setCmdStatusFilter(t.id)}
                >
                  {t.label}
                </button>
              ))}
            </div>
          </PageToolbar>
        )}

        {commands.length === 0 ? (
          <EmptyState compact icon={Terminal} title="لم يتم إرسال أي أوامر بعد" />
        ) : filteredCommands.length === 0 ? (
          <EmptyState compact icon={Search} title="لا توجد أوامر مطابقة للبحث" />
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>معرف الأمر</th>
                  <th>الجهاز</th>
                  <th>الإجراء</th>
                  <th>الحالة</th>
                  <th>وقت الإرسال</th>
                  <th>وقت التأكيد</th>
                  <th>الأخطاء / الملاحظات</th>
                </tr>
              </thead>
              <tbody>
                {filteredCommands.map((c) => (
                  <tr key={c.command_id}>
                    <td className="mono" dir="ltr">{c.command_id}</td>
                    <td className="mono" dir="ltr">{c.device_id}</td>
                    <td className="mono" dir="ltr">{c.action}</td>
                    <td><StatusBadge status={c.status} /></td>
                    <td className="mono" dir="ltr" style={{ fontSize: 11.5 }}>{formatDateTime(c.sent_at)}</td>
                    <td className="mono" dir="ltr" style={{ fontSize: 11.5 }}>{c.acked_at ? formatDateTime(c.acked_at) : "—"}</td>
                    <td style={{ color: "var(--danger)", fontSize: 12 }}>{c.error_message || "—"}</td>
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
              <ShieldAlert size={16} /> سجل المراجعة ({audits.length})
            </h3>
            <div className="card-subtitle">سجل العمليات الإدارية وتغييرات الإعدادات والأمان</div>
          </div>
          {audits.length > 0 && (
            <div className="search-box" style={{ maxWidth: 280 }}>
              <Search size={14} className="search-box-icon" />
              <input
                className="input"
                placeholder="بحث في سجل المراجعة..."
                value={auditSearch}
                onChange={(e) => setAuditSearch(e.target.value)}
              />
            </div>
          )}
        </div>

        {audits.length === 0 ? (
          <EmptyState compact icon={ShieldAlert} title="لا توجد أحداث مراجعة بعد" />
        ) : filteredAudits.length === 0 ? (
          <EmptyState compact icon={Search} title="لا توجد نتائج مطابقة" />
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>الطابع الزمني</th>
                  <th>المُنفِّذ</th>
                  <th>الإجراء</th>
                  <th>الهدف</th>
                  <th>التفاصيل</th>
                  <th>عنوان IP</th>
                </tr>
              </thead>
              <tbody>
                {filteredAudits.map((a) => (
                  <tr key={a.id}>
                    <td className="mono" dir="ltr" style={{ fontSize: 11.5 }}>{formatDateTime(a.created_at)}</td>
                    <td><strong>{a.actor}</strong></td>
                    <td className="mono" dir="ltr">{a.action}</td>
                    <td className="mono" dir="ltr">{a.target_type}:{a.target_id}</td>
                    <td className="mono" dir="ltr" style={{ fontSize: 11.5 }} title={a.details_json}>
                      {formatDetails(a.details_json)}
                    </td>
                    <td className="mono" dir="ltr">{a.ip_address || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
